import assert from 'node:assert/strict'
import { test } from 'node:test'
import * as Vue from 'vue'
import { findNode, loadComponent, mount, shell } from '../helpers/mountVue.js'
import { hasPrice } from '../../src/data/product.js'

const field = {
  props: ['label', 'error', 'modelValue', 'required'],
  render() { return Vue.h('field', { label: this.label, value: this.modelValue, required: this.required }, [this.$slots.prefix?.(), Vue.h('input'), this.$slots.suffix?.()]) },
}
const PriceFields = loadComponent('components/PriceFields', {
  Button: shell, FormControl: field, hasPrice, symbolFor: () => '₹', __: (text) => text,
})

function render(price, originalPrice) {
  const model = Vue.reactive({ price, originalPrice })
  const { root } = mount({
    render: () => Vue.h(PriceFields, {
      price: model.price,
      originalPrice: model.originalPrice,
      'onUpdate:price': (value) => { model.price = value },
      'onUpdate:originalPrice': (value) => { model.originalPrice = value },
    }),
  })
  const find = (predicate) => findNode(root, predicate)
  return {
    model,
    price: () => find((node) => node.props.label === 'Price'),
    discount: () => find((node) => node.props.label === 'Discounted price'),
    button: (label) => find((node) => node.type === 'button' && (node.props['aria-label'] ?? node.children[0]?.text) === label),
    isTwoColumns: () => find((node) => node.props.class?.includes('grid-cols-1')).props.class.includes('sm:grid-cols-2'),
  }
}

test('Price stands alone at full width with the add link until a discounted price is added', async () => {
  const view = render(100, null)
  assert.equal(view.discount(), undefined)
  assert.equal(view.isTwoColumns(), false)

  await view.button('Add discounted price').props.onClick()
  assert.ok(view.discount())
  assert.equal(view.isTwoColumns(), true)
  assert.equal(view.button('Add discounted price'), undefined)
})

test('adding a discount keeps the typed price as the crossed-out one, and the discount is charged', async () => {
  const view = render(100, null)
  await view.button('Add discounted price').props.onClick()
  assert.deepEqual({ ...view.model }, { price: null, originalPrice: 100 })
  assert.equal(view.price().props.value, 100)

  view.model.price = 80
  await Vue.nextTick()
  assert.equal(view.discount().props.value, 80)
})

test('a stored discount shows Price as the crossed-out rate, and × makes it the price again', async () => {
  const view = render(80, 100)
  assert.equal(view.price().props.value, 100)
  assert.equal(view.discount().props.value, 80)

  view.button('Remove discounted price').props.onClick()
  await Vue.nextTick()
  assert.deepEqual({ ...view.model }, { price: 100, originalPrice: null })
  assert.equal(view.discount(), undefined)
  assert.ok(view.button('Add discounted price'))
})

test('adding a discounted price moves focus into the new field, since the add button unmounts', async () => {
  const view = render(100, null)
  await view.button('Add discounted price').props.onClick()
  assert.equal(view.discount().children.find((node) => node.type === 'input').focused, true)
})

test('only Price is marked required: a discounted price is optional and × takes it away', () => {
  const view = render(80, 100)
  assert.equal(view.price().props.required, true)
  assert.notEqual(view.discount().props.required, true)
})
