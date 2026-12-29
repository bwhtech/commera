import assert from 'node:assert/strict'
import { test } from 'node:test'
import * as Vue from 'vue'
import { findNode, loadComponent, mount } from '../helpers/mountVue.js'
import { pageChoiceCount, pageChoices, previewPages } from '../../src/data/newProductPages.js'
import { pickedColors } from '../../src/data/optionSizes.js'
import { PLACEHOLDER_ATTRIBUTE, hasPrice, newProductPageOption } from '../../src/data/product.js'
import { productIcon } from '../../src/data/productIcons.js'

const box = (tag) => ({
  props: ['modelValue'],
  render() { return Vue.h(tag, { ...this.$attrs, modelValue: this.modelValue }, this.$slots.default?.()) },
})
const testVue = { ...Vue, TransitionGroup: box('div'), Transition: box('div') }
const row = (attribute, values = ['Black', 'White']) => ({ attribute, values })
const blackAndWhite = [
  { value: 'Black', color: '#000000' },
  { value: 'White', color: '#ffffff' },
]
const settle = async () => { await Promise.resolve(); await Vue.nextTick() }

function renderPreview(optionRows = [row('Color'), row('Size', ['S', 'M'])]) {
  const pending = []
  const request = Vue.reactive({
    data: blackAndWhite,
    error: null,
    reload: () => new Promise((resolve) => pending.push(resolve)),
  })
  const Preview = loadComponent('components/NewProductPreview', {
    Vue: testVue,
    RadioGroupItem: box('radio'), RadioGroupRoot: box('radio-group'),
    TabsContent: box('panel'), TabsList: box('tab-list'),
    TabsRoot: box('tabs'), TabsTrigger: box('tab'),
    ProductPlaceholder: box('placeholder'), SwatchDot: box('swatch'),
    direction: 'rtl', useAdminRead: () => request, storeExamples: { productTitle: 'Shirt' },
    symbolFor: () => '₹', pageChoiceCount, pageChoices, previewPages, pickedColors, PLACEHOLDER_ATTRIBUTE, hasPrice, newProductPageOption,
  })
  const state = Vue.reactive({ optionRows })
  const view = mount({ render: () => Vue.h(Preview, { optionRows: state.optionRows }) })
  const find = (type) => findNode(view.root, (node) => node.type === type)
  const group = (label) => findNode(view.root, (node) => node.type === 'radio-group' && node.props['aria-label'] === label)
  return { ...view, state, request, pending, find, group }
}

test('retained Color data cannot fill Material while loading or after a failed read', async () => {
  const view = renderPreview()
  view.pending.shift()(blackAndWhite)
  await settle()
  assert.equal(view.find('placeholder').props.color, '#000000')

  view.state.optionRows = [row('Material'), row('Size', ['S', 'M'])]
  await settle()
  assert.equal(view.find('placeholder').props.color, undefined)

  view.request.error = new Error('Failed to load')
  view.pending.shift()(view.request.data)
  await settle()
  assert.equal(view.find('placeholder').props.color, undefined)
  view.unmount()
})

test('a late response from a previous attribute cannot replace the current swatches', async () => {
  const view = renderPreview()
  const finishColor = view.pending.shift()
  view.state.optionRows = [row('Material')]
  await settle()
  view.pending.shift()([{ value: 'Black', color: '#123456' }])
  await settle()
  assert.equal(view.find('placeholder').props.color, '#123456')

  finishColor(blackAndWhite)
  await settle()
  assert.equal(view.find('placeholder').props.color, '#123456')
  view.unmount()
})

test('tabs and Group by radios share selection, direction and the active panel', async () => {
  const view = renderPreview()
  assert.equal(view.find('tabs').props.dir, 'rtl')
  assert.equal(view.group('Color').props.dir, 'rtl')
  assert.equal(view.group('Size').props.dir, 'rtl')
  assert.equal(view.find('tab').children.find((node) => node.type === 'button').props['aria-controls'], view.find('panel').props.id)

  view.group('Color').props['onUpdate:modelValue']('Color:White')
  await settle()
  assert.equal(view.find('tabs').props.modelValue, 'Color:White')
  assert.equal(view.find('panel').props.value, 'Color:White')
  assert.equal(view.find('placeholder').props.label, 'White')

  view.find('tabs').props['onUpdate:modelValue']('Color:Black')
  view.group('Size').props['onUpdate:modelValue']('M')
  await settle()
  assert.equal(view.group('Color').props.modelValue, 'Color:Black')
  assert.equal(view.group('Size').props.modelValue, 'M')
  view.unmount()
})

test('radio focus immediately selects its value and reveals its page tab', async () => {
  const view = renderPreview()
  const strip = findNode(view.root, (node) => node.props.class?.includes('preview-tabs'))
  let scrolled = null
  strip.querySelector = (selector) => {
    assert.equal(selector, '[aria-selected="true"]')
    return { scrollIntoView: (options) => { scrolled = options } }
  }
  const radio = findNode(view.group('Color'), (node) => node.type === 'radio' && node.props.value === 'Color:White')
  radio.props.onFocus()
  await settle()
  assert.equal(view.find('tabs').props.modelValue, 'Color:White')
  assert.deepEqual(scrolled, { block: 'nearest', inline: 'nearest' })

  const choice = findNode(view.group('Size'), (node) => node.type === 'radio' && node.props.value === 'M')
  choice.props.onFocus()
  await settle()
  assert.equal(view.group('Size').props.modelValue, 'M')
  view.unmount()
})

test('sizes alone never request Group by swatches', () => {
  const view = renderPreview([row('Size', ['S', 'M'])])
  assert.equal(view.pending.length, 0)
  assert.equal(view.find('placeholder').props.color, undefined)
  view.unmount()
})

test('a large non-Size option caps preview tabs and radio controls instead of mounting every page', () => {
  const values = Array.from({ length: 100 }, (_, i) => `Color ${i + 1}`)
  const view = renderPreview([row('Color', values)])
  const countNodes = (node, predicate) => {
    if (!node || typeof node !== 'object') return 0
    const children = Array.isArray(node.children) ? node.children : []
    return (predicate(node) ? 1 : 0) + children.reduce((sum, child) => sum + countNodes(child, predicate), 0)
  }
  assert.equal(countNodes(view.root, (node) => node.type === 'tab'), 12)
  assert.equal(countNodes(view.group('Color'), (node) => node.type === 'radio'), 12)
  view.unmount()
})

test('the tab strip converts vertical wheel input and leaves horizontal input native', () => {
  const view = renderPreview()
  const strip = findNode(view.root, (node) => node.props.class?.includes('preview-tabs'))
  strip.scrollLeft = 0
  let prevented = false
  strip.props.onWheel({ deltaX: 0, deltaY: 100, deltaMode: 0, preventDefault() { prevented = true } })
  assert.equal(strip.scrollLeft, -100)
  assert.equal(prevented, true)
  strip.props.onWheel({ deltaX: 100, deltaY: 0 })
  assert.equal(strip.scrollLeft, -100)
  view.unmount()
})

const Placeholder = loadComponent('components/ProductPlaceholder', { Vue: testVue, productIcon })

test('placeholder icons use semantic ink for empty, dark and light swatches', () => {
  for (const [color, classes] of [
    ['', 'text-ink-gray-3'],
    ['#000000', 'text-ink-base dark:text-ink-gray-9'],
    ['#001f3f', 'text-ink-base dark:text-ink-gray-9'],
    ['#fff', 'text-ink-gray-9 dark:text-ink-base'],
  ]) {
    const view = mount({ render: () => Vue.h(Placeholder, { color }) })
    const icon = findNode(view.root, (node) => node.type === 'svg')
    assert.ok(icon.props.class.includes(classes), color)
    assert.equal(icon.props.style, undefined)
    view.unmount()
  }
})
