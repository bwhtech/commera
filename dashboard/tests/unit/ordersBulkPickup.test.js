import assert from 'node:assert/strict'
import { test } from 'node:test'
import * as Vue from 'vue'
import { findNode, loadComponent, mount } from '../helpers/mountVue.js'

const __ = (text, args = []) => text.replace(/\{(\d+)\}/g, (_, index) => args[index])
const slots = { render() { return Vue.h('div', [this.$slots['bulk-actions']?.(), this.$slots.default?.()]) } }
const empty = { render: () => null }

function mountOrders(selected) {
  const list = {
    request: { reload: () => {} },
    rows: Vue.ref([{ name: 'PICKUP', is_store_pickup: true }, { name: 'DELIVERY', is_store_pickup: false }]),
    selection: Vue.ref(selected),
    tab: Vue.ref('to_ship'),
    stage: Vue.ref(null),
    listView: Vue.ref(0),
    endSelecting: () => {},
    empty: Vue.ref({}),
  }
  const Orders = loadComponent('pages/Orders', {
    usePageQuery: () => Vue.ref(false),
    Button: { props: ['label'], render() { return Vue.h('button', { label: this.label }) } },
    toast: {},
    AppPageHeader: empty,
    PageBody: slots,
    ResourceList: slots,
    StatusBadge: empty,
    OrderPaymentStatus: empty,
    SORT_CHOICES: [],
    useAdminAction: () => ({ submit: () => {} }),
    useResourceList: () => list,
    printUrl: () => '',
    moneyIn: String,
    shortDate: String,
    __,
    askConfirm: async () => true,
    useBulkAction: () => ({ running: Vue.ref(null), run: () => {} }),
    ia: {},
    orderRoute: () => '',
  })
  return mount(Orders)
}

for (const [selected, label] of [
  [['DELIVERY'], 'Mark as shipped'],
  [['PICKUP'], 'Mark as ready for pickup'],
  [['PICKUP', 'DELIVERY'], 'Mark as shipped or ready'],
]) {
  test(`the bulk action for ${selected.join(' and ')} says "${label}"`, () => {
    const view = mountOrders(selected)
    assert.ok(findNode(view.root, (node) => node.type === 'button' && node.props.label === label))
    view.unmount()
  })
}
