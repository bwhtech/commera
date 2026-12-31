import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import * as Vue from 'vue'
import { compile } from '@vue/compiler-dom'
import { parse } from '@vue/compiler-sfc'
import { renderToString } from '@vue/server-renderer'
import { loadComponent, mount, findNode, shell } from '../helpers/mountVue.js'
import { createSequence } from '../../src/utils/sequence.js'

const source = readFileSync(new URL('../../src/components/translations/TranslationItemPicker.vue', import.meta.url), 'utf8')
const { descriptor } = parse(source)
const { code } = compile(descriptor.template.content, { mode: 'function', prefixIdentifiers: true })
const render = new Function('Vue', code)(Vue)

async function renderPicker(state) {
  const component = Vue.defineComponent({
    render,
    setup: () => ({
      language: { name: 'French' },
      resource: { label: 'Products', icon: 'lucide-box' },
      resourceMenu: [], searchText: '', results: [], searching: false, searchError: false,
      retrySearch: () => {}, filter: 'todo',
      matchingCount: 0, total: 0, items: [], rows: [], hasMore: false, loading: false,
      loaded: false, loadError: null,
      errorMessage: (error) => error.message,
      ...state,
    }),
  })
  const app = Vue.createSSRApp(component)
  app.config.globalProperties.__ = (text, args = []) => text.replace(/\{(\d+)\}/g, (_, index) => args[index])
  app.component('Button', { props: ['label'], render() { return Vue.h('button', this.label) } })
  app.component('Dropdown', { render() { return Vue.h('div', this.$slots.default?.()) } })
  for (const name of ['TextInput', 'TabButtons', 'TranslationStatusDot']) app.component(name, { render: () => null })
  return renderToString(app)
}

test('a failed load renders an error and Retry instead of completion', async () => {
  const html = await renderPicker({ loadError: new Error('offline') })
  assert.match(html, /role="alert"/)
  assert.match(html, /offline/)
  assert.match(html, />Retry<\/button>/)
  assert.doesNotMatch(html, /is up to date/)
})

test('completion appears only after a successful load', async () => {
  assert.doesNotMatch(await renderPicker({}), /is up to date/)
  assert.match(await renderPicker({ loaded: true, total: 1 }), /Everything in Products is up to date in French\./)
})

test('search shows Searching while debouncing or loading, and Try again on failure', async () => {
  const pending = await renderPicker({ searchText: 'shirt', searching: true })
  assert.match(pending, /Searching…/)
  assert.doesNotMatch(pending, /Nothing matches/)

  const failed = await renderPicker({ searchText: 'shirt', searchError: true })
  assert.match(failed, /role="alert"/)
  assert.match(failed, /Could not search translations\./)
  assert.match(failed, />Try again<\/button>/)
  assert.doesNotMatch(failed, /Nothing matches/)
})

test('mounted picker shows Searching during debounce and recovers on Try again after search failure', async () => {
  let runDebounced = null
  let searchResult = null
  const component = loadComponent('components/translations/TranslationItemPicker', {
    useDebounceFn: (fn) => (...args) => { runDebounced = () => fn(...args) },
    Button: { props: ['label'], emits: ['click'], render() { return Vue.h('button', { onClick: () => this.$emit('click') }, this.label) } },
    Dropdown: shell,
    TabButtons: shell,
    TranslationStatusDot: shell,
    TextInput: {
      props: ['modelValue'],
      emits: ['update:modelValue'],
      render() {
        return Vue.h('input', {
          value: this.modelValue,
          onInput: (value) => this.$emit('update:modelValue', value),
        })
      },
    },
    searchTranslations: async () => searchResult,
    describeResource: (resource) => ({ ...resource, icon: 'lucide-box' }),
    itemProgress: () => ({ toDo: 0 }),
    progressStatus: () => 'current',
    createSequence,
    errorMessage: (error) => error.message,
    __: (text, args = []) => text.replace(/\{(\d+)\}/g, (_, index) => args[index]),
  })
  const fixture = mount({
    render: () => Vue.h(component, {
      language: { code: 'fr', name: 'French' },
      resource: { type: 'product', label: 'Products', icon: 'lucide-box' },
      resourceGroups: [],
      items: [],
    }),
  })
  try {
    const input = findNode(fixture.root, (node) => node.type === 'input')
    input.props.onInput('shirt')
    await Vue.nextTick()
    assert.ok(findNode(fixture.root, (node) => node.text === 'Searching…'))

    await runDebounced()
    await Vue.nextTick()
    assert.ok(findNode(fixture.root, (node) => node.text === 'Could not search translations.'))

    searchResult = [{ resource: 'product', label: 'Products', records: [{ name: 'p1', title: 'Blue shirt' }] }]
    const retry = findNode(fixture.root, (node) => node.type === 'button' && node.text === 'Try again')
    retry.props.onClick()
    await Vue.nextTick()
    await Vue.nextTick()
    assert.ok(findNode(fixture.root, (node) => node.text === 'Blue shirt'))
  } finally {
    fixture.unmount()
  }
})
