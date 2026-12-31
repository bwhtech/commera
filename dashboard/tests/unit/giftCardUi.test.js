import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import * as Vue from 'vue'
import { compile } from '@vue/compiler-dom'
import { parse } from '@vue/compiler-sfc'
import { renderToString } from '@vue/server-renderer'
import { cardCapabilities, compactMaskedCode, describeCardDelivery, giftCardStatusKey } from '../../src/data/giftCards.js'
import * as refundAllocation from '../../src/data/refundAllocation.js'
import { findNode, loadComponent, mount } from '../helpers/mountVue.js'

const translate = (text, args = []) => text.replace(/\{(\d+)\}/g, (_, index) => String(args[index] ?? ''))
const stub = (type) => ({
  render() {
    return Vue.h(type, this.$attrs, Object.values(this.$slots).map((slot) => slot()))
  },
})
const stubs = (...names) => Object.fromEntries(names.map((name) => [name, stub(name)]))
const textOf = (node) =>
  [node.text, node.props.title, node.props.label, ...node.children.map(textOf)].filter(Boolean).join(' ')

function compileTemplate(relativePath) {
  const source = readFileSync(new URL(relativePath, import.meta.url), 'utf8')
  const { descriptor } = parse(source)
  const { code } = compile(descriptor.template.content, { mode: 'function', prefixIdentifiers: true })
  return { render: new Function('Vue', code)(Vue) }
}

function createBaseApp(render, state) {
  const app = Vue.createSSRApp({ render, setup: () => state })
  app.config.globalProperties.__ = (text, args) =>
    Array.isArray(args) ? text.replace(/\{(\d+)\}/g, (_, i) => String(args[i] ?? '')) : text
  app.directive('scroll-fade', {})
  return app
}

test('OrderDetail renders digital gift card section with compact masked codes outside UnfulfilledCard', async () => {
  const { render } = compileTemplate('../../src/pages/OrderDetail.vue')
  const app = createBaseApp(render, {
    order: {
      name: 'ORD-02001',
      currency: 'INR',
      plugin_failures: [],
      items: [
        { so_detail: 'SOI-GC-1', item_code: 'GC-500', title: 'Store Gift Card', qty: 1, is_gift_card: 1 },
      ],
    },
    orderRequest: { loading: false, error: null, reload: () => {} },
    refundStatus: {},
    refundStatusRequest: { reload: () => {} },
    refundOpen: false,
    route: { params: { id: 'ORD-02001' } },
    listRoute: (path) => path,
    orderRoute: (id) => `/orders/${id}`,
    giftCardRoute: (id) => `/gift-cards/${id}`,
    giftCardStatusKey: (status) => String(status || '').toLowerCase(),
    compactMaskedCode,
    moneyIn: (amount, currency) => `${currency} ${amount}`,
    isMobile: false,
    hasRail: false,
    breadcrumbs: [{ label: 'ORD-02001' }],
    statusMeta: { label: () => 'Shipped', theme: 'gray' },
    paymentBadge: { label: 'Paid', theme: 'green' },
    heldCount: 0,
    neighbours: { previous: null, next: null },
    isConfirmationPending: false,
    isCancelledOrReturned: false,
    confirming: false,
    confirmOrder: () => {},
    moreActions: [],
    metaLine: 'Placed Dec 24',
    partlyFulfilled: false,
    shippedUnits: 0,
    totalStoreUnits: 0,
    unitsLabel: (n) => `${n} unit`,
    sumLinesUnits: (lines) => (lines ?? []).reduce((s, row) => s + Number(row.qty || 0), 0),
    unfulfilledLines: [],
    packages: [],
    supplierItems: [],
    giftCardItems: [
      { so_detail: 'SOI-GC-1', item_code: 'GC-500', title: 'Store Gift Card', qty: 1, is_gift_card: 1 },
    ],
    issuedGiftCardsByLine: {
      'SOI-GC-1': [
        {
          name: 'GC-2026-00010',
          last_characters: '7K9P',
          masked_code: '•••• •••• •••• 7K9P',
          status: 'Active',
          initial_value: 500,
          currency: 'INR',
          recipient_email: 'sam@example.com',
        },
      ],
    },
    refundIssuedGiftCards: [],
    itemsByDetail: {},
    canActOnPool: false,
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
    handleSaveHold: () => {},
    handleSaveTracking: () => {},
    handleMarkProcessing: () => {},
    handleFulfilNow: () => {},
    handleAddToPackage: () => {},
    handleSplitPackage: () => {},
    handleRemoveFromPackage: () => {},
    handleMarkPackageFulfilled: () => {},
    handleUnpack: () => {},
    handleCancelFulfilment: () => {},
    handleReleaseHold: () => {},
    handleDeliverClick: () => {},
    handleNotDelivered: () => {},
    reloadAfterRefund: () => {},
    printInvoice: () => {},
    printPackingSlip: () => {},
    loadFailure: { icon: '', title: '', description: '' },
  })

  app.component('AppPageHeader', { render() { return Vue.h('header') } })
  app.component('UnfulfilledCard', { render() { return Vue.h('div', { 'data-unfulfilled': 'true' }) } })
  app.component('FulfilmentItemRow', {
    props: ['item'],
    render() { return Vue.h('div', { 'data-item': this.item?.title }, this.item?.title) },
  })
  app.component('StatusBadge', {
    props: ['status'],
    render() { return Vue.h('span', { 'data-status': this.status }, this.status) },
  })
  app.component('RouterLink', {
    props: ['to'],
    render() { return Vue.h('a', { href: this.to }, this.$slots.default?.()) },
  })
  for (const name of ['ScrollArea', 'TransitionGroup', 'Dropdown', 'PageBody']) {
    app.component(name, { render() { return Vue.h('div', this.$slots.default?.()) } })
  }
  for (const name of [
    'Breadcrumbs', 'Badge', 'Button', 'EmptyState', 'Skeleton', 'OrderPluginFailures',
    'PluginActionDialog', 'PluginSlot', 'RefundDialog', 'PackageCard', 'OrderRail',
    'OrderActivityFeed', 'TrackingDialog', 'HoldDialog', 'DeliverDialog', 'LabelDialog',
    'PaymentDialog', 'ReturnDialog',
  ]) {
    app.component(name, { render: () => null })
  }

  const html = await renderToString(app)
  assert.doesNotMatch(html, /data-unfulfilled/)
  assert.match(html, /Digital gift cards/)
  assert.match(html, /href="\/gift-cards\/GC-2026-00010"/)
  assert.match(html, /•••• 7K9P/)
  assert.match(html, /sam@example\.com/)
})

test('OrderRail renders split-tender Gift Card payment link alongside gateway payment', async () => {
  const { render } = compileTemplate('../../src/components/order/OrderRail.vue')
  const payments = [
    { id: 'PE-1', method: 'Stripe', amount: 1000, at: '2026-12-24 10:00:00', reference: 'pi_123' },
    {
      id: 'PE-2',
      method: 'Gift Card',
      amount: 500,
      at: '2026-12-24 10:00:01',
      reference: 'GCT-001',
      gift_card: 'GC-2026-00042',
      masked_code: '•••• •••• •••• 7K9P',
    },
  ]
  const app = createBaseApp(render, {
    order: {
      name: 'ORD-02002',
      currency: 'INR',
      payable_total: 1500,
      paid_amount: 1500,
      customer: 'Alex',
      customer_id: 'CUST-1',
      payments,
      refunds: [],
    },
    stacked: false,
    showBreakdown: false,
    isCancelled: false,
    payments,
    refunds: [],
    due: 0,
    paid: 1500,
    paidInOne: false,
    shippingBeforeDiscount: 0,
    addressLines: [],
    emailParts: [],
    customerSubline: '',
    paymentLine: (p) => p.method,
    whenTime: () => '10:00 AM',
    shortDate: () => 'Dec 24',
    money: (n) => `INR ${n}`,
    discountMoney: (n) => `-${n}`,
    initialOf: () => 'A',
    erpnextLink: (dt, name) => `/app/${dt}/${name}`,
    customerRoute: (id) => `/customers/${id}`,
    quoteRoute: (id) => `/quotes/${id}`,
    giftCardRoute: (id) => `/gift-cards/${id}`,
    quoteDisplayId: (id) => id,
    copyText: () => {},
    copyFullAddress: () => {},
    emailCustomer: () => {},
  })

  app.component('RouterLink', {
    props: ['to'],
    render() { return Vue.h('a', { href: this.to }, this.$slots.default?.()) },
  })
  for (const name of ['Avatar', 'Badge', 'Button', 'Tooltip']) {
    app.component(name, { render() { return Vue.h('span', this.$slots.default?.()) } })
  }

  const html = await renderToString(app)
  assert.match(html, /Stripe/)
  assert.match(html, /Gift Card/)
  assert.match(html, /href="\/gift-cards\/GC-2026-00042"/)
  assert.match(html, /INR 500/)
})

test('IssueGiftCardDialog renders form, disabled scheduled notice, and one-time code reveal states', async () => {
  const { render } = compileTemplate('../../src/components/IssueGiftCardDialog.vue')

  function renderIssue(overrides = {}) {
    const app = createBaseApp(render, {
      open: true,
      dialogTitle: 'Issue gift card',
      submitting: false,
      isScheduled: false,
      hasCode: false,
      revealedCard: null,
      revealedCode: null,
      emailWarning: null,
      draft: {
        initialValue: '500',
        currency: 'INR',
        codeMode: 'auto',
        customCode: '',
        customer: '',
        purchaserEmail: '',
        sendToRecipient: false,
        recipientName: '',
        recipientEmail: '',
        recipientMessage: '',
        sendOn: '',
        expiresOn: '',
        note: '',
        sendEmail: true,
      },
      errors: {},
      currencyOptions: [{ label: 'INR', value: 'INR' }],
      customerSearch: { open: Vue.ref(false), query: Vue.ref(''), results: { loading: false } },
      customerOptions: [],
      emailDelivery: { mode: 'hidden', target: '', label: '' },
      showCustomCode: false,
      showExpirationDate: false,
      showInternalNote: false,
      copied: false,
      copyFailed: false,
      issuance: { copyCode: () => {} },
      submit: () => {},
      openCustomCode: () => {},
      closeCustomCode: () => {},
      resetForm: () => {},
      openIssuedCard: () => {},
      moneyIn: (a, c) => `${c} ${a}`,
      longDate: (d) => d,
      giftCardStatusKey: (s) => String(s || '').toLowerCase(),
      ...overrides,
    })
    app.component('Dialog', {
      render() { return Vue.h('div', [this.$slots.default?.(), this.$slots.actions?.()]) },
    })
    app.component('Checkbox', {
      props: ['label'],
      render() { return Vue.h('label', { 'data-checkbox': 'true' }, this.label) },
    })
    for (const name of [
      'Alert', 'Button', 'Combobox', 'DatePicker', 'FormControl', 'Select', 'StatusBadge', 'Switch', 'Textarea',
    ]) {
      app.component(name, {
        props: ['label', 'title'],
        render() { return Vue.h('div', this.label || this.title || '') },
      })
    }
    return renderToString(app)
  }

  const scheduledDisabledHtml = await renderIssue({
    draft: {
      initialValue: '500',
      currency: 'INR',
      sendToRecipient: true,
      recipientEmail: 'sam@example.com',
      sendOn: '2026-12-30',
    },
    isScheduled: true,
    emailDelivery: {
      mode: 'disabled',
      target: 'sam@example.com',
      label: 'Activates on Dec 30, 2026. Recipient emails are off in Email settings, so share the code manually.',
    },
  })
  assert.doesNotMatch(scheduledDisabledHtml, /data-checkbox/)
  assert.match(scheduledDisabledHtml, /Schedule gift card/)
  assert.match(scheduledDisabledHtml, /Activates on Dec 30, 2026/)

  const longRevealHtml = await renderIssue({
    hasCode: true,
    revealedCard: { initial_value: 500, currency: 'INR', status: 'Active' },
    revealedCode: 'SUPERLONGPARTNERPROMOCODE2026VIP',
  })
  assert.match(longRevealHtml, /SUPERLONGPARTNERPROMOCODE2026VIP/)
  assert.match(longRevealHtml, /\[overflow-wrap:anywhere\]/)
})

test('BulkGiftCardDialog renders polling, disconnected, expired, and unconfirmed CSV states', async () => {
  const { render } = compileTemplate('../../src/components/BulkGiftCardDialog.vue')

  function renderBulk(overrides = {}) {
    const result = overrides.result ?? null
    const journalEntries =
      overrides.journalEntries ??
      (result?.journal_entries?.length ? result.journal_entries : result?.journal_entry ? [result.journal_entry] : [])
    const app = createBaseApp(render, {
      open: true,
      dialogTitle: 'Bulk issue gift cards',
      submitting: false,
      downloading: false,
      isBusy: false,
      polling: false,
      result,
      journalEntries,
      progressPercent: null,
      pollDisconnectError: '',
      activeJobToken: null,
      jobFailedError: '',
      jobExpired: false,
      hasUnclearedCsv: false,
      confirmingDiscardCsv: false,
      clearingCsv: false,
      csvDownloaded: false,
      csvCleared: false,
      mode: 'generate',
      modeOptions: [],
      generateDraft: { count: '10', initialValue: '', currency: 'INR', codePrefix: '', expiresOn: '', note: '', postGl: true },
      importDraft: { csvContent: '', fileName: '', postGl: true, offsetAccount: '' },
      postGlTouched: { generate: false, import: false },
      showCodePrefix: false,
      showExpirationDate: false,
      showInternalNote: false,
      errors: {},
      currencyOptions: [],
      offsetAccountOptions: [],
      csvPreview: { missingColumns: [], rowCount: 0 },
      batchTotalPreview: null,
      MAX_BULK_COUNT: 1000,
      BULK_CSV_SAMPLE: '',
      count: (n) => Number(n).toLocaleString('en-US'),
      compactMaskedCode,
      moneyIn: (a, c) => `${c} ${a}`,
      erpnextLink: (dt, n) => `/app/${dt}/${n}`,
      giftCardRoute: (n) => `/gift-cards/${n}`,
      batch: {
        submit: () => {},
        reconnect: () => {},
        downloadGeneratedCsv: () => {},
        downloadSampleCsv: () => {},
        clearCsvFile: () => {},
      },
      requestStartAnotherBatch: () => {},
      discardCsv: () => {},
      resetAll: () => {},
      onCsvFilePicked: () => {},
      ...overrides,
    })
    app.component('Dialog', {
      render() { return Vue.h('div', [this.$slots.default?.(), this.$slots.actions?.()]) },
    })
    app.component('Progress', {
      props: ['value'],
      render() { return Vue.h('div', { 'data-progress': String(this.value) }) },
    })
    for (const name of [
      'Alert', 'Button', 'DatePicker', 'FormControl', 'LoadingText',
      'RouterLink', 'Select', 'Switch', 'TabButtons', 'Textarea',
    ]) {
      app.component(name, {
        props: ['label', 'title', 'text'],
        render() { return Vue.h('div', this.label || this.title || this.text || '') },
      })
    }
    return renderToString(app)
  }

  const disconnectedHtml = await renderBulk({ pollDisconnectError: 'Network timed out', activeJobToken: 'tok-123' })
  assert.match(disconnectedHtml, /Reconnect to batch/)
  assert.doesNotMatch(disconnectedHtml, /Start another batch/)

  const expiredHtml = await renderBulk({ jobExpired: true })
  assert.match(expiredHtml, /Batch status expired/)
  assert.match(expiredHtml, /Start another batch/)

  const discardGuardHtml = await renderBulk({
    result: { status: 'completed', mode: 'generate', created_count: 10, total_amount: 5000, currency: 'INR', download_token: 'dl-1' },
    hasUnclearedCsv: true,
    confirmingDiscardCsv: true,
  })
  assert.match(discardGuardHtml, /Clear CSV and start new/)
  assert.doesNotMatch(discardGuardHtml, /I saved the CSV/)

  const singleGeneratedHtml = await renderBulk({
    result: { status: 'completed', mode: 'generate', created_count: 1, total_amount: 500, currency: 'INR', download_token: 'dl-1' },
  })
  assert.match(singleGeneratedHtml, /1 gift card generated/)

  const completed = { status: 'completed', mode: 'generate', created_count: 10, total_amount: 5000, currency: 'INR', download_token: 'dl-1' }
  const downloadedHtml = await renderBulk({ result: completed, hasUnclearedCsv: true, csvDownloaded: true })
  assert.match(downloadedHtml, /Download again/)
  assert.match(downloadedHtml, /I saved the CSV/)

  const clearedHtml = await renderBulk({ result: completed, csvDownloaded: true, csvCleared: true })
  assert.match(clearedHtml, /CSV saved and cleared/)
  assert.doesNotMatch(clearedHtml, /Download again|Download your CSV now/)

  const pollingHtml = await renderBulk({ polling: true, result: { mode: 'generate', total: 100, processed: 40 }, progressPercent: 40 })
  assert.match(pollingHtml, /data-progress="40"/)
  assert.match(pollingHtml, /reopen Bulk issue or import CSV before refreshing or leaving this page/)

  const multiCurrencyImportHtml = await renderBulk({
    mode: 'import',
    result: {
      status: 'completed',
      mode: 'import',
      created_count: 25,
      skipped_count: 0,
      total_amount: 2500,
      currency: 'INR',
      journal_entries: ['ACC-JV-001', 'ACC-JV-002'],
      gift_cards: Array.from({ length: 25 }, (_, i) => ({
        name: `GC-${i + 1}`,
        last_characters: String(1000 + i),
        balance: 100,
        currency: 'INR',
      })),
    },
  })
  assert.match(multiCurrencyImportHtml, /Opening Journal Entries/)
  assert.match(multiCurrencyImportHtml, /ACC-JV-001/)
  assert.match(multiCurrencyImportHtml, /ACC-JV-002/)
  assert.match(multiCurrencyImportHtml, /First 20 of 25 imported gift cards/)

  const formGenerateHtml = await renderBulk({ mode: 'generate' })
  assert.match(formGenerateHtml, /Add code prefix/)
  assert.match(formGenerateHtml, /Add expiration date/)
  assert.match(formGenerateHtml, /Add internal note/)
  assert.match(formGenerateHtml, /Generate gift cards/)

  const formImportHtml = await renderBulk({
    mode: 'import',
    importDraft: { csvContent: 'code,balance\nABCD1234,100', fileName: '', postGl: true, offsetAccount: '' },
    csvPreview: { missingColumns: [], rowCount: 1 },
  })
  assert.match(formImportHtml, /Download sample CSV/)
  assert.match(formImportHtml, /Clear CSV/)
  assert.match(formImportHtml, /1 row detected/)
  assert.match(formImportHtml, /Imported cards do not send emails, and invalid rows are skipped\./)
})

test('GiftCardRail renders actions gated by server capabilities', async () => {
  const { render } = compileTemplate('../../src/components/gift_cards/GiftCardRail.vue')

  function renderRail(card, part = 'all', overrides = {}) {
    const caps = cardCapabilities(card)
    const app = createBaseApp(render, {
      card,
      stacked: false,
      part,
      showActions: part === 'all' || part === 'actions',
      showDetails: part === 'all' || part === 'details',
      isDisabled: !caps.canEditCard,
      isFrozen: caps.canUnfreeze,
      canAdjustBalance: caps.canCredit || caps.canDebit,
      canDeductBalance: caps.canDebit,
      canFreeze: caps.canFreeze,
      canRecognizeBreakage: caps.canRecognizeBreakage,
      hasLifecycleAction: caps.canRecognizeBreakage || caps.canUnfreeze || caps.canFreeze,
      adjustMode: null,
      adjustAmount: '',
      adjustNote: '',
      adjustError: '',
      creditAction: { loading: false },
      debitAction: { loading: false },
      freezeAction: { loading: false },
      unfreezeAction: { loading: false },
      updateAction: { loading: false },
      freezingOpen: false,
      freezeReason: '',
      breakageDialogOpen: false,
      editingCustomer: false,
      customerDraft: '',
      customerSearch: { open: { value: false }, query: { value: '' }, results: { loading: false } },
      customerOptions: [],
      editingExpiry: false,
      expiryDraft: '',
      noteDraft: '',
      noteStatus: 'idle',
      startAdjust: () => {},
      cancelAdjust: () => {},
      submitAdjust: () => {},
      submitFreeze: () => {},
      handleUnfreeze: () => {},
      startEditCustomer: () => {},
      saveCustomer: () => {},
      startEditExpiry: () => {},
      saveExpiry: () => {},
      saveNote: () => {},
      longDate: (d) => d,
      moneyIn: (amount, currency) => `${currency} ${amount}`,
      erpnextLink: (dt, name) => `/app/${dt}/${name}`,
      customerRoute: (id) => `/customers/${id}`,
      orderRoute: (id) => `/orders/${id}`,
      ...overrides,
    })
    app.component('Button', { props: ['label'], render() { return Vue.h('button', this.label) } })
    app.component('RouterLink', { props: ['to'], render() { return Vue.h('a', { href: this.to }, this.$slots.default?.()) } })
    for (const name of ['Alert', 'Combobox', 'DatePicker', 'FormControl', 'RecognizeBreakageDialog', 'Textarea']) {
      app.component(name, { render: () => null })
    }
    return renderToString(app)
  }

  const activeHtml = await renderRail({
    name: 'GC-2', status: 'Active', balance: 120, available_balance: 120, currency: 'INR',
    capabilities: { can_edit_card: true, can_credit: true, can_debit: true, can_freeze: true },
  })
  assert.match(activeHtml, /Freeze gift card/)
  assert.match(activeHtml, /Add balance/)
  assert.match(activeHtml, /Deduct balance/)

  const scheduledHtml = await renderRail({
    name: 'GC-3', status: 'Scheduled', balance: 120, available_balance: 120, currency: 'INR',
    capabilities: { can_edit_card: true, can_credit: true },
  })
  assert.doesNotMatch(scheduledHtml, /Freeze gift card/)
  assert.doesNotMatch(scheduledHtml, /Deduct balance/)
  assert.match(scheduledHtml, /Add balance/)

  const disabledBreakageHtml = await renderRail({
    name: 'GC-1', status: 'Disabled', balance: 120, currency: 'INR', reserved_amount: 0,
    capabilities: { can_recognize_breakage: true },
  })
  assert.match(disabledBreakageHtml, /Recognize breakage/)

  const exhaustedCreditHtml = await renderRail(
    {
      name: 'GC-4', status: 'Exhausted', balance: 0, currency: 'INR',
      capabilities: { can_edit_card: true, can_credit: true },
    },
    'all',
    { adjustMode: 'credit' },
  )
  assert.match(exhaustedCreditHtml, /Adding balance reactivates this card\./)

  const freezeInlineHtml = await renderRail(
    {
      name: 'GC-5', status: 'Active', balance: 100, currency: 'INR', customer: 'CUST-1', expires_on: '2027-01-01',
      capabilities: { can_edit_card: true, can_freeze: true },
    },
    'all',
    { freezingOpen: true, editingCustomer: true, editingExpiry: true },
  )
  assert.match(freezeInlineHtml, /Temporarily blocks redemptions at checkout until you unfreeze it\./)
  assert.match(freezeInlineHtml, /<button[^>]*>Freeze gift card<\/button>/)
  assert.match(freezeInlineHtml, /<button[^>]*>Remove customer<\/button>/)
  assert.match(freezeInlineHtml, /<button[^>]*>Save customer<\/button>/)
  assert.match(freezeInlineHtml, /<button[^>]*>Remove expiration<\/button>/)
  assert.match(freezeInlineHtml, /<button[^>]*>Save date<\/button>/)

  const expiredExpiryHtml = await renderRail(
    {
      name: 'GC-6', status: 'Expired', balance: 100, currency: 'INR', expires_on: '2026-01-01',
      capabilities: { can_edit_card: true },
    },
    'all',
    { editingExpiry: true },
  )
  assert.match(expiredExpiryHtml, /Setting a future date or removing expiration reactivates this gift card\./)
})

test('GiftCardDetail renders balance meter, collapsed mobile delivery header, and failure recovery actions', async () => {
  const { render } = compileTemplate('../../src/pages/GiftCardDetail.vue')
  const baseCard = {
    name: 'GC-2026-00002',
    last_characters: '2W6M',
    masked_code: '•••• •••• •••• 2W6M',
    status: 'Active',
    source: 'Manual',
    currency: 'INR',
    balance: 1500,
    initial_value: 2500,
    available_balance: 1500,
    reserved_amount: 0,
    recipient_name: 'Amina Gift',
    recipient_email: 'amina@example.com',
    recipient_message: 'Happy birthday!',
    notification_sent_at: '2026-12-24 10:05:00',
    sales_order: 'ORD-100',
    creation: '2026-12-24 10:00:00',
    transactions: [
      { name: 'GCT-1', transaction_type: 'Issue', amount: 2500, balance_after: 2500, currency: 'INR', processed_at: '2026-12-24 10:00:00' },
    ],
  }

  function renderDetail({
    hasRail,
    deliveryStatus = 'sent',
    allowEditRecipient = false,
    recipientExpanded = false,
    cardOverrides = {},
    stateOverrides = {},
  }) {
    const activeCard = {
      ...baseCard,
      delivery_status: deliveryStatus,
      capabilities: { can_edit_recipient: allowEditRecipient, can_resend_recipient: true },
      notification_delivered_at: deliveryStatus === 'resend_failed' ? '2026-12-24 10:05:00' : null,
      ...cardOverrides,
    }
    const capabilities = cardCapabilities(activeCard)
    const delivery = describeCardDelivery(activeCard, {
      shortDateTime: () => 'Dec 24, 10:00 AM',
      longDate: (d) => d,
      canEditRecipient: capabilities.canEditRecipient,
    })
    const app = createBaseApp(render, {
      card: activeCard,
      capabilities,
      delivery,
      cardRequest: { loading: false, error: null, reload: () => {} },
      route: { params: { id: activeCard.name } },
      isMobile: !hasRail,
      hasRail,
      hasCardActions: true,
      canRetryLoad: false,
      displayCode: '•••• 2W6M',
      breadcrumbs: [{ label: '•••• 2W6M' }],
      moreActions: [],
      hasRecipientInfo: true,
      quickResendTarget: 'recipient',
      mobileHeaderShowsEdit: delivery.status === 'failed' && capabilities.canEditRecipient,
      recipientSummaryLine: 'Amina Gift · amina@example.com',
      recipientExpanded,
      transactions: activeCard.transactions,
      editingRecipient: false,
      recipientDraft: { name: '', email: '', message: '', sendOn: '' },
      recipientEmailError: '',
      updateAction: { loading: false },
      disableAction: { loading: false },
      disableDialogOpen: false,
      disableReason: '',
      recognizeBreakage: false,
      resendingTarget: null,
      loadFailure: { icon: '', title: '', description: '' },
      compactMaskedCode,
      balancePercent: (b, i) => Math.round((b / i) * 100),
      balanceBarWidthClass: () => 'w-[60%]',
      giftCardStatusKey: (s) => s.toLowerCase(),
      sourceLabel: (s) => s,
      transactionTypeLabel: (t) => t,
      formatSignedAmount: (tx) => `+INR ${tx.amount}`,
      moneyIn: (amount, currency) => `${currency} ${amount}`,
      shortDate: () => 'Dec 24',
      shortDateTime: () => 'Dec 24, 10:00 AM',
      longDate: (d) => d,
      erpnextLink: (dt, name) => `/app/${dt}/${name}`,
      listRoute: (p) => p,
      orderRoute: (id) => `/orders/${id}`,
      startEditRecipient: () => {},
      toggleRecipientDetails: () => {},
      saveRecipient: () => {},
      resend: () => {},
      confirmDisable: () => {},
      ...stateOverrides,
    })
    app.component('AppPageHeader', { render() { return Vue.h('header', this.$slots.title?.()) } })
    app.component('GiftCardRail', { props: ['part'], render() { return Vue.h('div', { 'data-rail-part': this.part || 'all' }) } })
    app.component('RecordActivity', { props: ['emptyLabel'], render() { return Vue.h('section', { 'data-activity-empty': this.emptyLabel }) } })
    app.component('RouterLink', { props: ['to'], render() { return Vue.h('a', { href: this.to }, this.$slots.default?.()) } })
    app.component('Badge', { props: ['label'], render() { return Vue.h('span', { 'data-badge': this.label }, this.label) } })
    app.component('Button', { props: ['label'], render() { return Vue.h('button', this.label) } })
    app.component('Dialog', {
      render() { return Vue.h('div', { 'data-dialog': 'true' }, [this.$slots.default?.(), this.$slots.actions?.()]) },
    })
    app.component('Alert', {
      props: ['title', 'description'],
      render() { return Vue.h('div', { 'data-alert': 'true' }, [this.title, this.description]) },
    })
    app.component('Checkbox', {
      props: ['label', 'description'],
      render() { return Vue.h('label', { 'data-checkbox': 'true' }, [this.label, this.description]) },
    })
    app.component('DatePicker', {
      props: ['label', 'description'],
      render() { return Vue.h('div', { 'data-datepicker': 'true' }, [this.label, this.description]) },
    })
    for (const name of ['ScrollArea', 'PageBody']) {
      app.component(name, { render() { return Vue.h('div', this.$slots.default?.()) } })
    }
    for (const name of [
      'Breadcrumbs', 'Dropdown', 'EmptyState', 'FormControl', 'Skeleton', 'StatusBadge', 'Textarea',
    ]) {
      app.component(name, { render: () => null })
    }
    return renderToString(app)
  }

  const mobileFailedEditable = await renderDetail({ hasRail: false, deliveryStatus: 'failed', allowEditRecipient: true })
  assert.match(mobileFailedEditable, /data-badge="Delivery failed"/)
  assert.match(mobileFailedEditable, /<button[^>]*>Edit recipient<\/button>/)
  assert.doesNotMatch(mobileFailedEditable, /<button[^>]*>Resend to recipient<\/button>/)

  const mobileResendFailed = await renderDetail({
    hasRail: false,
    deliveryStatus: 'resend_failed',
    allowEditRecipient: false,
    recipientExpanded: true,
  })
  assert.match(mobileResendFailed, /data-badge="Resend failed"/)
  assert.match(mobileResendFailed, /Sent Dec 24, 10:00 AM\. Latest resend failed\. Try resending it\./)
  assert.match(mobileResendFailed, /<button[^>]*>Resend to recipient<\/button>/)

  const desktopBuyerReceipt = await renderDetail({
    hasRail: true,
    cardOverrides: {
      send_to_recipient: 1,
      recipient_email: 'amina@example.com',
      capabilities: { can_resend_customer: true },
    },
  })
  assert.match(desktopBuyerReceipt, /<button[^>]*>Resend receipt to customer<\/button>/)

  const desktopCodeToCustomer = await renderDetail({
    hasRail: true,
    cardOverrides: {
      send_to_recipient: 0,
      recipient_email: '',
      capabilities: { can_resend_customer: true },
    },
    stateOverrides: { hasRecipientInfo: false },
  })
  assert.match(desktopCodeToCustomer, /<button[^>]*>Resend code to customer<\/button>/)

  const scheduledDisableHtml = await renderDetail({
    hasRail: true,
    cardOverrides: { status: 'Scheduled', balance: 500 },
    stateOverrides: { editingRecipient: true, disableDialogOpen: true },
  })
  assert.match(scheduledDisableHtml, /Leave blank or pick today to activate the card and email the recipient right away\./)
  assert.match(scheduledDisableHtml, /<button[^>]*>Save recipient<\/button>/)
  assert.match(scheduledDisableHtml, /its scheduled email will not be sent\./)
  assert.match(scheduledDisableHtml, /keep the balance open in your accounts until you recognize breakage later\./)
  assert.match(scheduledDisableHtml, /<button[^>]*>Disable gift card permanently<\/button>/)
})

test('RecognizeBreakageDialog renders preview and neutral zero-closure outcome', async () => {
  const { render } = compileTemplate('../../src/components/RecognizeBreakageDialog.vue')

  function renderBreakage(overrides = {}) {
    const recognizedResult = overrides.recognizedResult ?? null
    const recognizedEntries =
      overrides.recognizedEntries ??
      (recognizedResult?.journal_entries?.length
        ? recognizedResult.journal_entries
        : recognizedResult?.journal_entry
          ? [recognizedResult.journal_entry]
          : [])
    const app = createBaseApp(render, {
      open: true,
      giftCard: null,
      dialogTitle: 'Recognize breakage',
      asOfDate: '',
      note: '',
      previewRequest: { loading: false, error: null, data: { eligible_count: 1, total_breakage: 200, currency: 'INR', gift_cards: [] } },
      preview: { eligible_count: 1, total_breakage: 200, currency: 'INR', liability_account: 'Liab', breakage_income_account: 'Inc', gift_cards: [] },
      eligibleCards: [{ name: 'GC-1', last_characters: '7K9P', status: 'Expired', balance: 200, currency: 'INR' }],
      recognizedResult,
      recognizedEntries,
      recognizeAction: { loading: false },
      canSubmit: true,
      isSingleCard: false,
      loadPreview: () => {},
      submit: () => {},
      count: (v) => String(v),
      compactMaskedCode,
      moneyIn: (a, c) => `${c} ${a}`,
      shortDate: (v) => v,
      giftCardStatusKey: (s) => s.toLowerCase(),
      erpnextLink: (dt, n) => `/app/${dt}/${n}`,
      errorMessage: (e) => String(e),
      ...overrides,
    })
    app.component('Dialog', { render() { return Vue.h('div', [this.$slots.default?.(), this.$slots.actions?.()]) } })
    app.component('StatusBadge', { props: ['status'], render() { return Vue.h('span', this.status) } })
    app.component('Alert', {
      props: ['theme', 'title', 'description'],
      render() { return Vue.h('div', { 'data-alert-theme': this.theme }, [this.title, this.description]) },
    })
    for (const name of ['Button', 'DatePicker', 'FormControl', 'Skeleton', 'Textarea']) {
      app.component(name, {
        props: ['label', 'title', 'description'],
        render() { return Vue.h('div', [this.label || this.title || '', this.description || ''].filter(Boolean).join(' ')) },
      })
    }
    return renderToString(app)
  }

  const previewHtml = await renderBreakage()
  assert.match(previewHtml, /INR 200/)
  assert.match(previewHtml, /•••• 7K9P/)
  assert.match(previewHtml, /data-alert-theme="amber"/)
  assert.match(previewHtml, /This posts accounting entries and cannot be undone/)
  assert.match(previewHtml, /Leave blank to include all eligible cards\./)

  const multiResultHtml = await renderBreakage({
    recognizedResult: {
      recognized_count: 2,
      total_breakage: 500,
      currency: 'INR',
      unconverted_currencies: ['EUR'],
      journal_entries: ['ACC-JV-010', 'ACC-JV-011'],
    },
  })
  assert.match(multiResultHtml, /Remaining balances were zeroed out, expired cards were permanently disabled, and breakage income was posted\./)
  assert.match(multiResultHtml, /Excludes EUR \(no exchange rate to INR\)\./)
  assert.match(multiResultHtml, /Accounting entries/)
  assert.match(multiResultHtml, /ACC-JV-010/)
  assert.match(multiResultHtml, /ACC-JV-011/)

  const zeroHtml = await renderBreakage({ recognizedResult: { recognized_count: 0, total_breakage: 0, currency: 'INR' } })
  assert.match(zeroHtml, /data-alert-theme="gray"/)
  assert.match(zeroHtml, /No gift cards were closed/)
})

test('GiftCardSettings starts with ERPNext accounting collapsed and expands when toggled', async () => {
  const { render } = compileTemplate('../../src/components/settings/GiftCardSettings.vue')

  function renderSettings(accountingOpen) {
    const app = createBaseApp(render, {
      settings: { loading: false, error: null, data: { enabled: 1 } },
      values: { enabled: 1, default_expiry_policy: 'Never', max_cards_per_order: 3 },
      enabled: true,
      usesDurationExpiry: false,
      maxIssueAmountDisplay: '',
      currencySymbol: '₹',
      accountingOpen,
      liabilityAccountOptions: [],
      expenseAccountOptions: [],
      incomeAccountOptions: [],
      taxTemplateOptions: [],
      EXPIRY_POLICY_OPTIONS: [],
      EXPIRY_UNIT_OPTIONS: [],
      isSaving: () => false,
      set: () => {},
      commitField: () => {},
      commitMaxIssueAmount: () => {},
    })
    app.directive('scroll-fade', {})
    for (const name of ['SettingsPanelHeader', 'SettingsBody', 'SettingsRow']) {
      app.component(name, { props: ['title', 'description'], render() { return Vue.h('div', [this.title, this.$slots.default?.()]) } })
    }
    for (const name of ['Button', 'EmptyState', 'Select', 'SettingsSkeleton', 'Switch', 'TextInput']) {
      app.component(name, { render() { return Vue.h('div') } })
    }
    return renderToString(app)
  }

  const collapsed = await renderSettings(false)
  assert.match(collapsed, /aria-controls="gift-card-accounting-panel"[^>]*aria-expanded="false"/)
  assert.match(collapsed, /grid-rows-\[0fr\]/)
  assert.match(collapsed, /\binert\b/)

  const expanded = await renderSettings(true)
  assert.match(expanded, /aria-controls="gift-card-accounting-panel"[^>]*aria-expanded="true"/)
  assert.match(expanded, /grid-rows-\[1fr\]/)
  assert.doesNotMatch(expanded, /\binert\b/)
})

test('IssueGiftCardDialog cannot be dismissed while it submits or shows the one-time code', () => {
  const state = { submitting: Vue.ref(false), hasCode: Vue.ref(false) }
  const Dialog = loadComponent('components/IssueGiftCardDialog', {
    ...stubs('Alert', 'Button', 'Checkbox', 'Combobox', 'DatePicker', 'FormControl', 'Select', 'Switch', 'Textarea', 'StatusBadge'),
    Dialog: stub('dialog'),
    toast: {},
    useRouter: () => ({}),
    newRequestKey: () => 'key',
    trySubmit: async () => true,
    useAdminAction: () => ({}),
    useAdminRead: () => ({ data: null, reload() {} }),
    bootValue: () => 'INR',
    longDate: String,
    moneyIn: String,
    createGiftCardIssuanceController: () => ({
      ...state,
      draft: Vue.reactive({}),
      errors: Vue.ref({}),
      revealedCard: Vue.ref(null),
      revealedCode: Vue.ref(null),
      emailWarning: Vue.ref(null),
      copied: Vue.ref(false),
      copyFailed: Vue.ref(false),
      isScheduled: Vue.ref(false),
      emailDelivery: () => ({ mode: 'hidden' }),
      clearCopyFeedback() {},
    }),
    getCurrencyOptions: () => [],
    giftCardStatusKey,
    useLinkSearch: () => ({ open: Vue.ref(false), query: Vue.ref(''), results: {} }),
    giftCardRoute: String,
    __: translate,
  })

  const dismissible = ({ submitting, hasCode }) => {
    state.submitting.value = submitting
    state.hasCode.value = hasCode
    const view = mount({ render: () => Vue.h(Dialog, { open: true }) })
    const value = findNode(view.root, (node) => node.type === 'dialog').props.dismissible
    view.unmount()
    return value
  }
  assert.equal(dismissible({ submitting: false, hasCode: false }), true)
  assert.equal(dismissible({ submitting: true, hasCode: false }), false)
  assert.equal(dismissible({ submitting: false, hasCode: true }), false)
})

test('RecognizeBreakageDialog passes its filters as reactive params, not as ignored fetch arguments', async () => {
  function openBreakage(giftCard) {
    const fetches = []
    let readOptions
    const Dialog = loadComponent('components/RecognizeBreakageDialog', {
      ...stubs('Alert', 'Button', 'DatePicker', 'Skeleton', 'Textarea', 'StatusBadge'),
      Dialog: stub('dialog'),
      toast: {},
      trySubmit: async () => true,
      useAdminAction: () => Vue.reactive({ loading: false, data: null }),
      useAdminRead: (path, options) => {
        assert.equal(path, 'gift_cards.preview_breakage')
        readOptions = options
        return Vue.reactive({
          data: null,
          error: null,
          loading: false,
          fetch: (...args) => fetches.push({ args, params: options.params() }),
        })
      },
      erpnextLink: String,
      errorMessage: String,
      count: String,
      moneyIn: String,
      shortDate: String,
      compactMaskedCode,
      giftCardStatusKey,
      __: translate,
    })
    const open = Vue.ref(false)
    const view = mount({ render: () => Vue.h(Dialog, { open: open.value, giftCard }) })
    return { ...view, open, fetches, readOptions }
  }

  const single = openBreakage({ name: 'GC-1', last_characters: '7K9P' })
  assert.equal(single.readOptions.immediate, false)
  single.open.value = true
  await Vue.nextTick()
  assert.deepEqual(single.fetches, [{ args: [], params: { gift_cards: '["GC-1"]' } }])
  single.unmount()

  const batch = openBreakage(null)
  batch.open.value = true
  await Vue.nextTick()
  await Vue.nextTick()
  assert.deepEqual(batch.fetches, [{ args: [], params: {} }])
  findNode(batch.root, (node) => node.type === 'DatePicker').props['onUpdate:modelValue']('2026-12-01')
  await Vue.nextTick()
  assert.deepEqual(batch.fetches.at(-1), { args: [], params: { as_of_date: '2026-12-01' } })
  batch.unmount()
})

test('RecognizeBreakageDialog uses singular or plural success toasts and skips info toast on zero closure', async () => {
  async function runSubmit(response) {
    const toasts = { success: [], info: [] }
    const action = Vue.reactive({ loading: false, data: null })
    const Dialog = loadComponent('components/RecognizeBreakageDialog', {
      ...stubs('Alert', 'Button', 'DatePicker', 'Skeleton', 'Textarea', 'StatusBadge'),
      Dialog: stub('dialog'),
      toast: {
        success: (message) => toasts.success.push(message),
        info: (message) => toasts.info.push(message),
      },
      trySubmit: async (target) => {
        target.data = response
        return true
      },
      useAdminAction: () => action,
      useAdminRead: () =>
        Vue.reactive({
          data: {
            eligible_count: 1,
            total_breakage: 200,
            currency: 'INR',
            gift_cards: [{ name: 'GC-1', last_characters: '7K9P', status: 'Expired', balance: 200, currency: 'INR' }],
          },
          error: null,
          loading: false,
          fetch: () => {},
        }),
      erpnextLink: String,
      errorMessage: String,
      count: String,
      moneyIn: (amount, currency) => `${currency} ${amount}`,
      shortDate: String,
      compactMaskedCode,
      giftCardStatusKey,
      __: translate,
    })
    const view = mount({ render: () => Vue.h(Dialog, { open: true }) })
    await Vue.nextTick()
    const submitButton = findNode(
      view.root,
      (node) => node.type === 'Button' && node.props.label === 'Recognize breakage',
    )
    await submitButton.props.onClick()
    view.unmount()
    return toasts
  }

  assert.deepEqual(await runSubmit({ recognized_count: 1, total_breakage: 200, currency: 'INR' }), {
    success: ['Recognized INR 200 on 1 gift card'],
    info: [],
  })
  assert.deepEqual(await runSubmit({ recognized_count: 3, total_breakage: 600, currency: 'INR' }), {
    success: ['Recognized INR 600 across 3 gift cards'],
    info: [],
  })
  assert.deepEqual(await runSubmit({ recognized_count: 0, total_breakage: 0, currency: 'INR' }), {
    success: [],
    info: [],
  })
})

function openRefund(status) {
  const Dialog = loadComponent('components/RefundDialog', {
    ...refundAllocation,
    ...stubs('Alert', 'Button', 'Checkbox', 'FormControl', 'Switch', 'TextInput'),
    Dialog: stub('dialog'),
    toast: {},
    trySubmit: async () => true,
    useMethodAction: () => ({}),
    moneyIn: (amount, currency) => `${currency} ${amount}`,
    symbolFor: () => '$',
    compactMaskedCode,
    __: translate,
  })
  const view = mount({
    render: () => Vue.h(Dialog, { open: true, orderId: 'ORD-1', status: { version: 'v1', currency: 'USD', precision: 2, ...status } }),
  })
  const find = (type) => findNode(view.root, (node) => node.type === type)
  const submitButton = () => findNode(view.root, (node) => node.type === 'Button' && node.props.variant === 'solid')
  return { ...view, find, submitButton, text: () => textOf(view.root) }
}

const giftCardOnlyRefund = {
  total_refundable: 100,
  gateway_refundable: 100,
  gift_cards: [],
  is_mixed_order: false,
  non_gift_card_refundable: 0,
  purchased_gift_cards: [
    {
      sales_order_item: 'SOI-1',
      title: 'Gift Card $100',
      amount: 100,
      is_used: false,
      cards: [{ gift_card: 'GC-1', masked_code: '•••• •••• •••• 7K9P' }],
    },
  ],
}

test('RefundDialog leaves purchased gift cards unticked and names the cards a ticked refund disables', async () => {
  for (const status of [
    giftCardOnlyRefund,
    { ...giftCardOnlyRefund, is_mixed_order: true, total_refundable: 150, gateway_refundable: 150, non_gift_card_refundable: 50 },
  ]) {
    const view = openRefund(status)
    assert.equal(view.find('Checkbox').props['model-value'] ?? view.find('Checkbox').props.modelValue, false)
    assert.doesNotMatch(view.text(), /permanently disables/)
    assert.equal(view.submitButton().props.disabled, !status.is_mixed_order)

    view.find('Checkbox').props['onUpdate:modelValue'](true)
    await Vue.nextTick()
    const warning = findNode(view.root, (node) => /permanently disables/.test(node.props.title ?? ''))
    assert.match(textOf(warning), /•••• 7K9P/)
    assert.equal(view.submitButton().props.disabled, false)

    view.find('TextInput').props['onUpdate:modelValue']('40')
    await Vue.nextTick()
    assert.match(view.text(), /Refund at least .+ to cover the purchased gift cards/)
    assert.equal(view.submitButton().props.disabled, true)
    view.unmount()
  }
})

test('RefundDialog sends an expired card\'s share to a new gift card', async () => {
  const expiredCard = { gift_card: 'GC-9', masked_code: '•••• 3V2N', refundable: 0, is_expired: true }
  const status = { gift_cards_enabled: true, total_refundable: 100, gift_cards: [expiredCard] }
  const expiredPart = /USD 40 of this order was paid with a gift card that has expired/
  const hasExpiredNotice = (view) => Boolean(findNode(view.root, (node) => expiredPart.test(node.props.title ?? '')))

  const split = openRefund({ ...status, gateway_refundable: 60 })
  assert.equal(hasExpiredNotice(split), true)
  assert.match(split.text(), /Expired/)
  assert.match(split.text(), /USD 60\s*\/ USD 60/)
  assert.equal(split.submitButton().props.disabled, false)
  split.unmount()

  const cardOnly = openRefund({ ...status, gateway_refundable: 0 })
  assert.equal(cardOnly.submitButton().props.label, 'Issue USD 100 gift card')
  assert.equal(cardOnly.submitButton().props.disabled, false)
  cardOnly.unmount()
})

test('RefundDialog offers a new gift card only while gift cards are enabled', () => {
  const simple = { total_refundable: 100, gateway_refundable: 100, gift_cards: [] }
  for (const [enabled, offered] of [[true, true], [false, false], [undefined, false]]) {
    const view = openRefund({ ...simple, gift_cards_enabled: enabled })
    assert.equal(Boolean(view.find('Switch')), offered)
    view.unmount()
  }
})

test('RefundDialog keeps the manual refund warning on simple, split, and mixed orders', async () => {
  const splitTenders = {
    total_refundable: 150,
    gateway_refundable: 100,
    gift_cards: [{ gift_card: 'GC-9', masked_code: '•••• 3V2N', refundable: 50 }],
  }
  const simple = openRefund({ total_refundable: 100, gateway_refundable: 100, gift_cards: [], manual: true })
  assert.match(simple.text(), /returning USD 100 to the customer for ORD-1\. This action does not send money/)
  assert.equal(simple.submitButton().props.label, 'Record USD 100 refund')
  simple.unmount()

  const split = openRefund({ ...splitTenders, manual: true })
  assert.match(split.text(), /returning USD 100 to the customer for ORD-1\. This action does not send that money/)
  assert.equal(split.submitButton().props.label, 'Record & credit USD 150')
  split.find('TextInput').props['onUpdate:modelValue']('0')
  await Vue.nextTick()
  assert.doesNotMatch(split.text(), /does not send/)
  assert.match(split.text(), /Sends USD 50 back to the selected payment methods on ORD-1\. Stock does not change, and this cannot be undone from here\./)
  assert.equal(split.submitButton().props.label, 'Refund USD 50')
  split.unmount()

  const mixed = openRefund({ ...giftCardOnlyRefund, is_mixed_order: true, total_refundable: 150, gateway_refundable: 150, non_gift_card_refundable: 50, manual: true })
  assert.match(mixed.text(), /returning USD 50 to the customer/)
  mixed.unmount()

  const automatic = openRefund({ ...splitTenders, manual: false })
  assert.doesNotMatch(automatic.text(), /does not send/)
  assert.match(automatic.text(), /Sends USD 150 back to the selected payment methods on ORD-1\. Stock does not change, and this cannot be undone from here\./)
  assert.equal(automatic.submitButton().props.label, 'Refund USD 150')
  automatic.unmount()

  const onlineSingle = openRefund({ total_refundable: 100, gateway_refundable: 100, gift_cards: [], manual: false })
  assert.match(
    onlineSingle.text(),
    /USD 100 goes back to the customer on ORD-1 via their original payment method\. Stock does not change, and this cannot be undone from here\./,
  )
  onlineSingle.unmount()
})

test('ProductDetail hides Shipping only for gift cards, while stock controls follow stock tracking', () => {
  const source = readFileSync(new URL('../../src/pages/ProductDetail.vue', import.meta.url), 'utf8')
  assert.match(source, /hasSizes\.value && !isGiftCard\.value && \{ id: 'product-shipping'/)
  assert.match(source, /<ProductShipping v-if="hasSizes && !isGiftCard"/)
  assert.match(source, /if \(!tracksStock\.value\) return __\('Published'\)/)
})
