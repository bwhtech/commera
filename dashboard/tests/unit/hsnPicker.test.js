import assert from 'node:assert/strict'
import { test } from 'node:test'
import * as Vue from 'vue'
import { findNode, loadComponent, mount } from '../helpers/mountVue.js'

const SHIRT = { code: '62052000', label: 'Shirts (cotton)' }
const PHONE = { code: '85171300', label: 'Smartphones & mobile devices' }

function mountPicker(t) {
  t.mock.timers.enable({ apis: ['setTimeout'] })
  const sent = []
  const request = Vue.reactive({ data: null, error: null, loading: false })
  const Combobox = {
    props: ['open', 'query', 'options', 'loading', 'emptyText'],
    emits: ['update:open', 'update:query', 'update:modelValue'],
    render() { return Vue.h('combobox', { ...this.$props, emit: this.$emit }) },
  }
  const component = loadComponent('components/product/HsnPicker', {
    Combobox,
    useAdminRead: (path, { params }) => Object.assign(request, {
      reload() { sent.push(params()); request.loading = true },
    }),
    __: (text) => text,
  })
  const code = Vue.ref('')
  const fixture = mount({
    render: () => Vue.h(component, {
      modelValue: code.value, labelText: 'Saved label', hint: 'Kite Tee', suggestions: [SHIRT],
      'onUpdate:modelValue': (value) => (code.value = value),
    }),
  })
  t.after(() => fixture.unmount())
  const combobox = () => findNode(fixture.root, (node) => node.type === 'combobox').props
  return {
    sent, code, combobox,
    text: (value) => findNode(fixture.root, (node) => node.type === 'p' && node.text === value),
    async send(event, value) { combobox().emit(`update:${event}`, value); await Vue.nextTick() },
    async settle() { t.mock.timers.tick(180); await Vue.nextTick() },
    async answer(results) { Object.assign(request, { data: { results }, loading: false }); await Vue.nextTick() },
  }
}

test('typing in the HSN picker sends the typed text to the server', async (t) => {
  const picker = mountPicker(t)
  await picker.send('open', true)
  await picker.answer([SHIRT])
  for (const typed of ['smart', 'smartphone ']) await picker.send('query', typed)
  await picker.settle()
  assert.deepEqual(picker.sent, [
    { query: '', hint: 'Kite Tee' },
    { query: 'smartphone', hint: 'Kite Tee' },
  ])
  await picker.answer([PHONE])
  assert.deepEqual(picker.combobox().options.map((row) => row.code), [PHONE.code])
})

test('the HSN picker shows loading, not the previous rows, until the typed text is answered', async (t) => {
  const picker = mountPicker(t)
  await picker.send('open', true)
  await picker.answer([SHIRT])
  assert.equal(picker.combobox().loading, false)
  await picker.send('query', 'smartphone')
  assert.equal(picker.combobox().loading, true)
  await picker.settle()
  assert.equal(picker.combobox().loading, true)
  await picker.answer([PHONE])
  assert.equal(picker.combobox().loading, false)
})

test('a searched HSN code keeps its own label when the picker opens again', async (t) => {
  const picker = mountPicker(t)
  await picker.send('open', true)
  await picker.send('query', 'smartphone')
  await picker.settle()
  await picker.answer([PHONE])
  await picker.send('modelValue', PHONE.code)
  assert.equal(picker.code.value, PHONE.code)
  await picker.send('open', true)
  await picker.answer([SHIRT])
  assert.ok(picker.text(PHONE.label))
})
