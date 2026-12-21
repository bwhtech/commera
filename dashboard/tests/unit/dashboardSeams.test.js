import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { test } from 'node:test'
import { ref } from 'vue'

const moduleUrl = (source) => `data:text/javascript;base64,${Buffer.from(source).toString('base64')}`

test('data/format.js imports cleanly in Node without dayjs and shortDate omits only the current year', async () => {
  const source = await readFile(new URL('../../src/data/format.js', import.meta.url), 'utf8')
  assert.doesNotMatch(source, /\bdayjs\b/)

  const format = await import('../../src/data/format.js')
  const thisYear = new Date().getUTCFullYear()
  const sameYearText = format.shortDate(`${thisYear}-11-14`)
  const pastYearText = format.shortDate(`${thisYear - 1}-11-14`)

  assert.doesNotMatch(sameYearText, new RegExp(String(thisYear)))
  assert.match(pastYearText, new RegExp(String(thisYear - 1)))
  assert.equal(format.shortDate(''), '—')
})

test('stockTone honors custom restockLevel consistently across data/format.js and components/product/stock.js', async () => {
  const format = await import('../../src/data/format.js')
  const stock = await import('../../src/components/product/stock.js')

  for (const fn of [format.stockTone, stock.stockTone]) {
    assert.equal(fn(0, 10), 'text-ink-red-7')
    assert.equal(fn(8, 10), 'text-ink-amber-8')
    assert.equal(fn(4, 2), '')
    assert.equal(fn(5), 'text-ink-amber-8')
    assert.equal(fn(6), '')
  }
})

test('useUnsavedGuard prompts on route leave/update and prevents beforeunload only when dirty', async () => {
  const source = await readFile(new URL('../../src/utils/useUnsavedGuard.js', import.meta.url), 'utf8')
  const vueUrl = import.meta.resolve('vue')
  const hooks = { leave: null, update: null, beforeunload: null, prompts: [] }
  globalThis.__unsavedGuardTest = hooks

  const routerStub = moduleUrl(`
    export const onBeforeRouteLeave = (fn) => { globalThis.__unsavedGuardTest.leave = fn }
    export const onBeforeRouteUpdate = (fn) => { globalThis.__unsavedGuardTest.update = fn }
  `)
  const vueuseStub = moduleUrl(`
    export const useEventListener = (_target, event, fn) => {
      if (event === 'beforeunload') globalThis.__unsavedGuardTest.beforeunload = fn
    }
  `)
  const confirmStub = moduleUrl(`
    export const confirmLeave = async (title, message, label) => {
      globalThis.__unsavedGuardTest.prompts.push({ title, message, label })
      return false
    }
  `)

  const transformed = source
    .replace("'vue'", `'${vueUrl}'`)
    .replace("'vue-router'", `'${routerStub}'`)
    .replace("'@vueuse/core'", `'${vueuseStub}'`)
    .replace("'./confirmLeave'", `'${confirmStub}'`)
  const { useUnsavedGuard } = await import(moduleUrl(transformed))

  const dirty = ref(false)
  useUnsavedGuard({
    dirty,
    title: 'Discard unsaved changes?',
    message: 'Changes have not been saved.',
    confirmLabel: 'Discard',
    skipUpdate: (to) => to.params.id === 'same',
  })

  // Clean state: allows navigation and ignores beforeunload.
  assert.equal(await hooks.leave(), true)
  assert.equal(await hooks.update({ params: { id: 'other' } }), true)
  let prevented = false
  hooks.beforeunload({ preventDefault: () => (prevented = true) })
  assert.equal(prevented, false)
  assert.equal(hooks.prompts.length, 0)

  // Dirty state: prompts on leave and non-skipped update, and prevents beforeunload.
  dirty.value = true
  assert.equal(await hooks.update({ params: { id: 'same' } }), true)
  assert.equal(hooks.prompts.length, 0)

  assert.equal(await hooks.leave(), false)
  assert.equal(await hooks.update({ params: { id: 'other' } }), false)
  assert.equal(hooks.prompts.length, 2)

  hooks.beforeunload({ preventDefault: () => (prevented = true) })
  assert.equal(prevented, true)
})

test('ia/productActions.js contains zero server fetches', async () => {
  const source = await readFile(new URL('../../src/ia/productActions.js', import.meta.url), 'utf8')
  assert.doesNotMatch(
    source,
    /from\s+['"][^'"]*data\/api|useAdminRead|useAdminAction|useMethodRead|useMethodAction|(?<![.\w$])fetch\s*\(/,
  )
})
