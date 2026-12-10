import assert from 'node:assert/strict'
import { test } from 'node:test'
import { fitRect } from '../../src/utils/fitRect.js'

test('a desktop position is pulled inside a tablet screen', () => {
  assert.deepEqual(fitRect({ x: 956, y: 300, width: 460, height: 560 }, { width: 768, height: 1024 }), {
    x: 292,
    y: 300,
    width: 460,
    height: 560,
  })
})

test('a window wider than the screen shrinks to fit', () => {
  const rect = fitRect({ x: 0, y: 0, width: 900, height: 900 }, { width: 600, height: 700 })
  assert.deepEqual(rect, { x: 16, y: 16, width: 568, height: 668 })
})

test('a window that fits stays put', () => {
  const rect = { x: 100, y: 100, width: 400, height: 400 }
  assert.deepEqual(fitRect(rect, { width: 1440, height: 900 }), rect)
})
