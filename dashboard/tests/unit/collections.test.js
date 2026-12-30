import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { test } from 'node:test'

const moduleUrl = (source) => `data:text/javascript;base64,${Buffer.from(source).toString('base64')}`
let moduleInstance = 0

async function loadCollectionsModule(state) {
  const source = await readFile(new URL('../../src/data/collections.js', import.meta.url), 'utf8')
  globalThis.collectionsTest = state
  const imports = {
    vue: `export { computed } from '${import.meta.resolve('vue')}'`,
    'frappe-ui':
      'export const toast = { info: (...args) => globalThis.collectionsTest.toast.info(...args), success: (...args) => globalThis.collectionsTest.toast.success(...args) }',
    './api':
      'export const useAdminRead = () => globalThis.collectionsTest.read; export const useAdminAction = (path) => globalThis.collectionsTest.actions[path]; export const trySubmit = (...args) => globalThis.collectionsTest.trySubmit(...args)',
    '../utils/confirmDialog': 'export const askValue = (options) => globalThis.collectionsTest.askValue(options)',
    './translation': 'export const __ = (message, args = []) => message.replace(/\\{(\\d+)\\}/g, (_, index) => args[index])',
  }
  let transformed = `${source}\n// instance ${++moduleInstance}`
  for (const [path, stub] of Object.entries(imports)) transformed = transformed.replace(`'${path}'`, `'${moduleUrl(stub)}'`)
  return import(moduleUrl(transformed))
}

test('loads asked for while one is in flight share it instead of aborting it', async () => {
  const pending = []
  const { loadCollections } = await loadCollectionsModule({
    read: { data: null, error: null, fetch: () => new Promise((resolve) => pending.push(resolve)) },
    actions: {
      'catalog.add_products_to_collection': {},
      'catalog.remove_products_from_collection': {},
    },
    toast: {},
    trySubmit: () => true,
    askValue: () => {},
  })

  const first = loadCollections()
  assert.equal(loadCollections(), first)
  assert.equal(pending.length, 1)

  pending[0]()
  await first
  loadCollections()
  assert.equal(pending.length, 2)
})

test('pickCollectionFor uses explicit confirm labels and reports unchanged selections with info toasts', async () => {
  const prompts = []
  const toasts = []
  const addAction = { data: null }
  const removeAction = { data: null }
  const { pickCollectionFor } = await loadCollectionsModule({
    read: { data: [{ label: 'Summer', value: 'summer' }], error: null, fetch: async () => {} },
    actions: {
      'catalog.add_products_to_collection': addAction,
      'catalog.remove_products_from_collection': removeAction,
    },
    toast: {
      info: (message) => toasts.push({ kind: 'info', message }),
      success: (message) => toasts.push({ kind: 'success', message }),
    },
    trySubmit: async () => true,
    askValue: (options) => prompts.push(options),
  })

  await pickCollectionFor(['TEE-1'], { label: 'Cotton tee', mode: 'add' })
  assert.equal(prompts.at(-1).confirmLabel, 'Add to collection')
  addAction.data = { updated: [], collection: 'Summer' }
  await prompts.at(-1).submit('summer')
  assert.deepEqual(toasts.at(-1), { kind: 'info', message: 'Already in Summer' })

  await pickCollectionFor(['TEE-1', 'TEE-2'], { label: '2 products', mode: 'remove' })
  assert.equal(prompts.at(-1).confirmLabel, 'Remove from collection')
  removeAction.data = { updated: [], collection: 'Summer' }
  await prompts.at(-1).submit('summer')
  assert.deepEqual(toasts.at(-1), { kind: 'info', message: 'None of the selected products are in Summer' })

  removeAction.data = { updated: ['TEE-1'], collection: 'Summer' }
  await prompts.at(-1).submit('summer')
  assert.deepEqual(toasts.at(-1), { kind: 'success', message: '1 product removed from Summer' })
})
