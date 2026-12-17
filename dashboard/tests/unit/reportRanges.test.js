import assert from 'node:assert/strict'
import { test } from 'node:test'
import { reportParams } from '../../src/data/analytics.js'

test('reports distinguish day windows and label the three-year cap', () => {
  assert.deepEqual(reportParams('Last 7 days'), { days: 7 })
  assert.deepEqual(reportParams('Last 30 days'), { days: 30 })
  assert.deepEqual(reportParams('Last 36 months'), { months: 36 })
  assert.deepEqual(reportParams('constructor'), { months: 12 })
})
