import assert from 'node:assert/strict'
import { test } from 'node:test'
import { nextTick, toRefs } from 'vue'

const saved = new Map()
globalThis.window = {
  localStorage: {
    getItem: (key) => saved.get(key) ?? null,
    setItem: (key, value) => saved.set(key, String(value)),
    removeItem: (key) => saved.delete(key),
  },
  addEventListener() {},
  removeEventListener() {},
  dispatchEvent() {},
}
globalThis.Storage ??= class {}
globalThis.document ??= { addEventListener() {}, removeEventListener() {} }
const { useDialogDraft } = await import('../../src/data/useDialogDraft.js')

globalThis.user = 'shop@example.com'
const KEY = 'commera:draft:shop@example.com:test-dialog'
const empty = () => ({ title: '', rows: [] })

test('typing is saved, and a later open of the same dialog restores it', async () => {
  saved.clear()
  const { draft } = useDialogDraft('test-dialog', empty)
  const { title } = toRefs(draft)
  title.value = 'Linen shirt'
  draft.rows.push('Color')
  await nextTick()
  assert.deepEqual(JSON.parse(saved.get(KEY)), { version: 1, draft: { title: 'Linen shirt', rows: ['Color'] } })
  assert.deepEqual({ ...useDialogDraft('test-dialog', empty).draft }, { title: 'Linen shirt', rows: ['Color'] })
})

test('discarding empties the draft in place, so refs taken from it keep working', async () => {
  saved.clear()
  const { draft, resetDraft } = useDialogDraft('test-dialog', empty)
  const { title } = toRefs(draft)
  title.value = 'Linen shirt'
  resetDraft()
  assert.equal(title.value, '')
  title.value = 'Wool coat'
  await nextTick()
  assert.equal(JSON.parse(saved.get(KEY)).draft.title, 'Wool coat')
})

test('a corrupt stored value opens an empty draft', () => {
  saved.clear()
  saved.set(KEY, '{"version":1,"draft":')
  assert.deepEqual({ ...useDialogDraft('test-dialog', empty).draft }, empty())
})
