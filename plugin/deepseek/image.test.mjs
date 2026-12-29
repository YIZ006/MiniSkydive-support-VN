import test from 'node:test'
import assert from 'node:assert/strict'
import { toHarnessContent } from './index.mjs'

const text = { type: 'text', text: 'Screenshot' }
const input = [text, { type: 'image', data: 'AQID', mimeType: 'image/jpeg' }]
test('MCP data becomes a Harness reference, never inline base64', async () => {
  const ref = { attachmentId: 'test', width: 1, height: 1, bytes: 3, mediaType: 'image/jpeg' }
  const attachments = { async saveImage({data, mediaType}) {
    assert.deepEqual([...data], [1, 2, 3])
    assert.equal(mediaType, ref.mediaType)
    return ref
  } }
  assert.deepEqual(await toHarnessContent(input, {attachments}), [text, {type:'image', attachment:ref}])
})
test('unavailable or failed storage returns text only', async () => {
  for (const attachments of [undefined, {saveImage: async () => ({})}, {saveImage: async () => {throw Error('failed')}}]) {
    const result = await toHarnessContent(input, {attachments})
    assert.deepEqual(result.map(x => x.type), ['text','text'])
    assert.match(result[1].text, /No image attached/)
    assert.ok(!JSON.stringify(result).includes('AQID'))
  }
})
