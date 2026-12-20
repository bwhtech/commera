import assert from 'node:assert/strict'
import { test } from 'node:test'
import { isInteractiveTarget, shouldIgnoreEnter, stepRowKey } from '../../src/utils/useListKeyboard.js'

test('stepRowKey starts at an end, moves one row, and holds at either end', () => {
  const keys = ['a', 'b', 'c']
  assert.equal(stepRowKey(keys, null, 1), 'a')
  assert.equal(stepRowKey(keys, null, -1), 'c')
  assert.equal(stepRowKey(keys, 'a', 1), 'b')
  assert.equal(stepRowKey(keys, 'b', -1), 'a')
  assert.equal(stepRowKey(keys, 'c', 1), 'c')
  assert.equal(stepRowKey(keys, 'a', -1), 'a')
  assert.equal(stepRowKey(keys, 'gone', 1), 'a')
  assert.equal(stepRowKey([], null, 1), null)
})

// A stand-in element: `closest` matches when any of its own selectors is in the query.
function element(matches = [], extra = {}) {
  return {
    closest: (selector) => (matches.some((match) => selector.includes(match)) ? {} : null),
    ...extra,
  }
}
const page = (openSelector = null) => ({
  querySelector: (selector) => (openSelector && selector.includes(openSelector) ? {} : null),
})

test('isInteractiveTarget is true for fields and content-editable elements', () => {
  assert.equal(isInteractiveTarget(element(['input']), page()), true)
  assert.equal(isInteractiveTarget(element(['textarea']), page()), true)
  assert.equal(isInteractiveTarget(element(['select']), page()), true)
  assert.equal(isInteractiveTarget(element([], { isContentEditable: true }), page()), true)
})

test('isInteractiveTarget is true inside or while an overlay is open', () => {
  assert.equal(isInteractiveTarget(element(['[role="menu"]']), page()), true)
  assert.equal(isInteractiveTarget(element(), page('[role="dialog"]')), true)
  assert.equal(isInteractiveTarget(element(), page('[role="menu"][data-state="open"]')), true)
})

test('isInteractiveTarget is false for the page body with nothing open', () => {
  assert.equal(isInteractiveTarget(element(), page()), false)
  assert.equal(isInteractiveTarget(null, page()), false)
})

test('shouldIgnoreEnter yields to focused controls and other rows, but not the highlighted row itself', () => {
  const control = (isHighlightedRow) => ({
    closest: () => ({ matches: () => isHighlightedRow }),
  })
  assert.equal(shouldIgnoreEnter(element()), false)
  assert.equal(shouldIgnoreEnter(control(false)), true)
  assert.equal(shouldIgnoreEnter(control(true)), false)
})
