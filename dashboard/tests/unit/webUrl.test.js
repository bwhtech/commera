import assert from 'node:assert/strict'
import { test } from 'node:test'
import { webUrl } from '../../src/utils/webUrl.js'

test('only web addresses and paths on this site are links', () => {
  for (const url of ['https://carrier.example/label.pdf', 'http://carrier.example/1', '/private/files/label.pdf']) {
    assert.equal(webUrl(url), url)
  }
  for (const url of ['javascript:alert(1)', ' java\nscript:alert(1)', 'data:text/html,x', 'blob:https://x/1', 'https://', '', null]) {
    assert.equal(webUrl(url), null)
  }
})
