import assert from 'node:assert/strict'
import { test } from 'node:test'
import { showToastsAsText } from '../../src/data/plainToasts.js'

const TYPES = ['success', 'error', 'warning', 'info', 'message', 'loading']

function makeToast() {
  const shown = []
  const toast = Object.fromEntries(TYPES.map((type) => [type, (message, options) => shown.push({ type, message, options })]))
  return { toast, shown }
}

test('every toast shows a product name as text, never as markup', () => {
  const { toast, shown } = makeToast()
  showToastsAsText(toast)
  const name = '<a href="https://example.com">Red</a> & <img src=x onerror="alert(1)">'

  for (const type of TYPES) toast[type](name, { description: name, duration: 5 })

  assert.deepEqual(shown.map((each) => each.type), TYPES)
  for (const { message, options } of shown) {
    for (const render of [message, options.description]) {
      const node = render()
      assert.equal(node.children, name)
      assert.equal(node.props, null)
    }
    assert.equal(options.duration, 5)
  }
})

test('a toast with a component, or without a description, is passed on as it is', () => {
  const { toast, shown } = makeToast()
  showToastsAsText(toast)
  const component = () => null
  const options = { id: 'job-1' }

  toast.success(component, options)
  toast.error('Failed')

  assert.equal(shown[0].message, component)
  assert.equal(shown[0].options, options)
  assert.equal(shown[1].options, undefined)
})

test('the app turns toasts into text before it mounts a screen', async () => {
  const { readFile } = await import('node:fs/promises')
  const app = await readFile(new URL('../../src/app.js', import.meta.url), 'utf8')
  assert.ok(app.indexOf('showToastsAsText(toast)') > 0)
  assert.ok(app.indexOf('showToastsAsText(toast)') < app.indexOf('createApp(App)'))
})
