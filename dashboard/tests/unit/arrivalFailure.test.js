import assert from 'node:assert/strict'
import { test } from 'node:test'
import { createMemoryHistory, createRouter } from 'vue-router'
import { arrivalFailed, attachSettingsRouter, failArrival, isArriving } from '../../src/ia/settingsRoute.js'

// A file of its own: settingsRoute holds one router per module, as the app does.
test('a failed first navigation shows until a navigation lands; a later failure does not', async () => {
  const history = createMemoryHistory()
  history.replace('/editor')
  const router = createRouter({
    history,
    routes: [
      { path: '/', component: { render: () => null } },
      { path: '/editor', component: () => Promise.reject(new Error('chunk gone')) },
    ],
  })
  attachSettingsRouter(router)
  router.onError(() => failArrival())

  await router.push(history.location).catch(() => {})
  assert.equal(isArriving.value, true)
  assert.equal(arrivalFailed.value, true)

  // A working page clicked past the error clears it; a later failure keeps that page and no error.
  await router.push('/')
  assert.equal(arrivalFailed.value, false)
  await router.push('/editor').catch(() => {})
  assert.equal(arrivalFailed.value, false)
})
