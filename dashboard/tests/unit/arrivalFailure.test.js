import assert from 'node:assert/strict'
import { test } from 'node:test'
import { createMemoryHistory, createRouter } from 'vue-router'
import { arrivalFailed, attachSettingsRouter, failArrival, isArriving } from '../../src/ia/settingsRoute.js'

// A file of its own: settingsRoute holds one router per module, as the app does.
test('a first navigation that fails marks the arrival failed; a later one does not', async () => {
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

  arrivalFailed.value = false
  await router.push('/')
  await router.push('/editor').catch(() => {})
  assert.equal(arrivalFailed.value, false)
})
