import assert from 'node:assert/strict'
import { test } from 'node:test'
import {
  hasNoStock,
  hasShippingSpecs,
  lowStockRows,
  orderWord,
  sharedPriceRates,
  shippingSummary,
  unitsToShip,
  variantTableLayout,
} from '../../src/components/product/productDetail.js'

const product = {
  title: 'Faux Fur Jacket',
  variants: [
    { name: 'pink', option: 'Pink', images: ['pink.jpg'], sizes: [{ item_code: 'P-S', size: 'S', stock: 5, restock_level: 2 }, { item_code: 'P-XL', size: 'XL', stock: 0, restock_level: 2 }] },
    { name: 'lilac', option: 'Lilac', images: [], sizes: [{ item_code: 'L-L', size: 'L', stock: 8, restock_level: 10 }] },
  ],
}

test('needs stock lists the sizes at or under their own low-stock level, emptiest first, with their color', () => {
  assert.deepEqual(lowStockRows(product), [
    { id: 'P-XL', variant: 'pink', title: 'Pink · XL', image: 'pink.jpg', stock: 0 },
    { id: 'L-L', variant: 'lilac', title: 'Lilac · L', image: undefined, stock: 8 },
  ])
})

test('a product without colors or sizes names the row after itself', () => {
  const single = { title: 'Mug', variants: [{ name: 'mug', option: 'Standard', sizes: [{ item_code: 'MUG', size: 'One Size', stock: 0 }] }] }
  assert.equal(lowStockRows(single)[0].title, 'Mug')
})

test('a product with nothing in stock anywhere has no stock yet', () => {
  assert.equal(hasNoStock(product), false)
  const empty = { variants: [{ sizes: [{ stock: 0 }, { stock: null }] }, { sizes: [{ stock: -1 }] }] }
  assert.equal(hasNoStock(empty), true)
})

test('one price for all keeps each color its crossed-out price unless one is typed', () => {
  assert.deepEqual(sharedPriceRates({ price: 500, originalPrice: null }, { originalPriceVaries: true }), { sale_rate: 500 })
  assert.deepEqual(sharedPriceRates({ price: 500, originalPrice: 700 }, { originalPriceVaries: true }), {
    default_rate: 700,
    sale_rate: 500,
  })
  assert.deepEqual(sharedPriceRates({ price: 500, originalPrice: null }), { default_rate: 500, sale_rate: 500 })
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

test('units ordered but not shipped read the same on every product surface', () => {
  assert.equal(unitsToShip(1), '1 unit to ship')
  assert.equal(unitsToShip(3), '3 units to ship')
})

test('a Status column keeps the variant table narrow until lg, so the names keep their width', () => {
  const withStatus = variantTableLayout(true)
  assert.equal(withStatus.columns.md, undefined)
  assert.equal(withStatus.columns.lg.length, 5)
  assert.deepEqual([withStatus.compactQuery, withStatus.wideOnly, withStatus.compactOnly], ['(max-width: 1023.98px)', 'max-lg:hidden', 'lg:hidden'])

  const plain = variantTableLayout(false)
  assert.equal(plain.columns.md.length, 4)
  assert.deepEqual([plain.compactQuery, plain.wideOnly, plain.compactOnly], ['(max-width: 767.98px)', 'max-md:hidden', 'md:hidden'])

  const untrackedWithStatus = variantTableLayout(true, false)
  assert.equal(untrackedWithStatus.columns.lg.length, 4)
  const untrackedPlain = variantTableLayout(false, false)
  assert.equal(untrackedPlain.columns.md.length, 3)
})

test('a non-stock product never asks for stock or reads as having no stock', () => {
  const giftCard = {
    title: 'Store Gift Card',
    tracks_stock: false,
    variants: [{ name: 'gc', option: 'Standard', sizes: [{ item_code: 'GC-50', size: '50', stock: null }] }],
  }
  assert.deepEqual(lowStockRows(giftCard), [])
  assert.equal(hasNoStock(giftCard), false)
})
