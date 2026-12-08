import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  hasShippingSpecs,
  lowStockLabel,
  lowStockRows,
  orderWord,
  shippingSummary,
} from '../../src/components/product/productDetail.js'

const product = {
  title: 'Faux Fur Jacket',
  restock_level: 2,
  variants: [
    { name: 'pink', option: 'Pink', images: ['pink.jpg'], sizes: [{ item_code: 'P-S', size: 'S', stock: 5 }, { item_code: 'P-XL', size: 'XL', stock: 0 }] },
    { name: 'lilac', option: 'Lilac', images: [], sizes: [{ item_code: 'L-L', size: 'L', stock: 1 }] },
  ],
}

test('needs stock lists the sizes at or under the low-stock level, emptiest first, with their color', () => {
  assert.deepEqual(lowStockRows(product), [
    { id: 'P-XL', variant: 'pink', title: 'Pink · XL', image: 'pink.jpg', stock: 0 },
    { id: 'L-L', variant: 'lilac', title: 'Lilac · L', image: undefined, stock: 1 },
  ])
})

test('a product without colors or sizes names the row after itself', () => {
  const single = { title: 'Mug', variants: [{ name: 'mug', option: 'Standard', sizes: [{ item_code: 'MUG', size: 'One Size', stock: 0 }] }] }
  assert.equal(lowStockRows(single)[0].title, 'Mug')
})

test('sold out reads red and in words; running low reads amber with what is left', () => {
  assert.deepEqual(lowStockLabel(0), { text: 'Sold out', tone: 'text-ink-red-7' })
  assert.deepEqual(lowStockLabel(1), { text: '1 left', tone: 'text-ink-amber-8' })
})

test('one order is an order', () => {
  assert.equal(orderWord(1), 'order')
  assert.equal(orderWord(0), 'orders')
  assert.equal(orderWord(3), 'orders')
})

test('the folded Shipping section sums up what is set', () => {
  const empty = { weight: null, length: 0, width: '', height: null }
  assert.equal(hasShippingSpecs(empty), false)
  assert.equal(shippingSummary(empty), 'Not set')
  assert.equal(shippingSummary({ ...empty, weight: 0.5 }), '0.5 kg')
  assert.equal(shippingSummary({ weight: 0.5, length: 30, width: 20, height: 5 }), '0.5 kg · 30 × 20 × 5 cm')
  assert.equal(shippingSummary({ ...empty, length: 30 }), '30 × – × – cm')
  assert.equal(hasShippingSpecs(empty, ['weight']), true)
  assert.equal(shippingSummary({ ...empty, length: 30 }, ['weight']), 'Weight varies · 30 × – × – cm')
  assert.equal(shippingSummary({ ...empty, weight: 1 }, ['height']), '1 kg · Box size varies')
})
