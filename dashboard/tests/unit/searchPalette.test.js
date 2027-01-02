import assert from 'node:assert/strict'
import { test } from 'node:test'
import * as Vue from 'vue'
import { loadComponent, mount } from '../helpers/mountVue.js'
import { errorMessage } from '../../src/data/errors.js'
import { navigationCommands } from '../../src/ia/commands.js'
import { CORE_SECTIONS } from '../../src/ia/navItems.js'

const settle = async () => { await Promise.resolve(); await Vue.nextTick() }
const box = (tag) => ({ render() { return Vue.h(tag, this.$attrs, [this.$slots.default?.(), this.$slots.suffix?.()]) } })

// Debounce is replaced by the plain ref, so each query below stands for typing that has paused.
function renderPalette({ b2b = false } = {}) {
  const reads = []
  let palette
  const CommandPalette = {
    props: ['query', 'open'],
    emits: ['update:query'],
    setup(_props, { emit }) { palette = { type: (text) => emit('update:query', text) } },
    render() { return Vue.h('palette', this.$slots.default?.()) },
  }
  const CommandPaletteItem = {
    render() {
      return Vue.h('item', [Vue.h('label', this.$slots.default?.()), Vue.h('suffix', this.$slots.suffix?.())])
    },
  }
  const EmptyState = {
    props: ['title', 'description', 'icon'],
    render() { return Vue.h('empty-state', { title: this.title, description: this.description, icon: this.icon }, this.$slots.default?.()) },
  }
  const SearchPalette = loadComponent('components/SearchPalette', {
    Vue,
    useRouter: () => ({ push() {} }),
    refDebounced: (source) => source,
    Button: box('button'), Icon: box('icon'), KeyboardShortcut: box('kbd'), useKeyboardShortcut() {},
    CommandPalette, CommandPaletteEmpty: box('empty'), CommandPaletteFooter: box('footer'),
    CommandPaletteGroup: box('group'), CommandPaletteInput: box('input'), CommandPaletteItem, CommandPaletteList: box('list'),
    EmptyState,
    useAdminRead: (path, options) => {
      const read = Vue.reactive({ data: null, loading: false, error: null, params: options.params, reload() {} })
      reads.push(read)
      return read
    },
    errorMessage,
    money: String, priceRange: String, openAppearancePicker() {}, SETTINGS_TABS: [], openSettings() {},
    search: Vue.reactive({ open: true }), sections: CORE_SECTIONS,
    CREATE_COMMANDS: [], navigationCommands, pluginCommands: () => [], pluginPageCommands: () => [],
    customerRoute: String, orderRoute: String, productRoute: String, openImport() {},
    b2bEnabled: Vue.ref(b2b), isAdmin: true, usePluginRun: () => () => {},
    __: (text, values = []) => text.replace(/\{(\d+)\}/g, (_match, index) => values[index]),
  })
  const view = mount(SearchPalette)
  const textOf = (node) => (node.text || '') + node.children.map(textOf).join('')
  const collect = (tag, root = view.root) => {
    const found = []
    const walk = (node) => {
      if (node.type === tag) found.push(node)
      node.children.forEach(walk)
    }
    walk(root)
    return found
  }
  const labels = () => collect('label').map((node) => textOf(node).trim())
  const rows = () =>
    collect('item').map((node) => ({
      label: textOf(node.children[0]).trim(),
      suffix: textOf(node.children[1]).trim(),
    }))
  return { root: view.root, reads, collect, labels, rows, type: async (text) => { palette.type(text); await settle() } }
}

test('Quotes is not a palette destination while B2B is off', async () => {
  const { labels, type } = renderPalette({ b2b: false })
  await type('quo')
  assert.ok(!labels().includes('Quotes'))
})

test('Quotes is a palette destination once B2B is on', async () => {
  const { labels, type } = renderPalette({ b2b: true })
  await type('quo')
  assert.ok(labels().includes('Quotes'))
})

test('an empty query sends no search: clearing the box keeps the last term in the params', async () => {
  const { reads, type } = renderPalette()
  assert.equal(reads.length, 4)
  await type('shoe')
  assert.ok(reads.every((read) => read.params().search === 'shoe'))
  await type('')
  assert.ok(reads.every((read) => read.params().search === 'shoe'))
})

test('matching commands do not show a Nothing matches empty state inside the list', async () => {
  const { collect, labels, type } = renderPalette()
  await type('orders')
  assert.ok(labels().some((label) => label.includes('Orders')))
  const [list] = collect('list')
  assert.equal(collect('empty-state', list).length, 0)
})

test('Add stock is found via Stock keywords instead of a duplicate Create command', async () => {
  const { labels, type } = renderPalette()
  await type('add stock')
  assert.ok(!labels().some((label) => label.includes('Add stock')))
  assert.ok(labels().some((label) => label.includes('Stock')))
  await type('receive')
  assert.ok(labels().some((label) => label.includes('Stock')))
})

test('collection search results pluralize product counts properly', async () => {
  const { reads, rows, type } = renderPalette()
  reads[3].data = {
    collections: [
      { name: 'one', title: 'Solo', count: 1 },
      { name: 'many', title: 'Summer', count: 3 },
    ],
  }
  await type('s')
  assert.ok(rows().some((row) => row.label === 'Solo' && row.suffix === '1 product'))
  assert.ok(rows().some((row) => row.label === 'Summer' && row.suffix === '3 products'))
})

test('when all record searches fail, the empty slot shows an error instead of Nothing matches', async () => {
  const { reads, collect, type } = renderPalette()
  await type('zzzzzz')
  for (const read of reads) read.error = new Error('TypeError: Failed to fetch')
  await settle()
  const [empty] = collect('empty')
  const [state] = collect('empty-state', empty)
  assert.equal(state.props.title, 'Could not search your store')
  assert.match(state.props.description, /Check your connection/)
})
