import assert from 'node:assert/strict'
import { test } from 'node:test'
import { code128 } from '../../src/components/order/code128.js'

// Independently identify the symbols used in these fixtures from their standard patterns.
const decoding = {
  111242: 80,
  132131: 44, 112313: 36,
  231311: 41, 231113: 40, 132113: 37, 133121: 47, 311321: 55, 321221: 26, 112232: 12, 222221: 2,
  212222: 0, 222122: 1, 121223: 3, 121322: 4, 131222: 5, 122312: 7,
  221213: 9, 122132: 13, 123122: 16, 123221: 17, 223211: 18, 221132: 19,
  221231: 20, 213212: 21, 223112: 22, 312131: 23, 311222: 24, 321122: 25,
  132311: 38, 112133: 42, 213131: 53, 311123: 54, 411212: 86,
  131123: 34, 111323: 33, 113123: 45, 313121: 48, 211331: 49, 231131: 50,
  213113: 51, 312311: 58, 331121: 56, 114131: 100,
}
function decode(encoded) {
  const widths = encoded.bars.map((bar) => bar.width)
  assert.equal(widths.splice(0, 6).join(''), '211214')
  assert.equal(widths.splice(-7).join(''), '2331112')
  const checksumPattern = widths.splice(-6).join('')
  const symbols = []
  while (widths.length) {
    const symbol = decoding[widths.splice(0, 6).join('')]
    assert.notEqual(symbol, undefined)
    symbols.push(symbol)
  }
  const checksum = (104 + symbols.reduce((sum, symbol, index) => sum + symbol * (index + 1), 0)) % 103
  // Checksum uses the same standard lookup, separate from the encoder.
  assert.equal(decoding[checksumPattern], checksum)
  assert.equal(encoded.bars[0].x, 10)
  const last = encoded.bars.at(-1)
  assert.equal(encoded.width - last.x - last.width, 10)
  return String.fromCharCode(...symbols.map((symbol) => symbol + 32))
}
for (const value of ['1490 2231 8876', 'SAL-ORD-2026-00012', 'AWB-99X']) {
  test(`Code 128B round trips ${value}`, () => assert.equal(decode(code128(value)), value))
}
test('unsupported characters do not produce a misleading barcode', () => {
  assert.deepEqual(code128('क'), { bars: [], width: 0 })
})
