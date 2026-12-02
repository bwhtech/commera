import assert from 'node:assert/strict'
import { test } from 'node:test'
import { createMemoryHistory, createRouter } from 'vue-router'
import { attachSettingsRouter, shellRoute } from '../../src/ia/settingsRoute.js'

// The app mounts before the first navigation lands, which waits for the page's chunk. Until then
// the shell must draw for the page being opened, not for vue-router's START_LOCATION (`/`).
test('the shell draws for the page being opened while its chunk loads, then for the page', async () => {
  let loadPage
  const pageChunk = new Promise((resolve) => { loadPage = resolve })
  const history = createMemoryHistory()
  history.replace('/orders')
  const router = createRouter({
    history,
    routes: [
      { path: '/', component: { render: () => null } },
      { path: '/orders', component: () => pageChunk },
    ],
  })
  attachSettingsRouter(router)

  const arrived = router.push(history.location)
  assert.equal(shellRoute.value.path, '/orders')

  loadPage({ render: () => null })
  await arrived
  assert.equal(shellRoute.value, router.currentRoute.value)
})
