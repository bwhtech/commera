import assert from 'node:assert/strict'
import { test } from 'node:test'
import * as Vue from 'vue'
import { loadComponent, mount } from '../helpers/mountVue.js'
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
  const CommandPaletteItem = { render() { return Vue.h('item', this.$slots.default?.()) } }
  const SearchPalette = loadComponent('components/SearchPalette', {
    Vue,
    useRouter: () => ({ push() {} }),
    refDebounced: (source) => source,
    Icon: box('icon'), KeyboardShortcut: box('kbd'), useKeyboardShortcut() {},
    CommandPalette, CommandPaletteEmpty: box('empty'), CommandPaletteFooter: box('footer'),
    CommandPaletteGroup: box('group'), CommandPaletteInput: box('input'), CommandPaletteItem, CommandPaletteList: box('list'),
    EmptyState: box('empty-state'),
    useAdminRead: (path, options) => {
      const read = Vue.reactive({ data: null, loading: false, params: options.params })
      reads.push(read)
      return read
    },
    money: String, priceRange: String, openAppearancePicker() {}, SETTINGS_TABS: [], openSettings() {},
    search: Vue.reactive({ open: true }), sections: CORE_SECTIONS,
    CREATE_COMMANDS: [], navigationCommands, pluginCommands: () => [], pluginPageCommands: () => [],
    customerRoute: String, orderRoute: String, productRoute: String, openImport() {},
    b2bEnabled: Vue.ref(b2b), isAdmin: true, usePluginRun: () => () => {}, __: (text) => text,
  })
  const view = mount(SearchPalette)
  const labels = () => {
    const found = []
    const walk = (node) => {
      if (node.type === 'item') found.push(node.children.map((child) => child.text).join('').trim())
      node.children.forEach(walk)
    }
    walk(view.root)
    return found
  }
  return { reads, labels, type: async (text) => { palette.type(text); await settle() } }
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
