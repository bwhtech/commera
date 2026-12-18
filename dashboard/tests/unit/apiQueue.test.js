import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import { test } from 'node:test'
import { parse } from '@vue/compiler-sfc'
import { effectScope, nextTick, reactive } from 'vue'

const moduleUrl = (source) => `data:text/javascript;base64,${Buffer.from(source).toString('base64')}`

async function loadApiModule() {
  const source = await readFile(new URL('../../src/data/api.js', import.meta.url), 'utf8')
  const vueUrl = import.meta.resolve('vue')
  const errorsUrl = import.meta.resolve('../../src/data/errors.js')
  const frappeUiStub = moduleUrl('export const toast = { error() {} }; export const useCall = () => ({})')
  const transformed = source
    .replace("'vue'", `'${vueUrl}'`)
    .replace("'frappe-ui'", `'${frappeUiStub}'`)
    .replace("'./errors'", `'${errorsUrl}'`)
  return import(moduleUrl(transformed))
}

test('createQueuedReload runs immediately when idle and coalesces reloads while loading into one', async () => {
  const { createQueuedReload } = await loadApiModule()
  let calls = 0
  const request = reactive({
    loading: false,
    reload() {
      calls += 1
    },
  })

  const scope = effectScope()
  const reload = scope.run(() => createQueuedReload(request))

  // Idle reload runs right away.
  reload()
  assert.equal(calls, 1)

  // Multiple reloads while loading do not abort the in-flight fetch.
  request.loading = true
  await nextTick()
  reload()
  reload()
  reload()
  assert.equal(calls, 1)

  // Settling loading fires exactly one follow-up reload.
  request.loading = false
  await nextTick()
  assert.equal(calls, 2)

  // Subsequent loading cycles without a queued call do not re-fire.
  request.loading = true
  await nextTick()
  request.loading = false
  await nextTick()
  assert.equal(calls, 2)

  scope.stop()
})

function extractWatchCalls(script) {
  const calls = []
  for (const match of script.matchAll(/\bwatch\s*\(/g)) {
    let depth = 1
    let index = match.index + match[0].length
    while (index < script.length && depth > 0) {
      if (script[index] === '(') depth += 1
      else if (script[index] === ')') depth -= 1
      index += 1
    }
    calls.push(script.slice(match.index, index))
  }
  return calls
}

test('OrderDetail does not manually reload refetch:true requests on route.params.id change', async () => {
  const source = await readFile(new URL('../../src/pages/OrderDetail.vue', import.meta.url), 'utf8')
  const { descriptor } = parse(source)
  const script = descriptor.scriptSetup?.content ?? ''

  assert.match(script, /orderRequest\s*=\s*useAdminRead\([\s\S]*?refetch:\s*true/)
  assert.match(script, /refundStatusRequest\s*=\s*useMethodRead\([\s\S]*?refetch:\s*true/)
  for (const call of extractWatchCalls(script)) {
    if (!call.includes('route.params.id')) continue
    assert.doesNotMatch(call, /orderRequest\.reload\(\)/)
    assert.doesNotMatch(call, /refundStatusRequest\.reload\(\)/)
  }
})

test('RecordActivity and OrderActivityFeed use data/api instead of raw frappe-ui call or getCachedResource', async () => {
  for (const relative of ['../../src/components/RecordActivity.vue', '../../src/components/order/OrderActivityFeed.vue']) {
    const source = await readFile(new URL(relative, import.meta.url), 'utf8')
    const { descriptor } = parse(source)
    const script = descriptor.scriptSetup?.content ?? ''

    assert.doesNotMatch(script, /import\s*\{[^}]*\b(call|getCachedResource)\b[^}]*\}\s*from\s*['"]frappe-ui['"]/)
    assert.match(script, /useMethodAction/)
    assert.match(script, /useMethodRead/)
  }

  const feedSource = await readFile(new URL('../../src/components/order/OrderActivityFeed.vue', import.meta.url), 'utf8')
  assert.match(feedSource, /moneyIn\(refund\.amount,\s*props\.order\.currency\)/)
})
