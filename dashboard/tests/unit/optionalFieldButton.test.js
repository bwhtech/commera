import assert from 'node:assert/strict'
import { test } from 'node:test'
import { h, nextTick, ref } from 'vue'
import { findNode, loadComponent, mount, shell } from '../helpers/mountVue.js'

const OptionalFieldButton = loadComponent('components/discounts/OptionalFieldButton', { Button: shell })

test('the button that shows Remove clears the value, and the one that shows Add does not', async () => {
  const open = ref(true)
  const events = []
  const { root, unmount } = mount({
    render: () =>
      h(OptionalFieldButton, {
        open: open.value,
        'onUpdate:open': (value) => (open.value = value),
        addLabel: 'Add limit',
        removeLabel: 'Remove limit',
        onAdd: () => events.push('add'),
        onRemove: () => events.push('remove'),
      }),
  })
  const click = async () => {
    findNode(root, (node) => node.type === 'button').props.onClick()
    await nextTick()
  }

  await click()
  assert.deepEqual([open.value, events], [false, ['remove']])
  await click()
  assert.deepEqual([open.value, events], [true, ['remove', 'add']])
  unmount()
})
