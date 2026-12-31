import assert from 'node:assert/strict'
import { test } from 'node:test'
import { findCode, isPartOfCode, toDigits } from '../../src/utils/oneTimeCode.js'

test('a code keeps its digits, whatever surrounds them', () => {
  assert.equal(toDigits('482 193'), '482193')
  assert.equal(toDigits('48219377'), '482193')
})

test('Arabic and Persian digits count as digits', () => {
  assert.equal(toDigits('٤٨٢١٩٣'), '482193')
  assert.equal(toDigits('۴۸۲۱۹۳'), '482193')
})

test('a pasted sentence gives its code, and not its other numbers', () => {
  assert.equal(findCode('Your 6-digit code is 482193.'), '482193')
  assert.equal(findCode('Expires in 10 minutes. Code: 482 193'), '482193')
  assert.equal(findCode('الرمز ٤٨٢١٩٣'), '482193')
  assert.equal(findCode('482193, or 771204'), null)
  assert.equal(findCode('Order 48219377'), null)
})

test('only a few digits on their own join what is typed', () => {
  assert.equal(isPartOfCode('193'), true)
  assert.equal(isPartOfCode('Your 6-digit code'), false)
})
