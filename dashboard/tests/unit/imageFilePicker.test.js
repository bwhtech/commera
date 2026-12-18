import assert from 'node:assert/strict'
import { test } from 'node:test'
import * as Vue from 'vue'
import { findNode, loadComponent, mount, shell } from '../helpers/mountVue.js'

const file = (name) => ({ file_url: `/files/${name}.png`, file_name: `${name}.png`, thumbnail: `/files/${name}-320.webp` })
const blank = { render: () => null }

async function renderPicker(props = {}) {
  let params
  const request = Vue.reactive({ data: null, error: null, loading: false, reload() {} })
  const Picker = loadComponent('components/ImageFilePicker', {
    Badge: shell, Button: shell, Skeleton: blank, EmptyState: shell,
    SearchInput: { emits: ['update:modelValue'], render() { return Vue.h('search', { onSearch: (text) => this.$emit('update:modelValue', text) }) } },
    useAdminRead: (path, options) => { params = options.params; return request },
    errorMessage: (error) => error.message,
    __: (text, values = []) => values.reduce((all, value, index) => all.replace(`{${index}}`, value), text),
  })
  const state = Vue.reactive({ picked: [] })
  const view = mount({
    render: () => Vue.h(Picker, { ...props, picked: state.picked, 'onUpdate:picked': (urls) => (state.picked = urls) }),
  })
  const button = (label) => findNode(view.root, (node) => node.type === 'button' && (node.props['aria-label'] === label || findNode(node, (child) => child.text === label)))
  const respond = async (files, hasMore = false) => {
    request.data = { files, has_more: hasMore }
    await Vue.nextTick()
  }
  const search = async (text) => {
    findNode(view.root, (node) => node.type === 'search').props.onSearch(text)
    await Vue.nextTick()
  }
  const click = async (label) => { button(label).props.onClick(); await Vue.nextTick() }
  return { ...view, state, button, respond, search, click, getParams: () => params() }
}

test('images keep the order they were picked in, and a second click drops one', async () => {
  const view = await renderPicker()
  await view.respond([file('shirt'), file('mug'), file('cap')])

  await view.click('cap.png')
  await view.click('shirt.png')
  assert.deepEqual([...view.state.picked], ['/files/cap.png', '/files/shirt.png'])

  await view.click('cap.png')
  assert.deepEqual([...view.state.picked], ['/files/shirt.png'])
  view.unmount()
})

test('an image already on the option cannot be picked again', async () => {
  const view = await renderPicker({ added: ['/files/shirt.png'] })
  await view.respond([file('shirt'), file('mug')])

  assert.equal(view.button('shirt.png, already added').props.disabled, true)
  assert.equal(view.button('mug.png').props.disabled, false)
  view.unmount()
})

test('load more appends the next page, without repeating an image', async () => {
  const view = await renderPicker()
  await view.respond([file('shirt'), file('mug')], true)

  await view.click('Load more')
  assert.equal(view.getParams().start, 2)
  await view.respond([file('mug'), file('cap')])

  for (const name of ['shirt.png', 'mug.png', 'cap.png']) assert.ok(view.button(name))
  assert.equal(view.button('Load more'), undefined)
  view.unmount()
})

test('a search starts from the first page and keeps what was picked', async () => {
  const view = await renderPicker()
  await view.respond([file('shirt'), file('mug')], true)
  await view.click('shirt.png')
  await view.click('Load more')

  await view.search('cap')
  assert.deepEqual({ ...view.getParams() }, { search: 'cap', start: 0, page_length: 24 })
  await view.respond([file('cap')])

  assert.equal(view.button('shirt.png'), undefined)
  assert.deepEqual([...view.state.picked], ['/files/shirt.png'])
  view.unmount()
})
