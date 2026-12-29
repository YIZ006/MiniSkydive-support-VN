"""Restricted stdio entry point for the Windows Harness distribution."""
import asyncio
import ctypes
import json
import os
import re
import sys

from skydive_agent.mcp_server import SkydiveMCPServer

APPS = ('notepad', 'calc', 'mspaint')
FIELDS = {'computer_screenshot': None, 'computer_action': 'command', 'computer_open': 'app'}


def tool(name, field):
    schema = {'type': 'object', 'additionalProperties': False, 'properties': {}}
    if field:
        schema['properties'][field] = {'type': 'string'}
        schema['required'] = [field]
    return {'name': name, 'description': 'Windows, local approval required. One click/move X Y, type "text", or open notepad/calc/mspaint.', 'inputSchema': schema}


def validate(name, args):
    field = FIELDS[name]
    if not isinstance(args, dict) or set(args) != ({field} if field else set()):
        raise ValueError('Invalid arguments')
    if not field:
        return 'Chụp màn hình và gửi ảnh vào cuộc trò chuyện (có thể tới nhà cung cấp AI)?', {}
    value = args[field]
    if not isinstance(value, str) or not value.isprintable():
        raise ValueError('Expected printable text')
    if field == 'app' and value in APPS:
        params = {'app': value}
    elif field == 'command' and re.fullmatch(r'(?:click|move) [0-9]{1,4} [0-9]{1,4}|type "[^"\\]{1,180}"', value):
        params = {'commands': [value]}
    else:
        raise ValueError('Unsupported command or app')
    return f'Cho phép thao tác sau? Máy sẽ chụp màn hình nội bộ để định vị. Kiểm tra cửa sổ đích.\n\n{field}: {value}', {**params, 'return_screenshot': False}


class DesktopServer(SkydiveMCPServer):
    async def handle_message(self, msg):
        if msg.get('method') == 'tools/list' and 'id' in msg:
            return {'jsonrpc': '2.0', 'id': msg['id'], 'result': {'tools': [tool(*pair) for pair in FIELDS.items()]}}
        return await super().handle_message(msg)

    async def handle_tool_call(self, name, arguments):
        try:
            prompt, params = validate(name, arguments)
            if ctypes.windll.user32.MessageBoxW(None, prompt, 'MiniSkydive VN — DeepSeek Harness', 0x50134) != 6:
                raise ValueError('User declined. Do not retry.')
        except (KeyError, ValueError, OSError) as exc:
            return {'isError': True, 'content': [{'type': 'text', 'text': str(exc)}]}
        # computer_open normally dispatches back into handle_tool_call; use a fixed command instead.
        if name == 'computer_open':
            name = 'computer_action'
            params = {'commands': ['open_app "' + params['app'] + '"'], 'return_screenshot': False}
        return await super().handle_tool_call(name, params)


async def serve():
    os.environ['SKYDIVE_TARGET'] = 'windows'
    server = DesktopServer()
    for line in sys.stdin.buffer:
        reply = await server.handle_message(json.loads(line))
        if reply is not None:
            print(json.dumps(reply), flush=True)


if __name__ == '__main__':
    asyncio.run(serve())
