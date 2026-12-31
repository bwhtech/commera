import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  formatNameList,
  hasPrice,
  isOriginalPriceValid,
  priceInputRates,
  priceInputs,
} from '../../src/data/product.js'

test('a discounted product loads as what the shopper pays and its struck-through original price', () => {
  assert.deepEqual(priceInputs({ default_rate: 1299, sale_rate: 999 }), { price: 999, originalPrice: 1299 })
})

test('products without a crossed-out price load with null originalPrice', () => {
  assert.deepEqual(priceInputs({ default_rate: null, sale_rate: 999 }), { price: 999, originalPrice: null })
  assert.deepEqual(priceInputs({ default_rate: 1299, sale_rate: null }), { price: 1299, originalPrice: null })
  assert.deepEqual(priceInputs({ default_rate: 999, sale_rate: 999 }), { price: 999, originalPrice: null })
  assert.deepEqual(priceInputs({ default_rate: 800, sale_rate: 999 }), { price: 999, originalPrice: null })
  assert.deepEqual(priceInputs(undefined), { price: null, originalPrice: null })
})

test('an original price above the price saves as the crossed-out rate', () => {
  assert.deepEqual(priceInputRates({ price: 999, originalPrice: 1299 }), { default_rate: 1299, sale_rate: 999 })
})

test('an empty original price charges the price and crosses nothing out', () => {
  for (const originalPrice of [null, '', 0]) {
    const rates = priceInputRates({ price: 999, originalPrice })
    assert.deepEqual(rates, { default_rate: 999, sale_rate: 999 })
    assert.equal(priceInputs(rates).originalPrice, null)
  }
})

test('every loaded shape saves back to what it loaded from', () => {
  for (const rated of [
    { default_rate: 1299, sale_rate: 999 },
    { default_rate: null, sale_rate: 999 },
    { default_rate: 1299, sale_rate: null },
    { default_rate: 999, sale_rate: 999 },
  ]) {
    const saved = priceInputRates(priceInputs(rated))
    assert.deepEqual(priceInputs(saved), priceInputs(rated), JSON.stringify(rated))
  }
})

test('an original price must be above the price', () => {
  assert.equal(isOriginalPriceValid({ price: 999, originalPrice: 1299 }), true)
  assert.equal(isOriginalPriceValid({ price: 999, originalPrice: null }), true)
  assert.equal(isOriginalPriceValid({ price: 999, originalPrice: '' }), true)
  assert.equal(isOriginalPriceValid({ price: 999, originalPrice: 999 }), false)
  assert.equal(isOriginalPriceValid({ price: 1299, originalPrice: 999 }), false)
})

test('a missing price is refused', () => {
  for (const price of [null, undefined, '', 0]) assert.equal(hasPrice(price), false)
  assert.equal(hasPrice(999), true)
})

test('formatNameList caps long option lists at 3 names with an Oxford comma', () => {
  assert.equal(formatNameList([]), '')
  assert.equal(formatNameList(['Red']), 'Red')
  assert.equal(formatNameList(['Red', 'Blue']), 'Red and Blue')
  assert.equal(formatNameList(['Red', 'Blue', 'Green']), 'Red, Blue, and Green')
  assert.equal(formatNameList(['Red', 'Blue', 'Green', 'Black', 'White', 'Navy', 'Sand']), 'Red, Blue, Green, and 4 more')
})
