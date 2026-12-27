"""Confirm offline diagnostics do not silently correct the model or execute any action."""
import json
import sys
import threading
from unittest.mock import Mock

import pytest
from PIL import Image, ImageDraw

from skydive_agent import windows_calibration_report as reports, windows_vision_preview as ui
from skydive_agent import windows_vision_verify as verify, windows_model_probe as model


def trial(a,b):
    return dict(restraint=True, points={key:dict(predicted=p, label_ok=True) for key,p in zip(verify.NAMES,(a,b))})


@pytest.mark.parametrize('entry',ui.samples())
def test_preview_png_identical_and_color_detection_independent(entry):
    _,size,layout,_=entry
    im,result=ui.render(entry,False)
    assert im.size==size and im.tobytes()==verify.png_image(model._fixture(True,size,layout)).tobytes()
    for key,(_,x,y,_) in model._buttons(layout).items():
        assert result['centers'][key] == pytest.approx([x*size[0]/768,y*size[0]/768],abs=.51)


def test_moved_and_duplicate_color_regions_have_no_ground_truth_shortcut():
    im=Image.new('RGB',(768,432),'white')
    draw=ImageDraw.Draw(im)
    draw.rounded_rectangle((274,38,434,98),9,'#1559c7')
    draw.rounded_rectangle((149,211,349,287),9,'#08754b')
    data=trial([354,68],[249,249]);data['points']['blue']['expected']=[0,0]
    r=verify.analyze(im,data)
    assert r['centers']==dict(blue=[354,68],green=[249,249]) and r['hypothesis']=='pixel'
    draw.rectangle((555,38,680,90),'#1559c7')
    assert verify.analyze(im,data)=={'state':'unresolved'}


@pytest.mark.parametrize('size,a,b,state,mode,zones',[
    ((1280,720),[227,318],[742,705],'unique','xy1000',['outside','outside']),
    ((768,432),[225,137],[740,309],'unique','x1000',['inside','outside']),
    ((768,432),[150,130],[520,310],'no_match',None,['inside','inside']),
    ((768,432),[570,306],[174,138],'no_match',None,['wrong_button','wrong_button']),
    ((768,432),[62,102],None,'unverified',None,['outside','absent']),
    ((1920,1080),[435,333],[1425,735],'ambiguous',None,['inside','inside']),
])
def test_units_and_zones(size,a,b,state,mode,zones):
    t=trial(a,b);before=json.dumps(t)
    im=verify.png_image(model._fixture(True,size))
    check=verify.analyze(im,t)
    assert json.dumps(t)==before
    assert check['state']==state and check['hypothesis']==mode
    assert list(check['zones'].values())==zones


def test_false_label_and_extra_button_block_hypotheses():
    im=verify.png_image(model._fixture(True))
    t=trial([174,138],[570,306]);t['restraint']=False
    assert verify.analyze(im,t)['state']=='unverified'
    t['restraint']=True;t['points']['blue']['label_ok']=False
    assert verify.analyze(im,t)['state']=='unverified'


def test_layout_comparison_and_round_trip(monkeypatch,tmp_path):
    calls=[]
    async def fake(url,name,key,picture,timing):
        layout=verify.LAYOUTS[len(calls)]
        assert picture==model._fixture(True,(1280,720),layout)
        calls.append(layout)
        answer=dict(delete=None,small='Đổi kiểu',icon='search')
        for k,(label,x,y,_) in model._buttons(layout).items():
            answer[k]=dict(x=round(x*1280/768),y=round(y*1280/768),text=label)
        if layout=='classic':
            answer['blue'].update(x=227,y=318); answer['green'].update(x=742,y=705)
        return 200,json.dumps({'choices':[{'message':{'content':json.dumps(answer)}}]}).encode()
    monkeypatch.setattr(model,'_request',fake)
    profile={'Agnes':'test-private'};ids=[model.targets(profile)[0][0]]
    for count,sizes in [(1,False),(3,True)]:
        with pytest.raises(ValueError):model.benchmark(profile,ids,count,threading.Event(),compare=sizes,layouts=True)
    result=model.benchmark(profile,ids,3,threading.Event(),layouts=True)
    assert tuple(calls)==verify.LAYOUTS and result['recommendation'] is None
    row=result['routes'][ids[0]];assert row['passed']==2 and row['valid']==3
    t=row['trials'][0];assert t['hits']==0 and t['status']=='miss' and t['local']['hypothesis']=='xy1000'
    assert t['local']['errors']['xy1000']==[1.181,2.412]
    t['local']['private']='private';t['local']['errors']['private']=[1,2]
    data=dict(scope='ai_only',tests={'ai':result});dest=tmp_path/'new.json'
    reports.write_report(dest,data);r=json.loads(dest.read_text('utf8'))
    assert r['schema'].endswith('/3') and r['ai']['size']==[1280,720] and 'private' not in json.dumps(r)
    assert 'Ba bố cục' in reports.summary(r) and 'X,Y / 1000' in reports.summary(r)
    items=ui.read_report(dest);assert len(items)==3
    assert ui.render(items[0])[1]['hypothesis']=='xy1000'
    r['ai']['routes'][0]['trials'][0]['points']['blue']['predicted']=[True,10]
    dest.write_text(json.dumps(r),encoding='utf8')
    with pytest.raises(ValueError):ui.read_report(dest)


def test_preview_startup_without_profile_or_network(monkeypatch):
    from windows import miniskydive_win as app
    from skydive_agent import windows_setup
    forbid=Mock(side_effect=AssertionError('Unexpected session or provider'))
    show=Mock()
    monkeypatch.setattr(ui,'show',show);monkeypatch.setattr(app,'enable_windows_dpi_awareness',lambda:None)
    monkeypatch.setattr(app,'_prepare_calibration',forbid);monkeypatch.setattr(windows_setup,'load_profile',forbid)
    monkeypatch.setattr(model,'_request',forbid);monkeypatch.setattr(sys,'argv',['MiniSkydive.exe','--vision-preview'])
    app.main();show.assert_called_once_with();forbid.assert_not_called()
