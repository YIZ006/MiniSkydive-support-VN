import { statSync } from 'node:fs'
import { delimiter, isAbsolute, join } from 'node:path'

export const name = 'miniskydive-vn'
export const inject = ['tools']

export function apply(ctx) {
  ctx.tools.register({
    name: 'miniskydive_status',
    description: 'Check for the MiniSkydive MCP launcher on PATH without starting it or accessing the desktop.',
    parameters: {},
    output: {
      schema: { type: 'string' },
      render: (_, text) => [{ type: 'text', text }],
    },
    async execute() {
      const exe = process.platform === 'win32' ? 'skydive-agent-mcp.exe' : 'skydive-agent-mcp'
      const found = (process.env.PATH ?? '').split(delimiter).some(dir => {
        if (!isAbsolute(dir)) return false
        try { return statSync(join(dir, exe)).isFile() } catch { return false }
      })
      return found ? `${exe} found on PATH; MCP connection not tested.` : `${exe} not found on Harness PATH. Check the MiniSkydive Python environment.`
    },
  })
}
