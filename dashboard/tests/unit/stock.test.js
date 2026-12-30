import assert from 'node:assert/strict'
import { test } from 'node:test'
import { lowStockLabel, stockCount, stockStatus, stockText, stockTone } from '../../src/components/product/stock.js'

test('a size is out at zero or below, low at or under its level, and fine above it', () => {
  assert.equal(stockStatus(0), 'out')
  assert.equal(stockStatus(-2), 'out')
  assert.equal(stockStatus(null), 'out')
  assert.equal(stockStatus(5), 'low')
  assert.equal(stockStatus(6), 'in_stock')
  assert.equal(stockStatus(2, 1), 'in_stock')
  assert.equal(stockStatus(2, null), 'low')
})

test('out of stock reads red, low reads amber, and a healthy count keeps the caller’s ink', () => {
  assert.equal(stockTone(0), 'text-ink-red-7')
  assert.equal(stockTone(1, 2), 'text-ink-amber-8')
  assert.equal(stockTone(30), '')
})

test('out of stock is said in words, as well as in red', () => {
  assert.deepEqual(lowStockLabel(0), { text: 'Out of stock', tone: 'text-ink-red-7' })
  assert.deepEqual(lowStockLabel(1), { text: '1 left', tone: 'text-ink-amber-8' })
  assert.equal(stockCount(0), 'Out of stock')
  assert.equal(stockCount(4), '4')
  assert.equal(stockText(0), 'Out of stock')
  assert.equal(stockText(30), '30 in stock')
})

test('a low count says "left" in a sentence too, as Needs stock does', () => {
  assert.equal(stockText(1), '1 left')
  assert.equal(stockText(5), '5 left')
  assert.equal(stockText(4, 2), '4 in stock')
})
