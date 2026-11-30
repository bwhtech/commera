import assert from 'node:assert/strict'
import { test } from 'node:test'
import { defaultsDraft, hasDefaultPrice } from '../../src/data/product.js'
import { overridesPrice } from '../../src/data/variants.js'

test('the defaults draft reads the prices as every price form does', () => {
  const draft = defaultsDraft({ default_rate: 120, sale_rate: 100, weight: 0.4, length: 30, width: null, height: 5 })
  assert.deepEqual(draft, {
    defaultPrice: 100,
    defaultOriginalPrice: 120,
    weight: 0.4,
    length: 30,
    width: null,
    height: 5,
  })
})

test('an equal compare-at rate is no original price', () => {
  assert.equal(defaultsDraft({ default_rate: 90, sale_rate: 90 }).defaultOriginalPrice, null)
})

test('a product without a default price has none', () => {
  assert.equal(hasDefaultPrice({ defaults: { default_rate: null, sale_rate: null } }), false)
  assert.equal(hasDefaultPrice({ defaults: null }), false)
  assert.equal(hasDefaultPrice({ defaults: { default_rate: 50, sale_rate: null } }), true)
})

test('a color overrides the default when any of its sizes has its own price', () => {
  assert.equal(overridesPrice({ sizes: [{ overrides_price: false }, { overrides_price: true }] }), true)
  assert.equal(overridesPrice({ sizes: [{ overrides_price: false }] }), false)
})
