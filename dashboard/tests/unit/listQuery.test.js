import assert from 'node:assert/strict'
import { test } from 'node:test'
import { buildQuery, readQuery } from '../../src/utils/useListQuery.js'

const refs = (values) => Object.fromEntries(Object.entries(values).map(([key, value]) => [key, { value }]))

test('reads the view back from the URL', () => {
  assert.equal(readQuery('open', 'all'), 'open')
  assert.equal(readQuery('3', 1), 3)
  assert.equal(readQuery(undefined, ''), '')
  assert.deepEqual(readQuery('{"customer":"Ananya"}', {}), { customer: 'Ananya' })
})

test('falls back to the default on a broken value', () => {
  assert.equal(readQuery('abc', 1), 1)
  assert.deepEqual(readQuery('{oops', {}), {})
})

test('keeps defaults out of the URL and other keys untouched', () => {
  const defaults = { tab: 'all', page: 1, filters: {} }
  const query = buildQuery(refs({ tab: 'closed', page: 1, filters: { total: 5 } }), defaults, { tab: 'open', other: 'x' })
  assert.deepEqual(query, { tab: 'closed', filters: '{"total":5}', other: 'x' })
  assert.deepEqual(buildQuery(refs({ tab: 'all', page: 1, filters: {} }), defaults, { tab: 'closed' }), {})
})

test('a list with no recorded view is linked bare', async () => {
  const { listRoute } = await import('../../src/utils/useListQuery.js')
  assert.deepEqual(listRoute('/never-opened'), { path: '/never-opened', query: {} })
})
