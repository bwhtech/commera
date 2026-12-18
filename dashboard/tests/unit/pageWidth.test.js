import assert from 'node:assert/strict'
import { test } from 'node:test'
import postcss from 'postcss'
import pageWidthQueries from '../../pageWidthQueries.js'

const convert = (params) => postcss([pageWidthQueries()]).process(`@media ${params} { a { color: red } }`, { from: undefined }).root.first

test('width breakpoints query the page, so Flow docking beside it counts', () => {
  for (const [media, container] of [
    ['(min-width: 1024px)', 'page (min-width: 1024px)'],
    ['(max-width: 639.98px)', 'page (max-width: 639.98px)'],
    ['not all and (min-width: 640px)', 'page (not ((min-width: 640px)))'],
    ['(min-width: 640px) and (max-width: 1023px)', 'page (min-width: 640px) and (max-width: 1023px)'],
  ]) {
    const rule = convert(media)
    assert.deepEqual([rule.name, rule.params], ['container', container])
  }
})

test('queries about the device stay media queries', () => {
  for (const media of ['print', '(pointer: coarse)', '(hover: hover) and (pointer: fine)', '(prefers-reduced-motion: reduce)']) {
    const rule = convert(media)
    assert.deepEqual([rule.name, rule.params], ['media', media])
  }
})
