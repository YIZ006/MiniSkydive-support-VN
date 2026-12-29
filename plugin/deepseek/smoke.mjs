// Run with node after building. Never grants desktop access.
import assert from 'node:assert/strict'
import { apply } from './index.mjs'
const tools = new Map()
apply({ tools: { register: tool => tools.set(tool.name, tool) } })
assert.equal(tools.size, 4)
process.env.PATH = `${process.env.SystemRoot}\\System32`
const status = await tools.get('miniskydive_status').execute({})
console.log(status)
assert.match(status, /ready .*computer_screenshot, computer_action, computer_open/)
await assert.rejects(tools.get('miniskydive_action').execute({command:'click 1 1\nclick 2 2'}), /Expected printable/)
await assert.rejects(tools.get('miniskydive_open').execute({app:'not-in-allowlist'}), /Unsupported command/)
console.log('Standalone handshake and input restrictions passed.')
