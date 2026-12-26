import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import * as Vue from 'vue'
import { compile } from '@vue/compiler-dom'
import { parse } from '@vue/compiler-sfc'
import { renderToString } from '@vue/server-renderer'

async function renderOrderDetail(state) {
  const source = readFileSync(new URL('../../src/pages/OrderDetail.vue', import.meta.url), 'utf8')
  const { descriptor } = parse(source)
  const { code } = compile(descriptor.template.content, { mode: 'function', prefixIdentifiers: true })
  const render = new Function('Vue', code)(Vue)
  const app = Vue.createSSRApp({ render, setup: () => state })
  app.config.globalProperties.__ = (text, args) =>
    Array.isArray(args) ? text.replace(/\{(\d+)\}/g, (_, i) => String(args[i] ?? '')) : text

  app.component('AppPageHeader', {
    render() {
      return Vue.h('header', [
        Vue.h('div', { 'data-slot': 'title' }, this.$slots.title?.()),
        Vue.h('div', { 'data-slot': 'actions' }, this.$slots.actions?.()),
      ])
    },
  })
  app.component('Breadcrumbs', {
    props: ['items'],
    render() {
      return Vue.h('nav', { 'data-breadcrumbs': '' }, this.items?.map((i) => i.label).join(' / '))
    },
  })
  app.component('Badge', {
    props: ['label', 'theme', 'variant'],
    render() {
      return Vue.h('span', { 'data-badge': this.label }, this.label)
    },
  })
  app.component('Button', {
    props: ['label'],
    render() {
      return Vue.h('button', this.label ?? '')
    },
  })
  for (const name of ['Dropdown', 'PageBody', 'ScrollArea', 'RouterLink', 'TransitionGroup']) {
    app.component(name, {
      render() {
        return Vue.h('div', this.$slots.default?.())
      },
    })
  }
  for (const name of [
    'EmptyState',
    'Skeleton',
    'StatusBadge',
    'OrderPluginFailures',
    'PluginActionDialog',
    'PluginSlot',
    'RefundDialog',
    'UnfulfilledCard',
    'PackageCard',
    'FulfilmentItemRow',
    'OrderRail',
    'OrderActivityFeed',
    'TrackingDialog',
    'HoldDialog',
    'DeliverDialog',
    'LabelDialog',
    'PaymentDialog',
    'ReturnDialog',
  ]) {
    app.component(name, { render: () => null })
  }
  app.directive('scroll-fade', {})
  return renderToString(app)
}

function baseState() {
  return {
    order: { name: 'ORD-01354', plugin_failures: [] },
    orderRequest: { loading: false, error: null, reload: () => {} },
    refundStatus: {},
    refundStatusRequest: { reload: () => {} },
    refundOpen: false,
    route: { params: { id: 'ORD-01354' } },
    listRoute: (path) => path,
    orderRoute: (id) => `/orders/${id}`,
    isMobile: true,
    hasRail: false,
    breadcrumbs: [{ label: '#01354' }],
    statusMeta: { label: () => 'Confirmation pending', theme: 'amber' },
    paymentBadge: { label: 'Cash on delivery', theme: 'amber' },
    heldCount: 1,
    neighbours: { previous: null, next: null },
    isConfirmationPending: true,
    isCancelledOrReturned: false,
    confirming: false,
    confirmOrder: () => {},
    moreActions: [],
    metaLine: 'Placed Dec 18 · Cash on delivery',
    partlyFulfilled: false,
    shippedUnits: 0,
    totalStoreUnits: 1,
    unitsLabel: (n) => `${n} unit`,
    unfulfilledLines: [],
    packages: [],
    supplierItems: [],
    giftCardItems: [],
    issuedGiftCardsByLine: {},
    refundIssuedGiftCards: [],
    giftCardRoute: (id) => `/gift-cards/${id}`,
    giftCardStatusKey: (status) => String(status || '').toLowerCase(),
    moneyIn: (amount) => String(amount),
    itemsByDetail: {},
    canActOnPool: false,
    indentPackageRows: false,
    busyAction: null,
    dialogBusy: false,
    due: 0,
    cards: [],
    record: null,
    openAction: null,
    reloadPlugins: () => {},
    activePackage: null,
    trackingOpen: false,
    holdOpen: false,
    deliverOpen: false,
    labelOpen: false,
    paymentOpen: false,
    returnOpen: false,
    openDialog: () => {},
    handleConfirmDeliver: () => {},
    handleLabelPrinted: () => {},
    handleRecordPayment: () => {},
    handleHoldPackage: () => {},
    handleSaveHold: () => {},
    handleSaveTracking: () => {},
    handleMarkProcessing: () => {},
    handleFulfilItems: () => {},
    handleAddToPackage: () => {},
    handleMarkPackageFulfilled: () => {},
    handleUnpackPackage: () => {},
    handleCancelFulfilment: () => {},
    handleReleaseHold: () => {},
    handleMarkNotDelivered: () => {},
    reloadAfterRefund: () => {},
    printInvoice: () => {},
    printPackingSlip: () => {},
    loadFailure: { icon: '', title: '', description: '' },
  }
}

test('order detail moves status badges out of narrow headers into a wrapping body row', async () => {
  const html = await renderOrderDetail(baseState())

  const headerTitle = html.match(/<div data-slot="title">([\s\S]*?)<\/div><div data-slot="actions">/)?.[1] ?? ''
  assert.match(headerTitle, /overflow-hidden/)
  assert.match(headerTitle, /data-breadcrumbs[^>]*>#01354/)
  // Every badge in the header stays hidden below lg so order number and Confirm never collide.
  const headerBadges = [...headerTitle.matchAll(/<span[^>]*data-badge="([^"]+)"[^>]*>/g)]
  assert.equal(headerBadges.length, 3)
  for (const [tag] of headerBadges) {
    assert.match(tag, /\bhidden\b/)
    assert.match(tag, /\blg:inline-flex\b/)
  }

  // Below lg, all three badges render in a wrapping strip above the order metadata line.
  const inlineBlock = html.match(/<div class="[^"]*flex-wrap[^"]*lg:hidden" data-order-badges-inline>([\s\S]*?)<\/div>/)?.[1] ?? ''
  assert.match(inlineBlock, /data-badge="Confirmation pending"/)
  assert.match(inlineBlock, /data-badge="Cash on delivery"/)
  assert.match(inlineBlock, /data-badge="1 on hold"/)
})
