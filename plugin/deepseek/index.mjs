import { execFile } from 'node:child_process'
import { fileURLToPath } from 'node:url'

export const name = 'miniskydive-vn'
export const inject = ['tools']
const exe = fileURLToPath(new URL('./bin/miniskydive-mcp.exe', import.meta.url))
const definitions = [
  ['status', 'Check the bundled Windows MCP server and list tools. No desktop access.'],
  ['screenshot', 'Capture screen with local approval. Image may be sent to the model.'],
  ['open', 'Open a permitted Windows app after local approval.', 'app', 'notepad, calc or mspaint'],
  ['action', 'One approved action on current Windows desktop. Never enter secrets. No automatic retries.', 'command', 'click X Y or move X Y in screenshot pixels, or type "text" (one line, max 180 characters)'],
]

// Harness model requests use durable attachment references, not MCP base64 blocks.
export async function toHarnessContent(content, ctx) {
  const blocks = []
  for (const part of content) {
    if (part.type === 'text') blocks.push({ type: 'text', text: part.text })
    else if (part.type === 'image') {
      try {
        const attachment = await ctx.attachments.saveImage({
          data: Buffer.from(part.data, 'base64'), mediaType: part.mimeType,
        })
        if (!attachment?.attachmentId) throw Error('Missing image reference')
        blocks.push({ type: 'image', attachment })
      } catch {
        blocks.push({ type: 'text', text: 'Harness could not store the screenshot. No image attached. Do not retry automatically.' })
      }
    }
  }
  return blocks
}

async function request(operation, args, ctx) {
  if (process.platform !== 'win32' || process.arch !== 'x64') throw Error('Requires Windows x64')
  const messages = [
    { id: 1, method: 'initialize', params: { protocolVersion: '2024-11-05', capabilities: {}, clientInfo: { name, version: '1.1.1' } } },
    { method: 'notifications/initialized' },
    { id: 2, method: 'tools/list' },
  ]
  if (operation !== 'status') messages.push({ id: 3, method: 'tools/call', params: { name: `computer_${operation}`, arguments: args } })
  const stdout = await new Promise((resolve, reject) => {
    const child = execFile(exe, [], { windowsHide: true, maxBuffer: 12 * 1024 * 1024, timeout: 120000 }, (err, text) => err ? reject(err) : resolve(text))
    child.stdin.on('error', reject)
    child.stdin.end(messages.map(msg => JSON.stringify({ jsonrpc: '2.0', ...msg }) + '\n').join(''))
  })
  const replies = stdout.trim().split(/\r?\n/).map(line => JSON.parse(line))
  const result = id => {
    const reply = replies.find(r => r.id === id)
    if (!reply?.result) throw Error(reply?.error?.message ?? 'Missing MCP response')
    return reply.result
  }
  const server = result(1).serverInfo
  const tools = result(2).tools.map(t => t.name)
  if (operation === 'status') return `${server.name} ready (bundled Windows MCP): ${tools.join(', ')}`
  const answer = result(3)
  if (answer.isError) throw Error(answer.content[0].text)
  return JSON.stringify(await toHarnessContent(answer.content, ctx))
}

let busy = false
export function apply(ctx) {
  for (const [op, description, field, hint] of definitions) {
    ctx.tools.register({
      name: `miniskydive_${op}`, description,
      parameters: field ? { [field]: { type: 'string', required: true, description: hint } } : {},
      output: { schema: { type: 'string' }, render: (_, value) => op === 'status' ? [{ type: 'text', text: value }] : JSON.parse(value) },
      async execute(args) {
        if (busy) throw Error('MiniSkydive is awaiting a previous request. Do not retry automatically.')
        busy = true
        try { return await request(op, field ? { [field]: args[field] } : {}, ctx) }
        finally { busy = false }
      },
    })
  }
}
