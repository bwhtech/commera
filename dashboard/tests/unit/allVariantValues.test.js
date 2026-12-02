import assert from 'node:assert/strict'
import { test } from 'node:test'
import { sharedValues } from '../../src/data/product.js'

const size = (sale, original, weight = 0, length = 0) => ({
  sale_rate: sale,
  default_rate: original,
  weight,
  length,
  width: 0,
  height: 0,
})

test('a value every variant shares fills the field', () => {
  const { values, varies } = sharedValues([size(100, 120, 0.5, 30), size(100, 120, 0.5, 30)])
  assert.deepEqual(values, { price: 100, originalPrice: 120, weight: 0.5, length: 30, width: null, height: null })
  assert.deepEqual(varies, [])
})

test('a variant with another value makes that field vary', () => {
  const { values, varies } = sharedValues([size(100, 120, 0.5), size(80, 120, 0.5)])
  assert.equal(values.price, null)
  assert.equal(values.originalPrice, 120)
  assert.deepEqual(varies, ['price'])
})

test('one variant with an original price and one without varies', () => {
  const { values, varies } = sharedValues([size(100, 120), size(100, 100)])
  assert.equal(values.originalPrice, null)
  assert.deepEqual(varies, ['originalPrice'])
})
