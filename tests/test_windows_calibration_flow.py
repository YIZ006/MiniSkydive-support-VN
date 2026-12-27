"""No desktop input, network, real profiles, or changes to Windows settings."""
import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from skydive_agent import windows_calibration as c, windows_compatibility as compatibility, windows_setup
from skydive_agent.actions.parser import parse_action_line
from skydive_agent.config import AppConfig, VADConfig
from skydive_agent.api.skydive_session import _SkydiveWireExecutor
from skydive_agent.types import ScreenFrame
from windows import miniskydive_win as app


def test_startup_profile_roundtrip(monkeypatch):
    fake = {'settings': {'custom': 'keep me'}, 'Agnes': 'dummy-key'}
    monkeypatch.setattr(app, '_STANDALONE', True)
    monkeypatch.setattr(app, '_ACTIVE_CALIBRATION', None)
    monkeypatch.setattr(app, 'enable_windows_dpi_awareness', lambda: None)
    monkeypatch.setattr(c, '_verified', None)
    monkeypatch.setattr(c, 'display', lambda: [0,0,1920,1080,0,0,1920,1080,96,1,['DISPLAY',0,0,1920,1080,96]])
    monkeypatch.setattr(windows_setup, 'load_profile', lambda: dict(fake))
    monkeypatch.setattr(windows_setup, 'save_profile', lambda data: fake.update(json.loads(json.dumps(data))))
    def run(spec, save, profile):
        stats = {'mss': {'median_ms': 21.5,'error':1.}}
        rounds = c.actions_probe.empty_rounds()
        for method in ('vision', 'private'):
            rounds[method].update(status='passed', hits=10, attempts=10)
        rounds['vision'].update(mean_px=.25, max_px=1)
        rounds['physical']['status'] = 'skipped'
        save(dict(signature=c.preset(spec,'precision'), level='quick', mode='precision', error=1.,
                  backend='mss', stats=stats, virtual={'ok':True},
                  tests=dict(actions=dict(ok=True,cancelled=False,total=10,rounds=rounds)),
                  measurements=[dict(bounds=spec['display'][:4], backend='mss', stats=stats, error=1.,
                                     grid=dict(count=9,passes=3,max_error_px=1))]))
        return True
    wizard = Mock(side_effect=run)
    monkeypatch.setattr(c,'run',wizard)
    app._prepare_calibration()
    app._prepare_calibration()
    assert wizard.call_count == 1
    assert fake['settings']['custom'] == 'keep me' and fake['Agnes'] == 'dummy-key'
    assert fake['settings']['capture_max_edge'] == 1920 and fake['settings']['capture_jpeg_quality'] == 85
    assert app._ACTIVE_CALIBRATION['backend']=='mss'
    fake['settings']['recalibrate'] = True
    app._prepare_calibration()
    assert wizard.call_count==2 and not fake['settings']['recalibrate']
    fake['settings']['capture_max_edge']=1500
    app._prepare_calibration()
    assert wizard.call_count==3
    wizard.side_effect = lambda *args: False
    with pytest.raises(SystemExit):
        app._prepare_calibration(True)


def test_animations_restore_only_after_saved_backup(monkeypatch):
    calls=[]
    monkeypatch.setattr(compatibility, 'animations', lambda: True)
    monkeypatch.setattr(compatibility, '_set_animations', lambda value: calls.append(('set',value)))
    def save(data):
        calls.append(('save',data[compatibility._BACKUP]))
    compatibility.change(False,save)
    monkeypatch.setattr(compatibility, 'animations', lambda: False)
    compatibility.change(True,save)
    compatibility.change(False,save)
    assert calls==[('save',True),('set',False),('set',True),('save',False)]
    monkeypatch.setattr(compatibility, 'animations', lambda: True)
    with pytest.raises(OSError):
        compatibility.change(False,Mock(side_effect=OSError()))
    assert len(calls)==4


def test_wire_uses_model_frame_not_latest_and_does_not_retry_local():
    cfg=AppConfig(vad=VADConfig(backend='energy'))
    cfg.agent.device_target='windows'
    cfg.agent.coord_space='pixel'
    model = ScreenFrame(b'a',640,480,seq=52,source_seq=17)
    recent = ScreenFrame(b'b',640,480,seq=21,source_seq=21)
    session = SimpleNamespace(client_capabilities={'verified_pointer'}, _resolved_target=lambda:'windows',
        base_runtime=SimpleNamespace(cfg=cfg),runtime=SimpleNamespace(cfg=cfg,llm=SimpleNamespace(last_ttft_ms=1)),
        latest_app_frame=recent, latest_app_seq=21, display_id=1,mode='drive',
        next_cmd_id=lambda:'command', emit=AsyncMock(), set_label=AsyncMock(), consume_asr_elapsed_ms=lambda:0,
        request_cmd=AsyncMock(return_value={'ok':False,'error':'no_frame_mapping'}))
    wire = _SkydiveWireExecutor(session)
    wire._local_executor = Mock(side_effect=AssertionError('must not bypass pointer check'))
    cmd = parse_action_line('click 120 150')
    result = asyncio.run(wire.execute(cmd,model))
    assert not result.ok and session.request_cmd.call_args.args[1]['frame_seq']==17
    for ref in [None,ScreenFrame(b'bad',640,480),ScreenFrame(b'resized',800,600,source_seq=5)]:
        assert not asyncio.run(wire.execute(cmd,ref)).ok
    assert not asyncio.run(wire.execute(parse_action_line('click 655 12'),model)).ok
    session.client_capabilities.add('pointer_locked')
    assert not asyncio.run(wire.execute(cmd,model)).ok
    assert session.request_cmd.await_count==1


def test_click_race_drops_following_typing(tmp_path):
    """Newest packet is #3, but the model saw #2. Rejected click cancels the burst."""
    import io
    from PIL import Image
    from skydive_agent.agent.runtime import SkyDiveRuntime
    from skydive_agent.audio.asr import MockASR
    from skydive_agent.api.skydive_session import SkydiveAppSession, MEDIA_HEADER
    from skydive_agent.llm.client import LLMCallResult

    def image(color):
        buf = io.BytesIO()
        Image.new('RGB', (480, 320), color).save(buf, 'JPEG')
        return buf.getvalue()

    async def run():
        cfg = AppConfig(vad=VADConfig(backend='energy'))
        cfg.agent.device_target = 'windows'
        cfg.agent.coord_space = 'pixel'
        cfg.context.runs_dir = str(tmp_path)
        cfg.context.restore_recent_memory = cfg.context.persistent_desktop_memory = False
        sent = []
        packets = iter([2,4,5,6,7,8])

        class Model:
            last_ttft_ms = 1
            last_usage = {}
            calls = 0

            async def stream_fast_action(self, messages):
                self.calls += 1
                if self.calls == 1:
                    await session.handle_binary(MEDIA_HEADER.pack(1,3.,3) + image('blue'))
                    yield 'click 100 50\ntype "must not run"\ndone "fake"\n'
                else:
                    yield 'done "stopped"\n'

            async def reflect_low_thinking(self, messages):
                return LLMCallResult(content=json.dumps(dict(task_completed=True, should_continue=False,
                                                              next_action_plan='')), elapsed_ms=1.)

        async def send(msg):
            event = json.loads(msg)
            if event['type'] == 'computer.commands':
                for cmd in event['data']['cmds']:
                    verb = cmd['line'].split()[0]
                    sent.append((verb, cmd['frame_seq']))
                    session._resolve(cmd['cmd_id'], {'ok':verb != 'click', 'error':'stale'})
            elif event['type'] == 'media.frame.request':
                seq = next(packets)
                await session.handle_binary(MEDIA_HEADER.pack(1,seq,seq) + image('white'))
                await session.handle_json(json.dumps({'type':'media.frame.result', 'data':{
                    'request_id':event['data']['request_id'], 'seq':seq, 'ok':True}}))

        base = SkyDiveRuntime(cfg, llm=Model(), asr=MockASR())
        session = SkydiveAppSession(SimpleNamespace(send_text=send), base)
        await session.handle_json(json.dumps({'type':'session.create','data':{
            'mode':'drive', 'capabilities':['fresh_frame','verified_pointer'], 'live':False}}))
        await session.handle_binary(MEDIA_HEADER.pack(1,1.,1)+image('black'))
        await session.handle_json(json.dumps({'type':'input.text.append','data':{'text':'Check the button in the current window'}}))
        result = await asyncio.wait_for(session.runtime._active_task, 10)
        assert result['status'] != 'error', result
        assert sent[0] == ('click',2)
        assert not any(name == 'type' for name, _ in sent)

    asyncio.run(run())
