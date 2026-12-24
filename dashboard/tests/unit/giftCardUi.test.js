import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import * as Vue from 'vue'
import { compile } from '@vue/compiler-dom'
import { parse } from '@vue/compiler-sfc'
import { renderToString } from '@vue/server-renderer'

function compileTemplate(relativePath) {
  const source = readFileSync(new URL(relativePath, import.meta.url), 'utf8')
  const { descriptor } = parse(source)
  const { code } = compile(descriptor.template.content, { mode: 'function', prefixIdentifiers: true })
  return { source, render: new Function('Vue', code)(Vue) }
}

function createBaseApp(render, state) {
  const app = Vue.createSSRApp({ render, setup: () => state })
  app.config.globalProperties.__ = (text, args) =>
    Array.isArray(args) ? text.replace(/\{(\d+)\}/g, (_, i) => String(args[i] ?? '')) : text
  app.directive('scroll-fade', {})
  return app
}

test('OrderDetail renders digital gift card section with issued card links outside UnfulfilledCard', async () => {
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
  assert.match(html, /•••• •••• •••• 7K9P/)
  assert.match(html, /sam@example\.com/)
})

test('OrderRail renders split-tender Gift Card masked code and link alongside gateway payment', async () => {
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
  assert.match(html, /INR 1000/)
  assert.match(html, /Gift Card/)
  assert.match(html, /href="\/gift-cards\/GC-2026-00042"/)
  assert.match(html, /•••• •••• •••• 7K9P/)
  assert.match(html, /INR 500/)
})

test('GiftCardSettings autosaves per field, raises section headings, unifies expiration copy, aligns control widths, and maps blank limit to 0', () => {
  const source = readFileSync(
    new URL('../../src/components/settings/GiftCardSettings.vue', import.meta.url),
    'utf8',
  )
  assert.match(source, /useSettingsAutosave/)
  assert.match(source, /gift_cards\.get_gift_card_settings/)
  assert.match(source, /gift_cards\.save_gift_card_settings/)
  assert.doesNotMatch(source, /label="__\('Save/)

  const enableIdx = source.indexOf("__('Enable gift cards')")
  const expiryIdx = source.indexOf("__('Expiration and limits')")
  const policyIdx = source.indexOf("__('Storefront policies')")
  const accountingIdx = source.indexOf("__('ERPNext accounting')")
  assert.ok(enableIdx > 0 && enableIdx < expiryIdx, 'Enable must come before Expiration and limits')
  assert.ok(expiryIdx < policyIdx, 'Expiration and limits must come before Storefront policies')
  assert.ok(policyIdx < accountingIdx, 'Storefront policies must come before ERPNext accounting')

  assert.match(source, /<h2 class="text-xl font-semibold text-ink-gray-9">/)
  assert.equal((source.match(/<h3 class="text-base font-semibold text-ink-gray-9">/g) ?? []).length, 3)
  assert.doesNotMatch(source, /<h3 class="text-lg/)
  assert.match(source, /Default expiration policy/)
  assert.match(source, /Default expiration duration/)
  assert.doesNotMatch(source, /__\('[^']*expiry/i)
  assert.doesNotMatch(source, /sm:w-40/)
  assert.match(source, /:placeholder="__\('No limit'\)"/)
  assert.match(source, /Leave blank for no limit\./)
  assert.match(source, /formatOptionalLimit/)
  assert.match(source, /parseOptionalLimit/)

  assert.match(source, /Credited on sale, debited on redemption\./)
  assert.match(source, /Debited on complimentary issuance and promos\./)
  assert.match(source, /Credited when expired or disabled balances close\./)
  assert.match(source, /0% tax template applied to gift card sales\./)
  assert.match(source, /<TextInput[\s\S]*max-sm:h-10/)
})

test('IssueGiftCardDialog unifies inline email delivery, wraps long codes, keeps value and currency on one mobile row, and aligns optional chips', async () => {
  const { source, render } = compileTemplate('../../src/components/IssueGiftCardDialog.vue')
  assert.match(source, /dir="ltr"/)
  assert.match(source, /shown only once and cannot be viewed again/)
  assert.match(source, /reveal\.clear\(\)/)
  assert.doesNotMatch(source, /<Dialog[\s\S]*<Dialog/)
  assert.doesNotMatch(source, /Send email notification/)
  assert.match(source, /grid-cols-\[minmax\(0,1fr\)_6\.5rem\]/)
  assert.match(source, /sm:grid-cols-\[repeat\(2,minmax\(0,1fr\)\)\]/)
  assert.match(source, /<Combobox[\s\S]*class="w-full"/)
  assert.match(source, /__\('Custom code'\)/)
  assert.match(source, /__\('Expiration date'\)/)
  assert.match(source, /__\('Internal note'\)/)
  assert.match(source, /describeIssueEmailDelivery/)
  assert.match(source, /writeTextToClipboard/)
  assert.match(source, /Couldn't copy\. Select the code to copy it manually\./)
  assert.match(source, /min-w-28/)
  assert.match(source, /recipientEmailEnabled:\s*\{\s*type:\s*Boolean,\s*default:\s*true\s*\}/)
  assert.match(source, /issuedEmailEnabled:\s*\{\s*type:\s*Boolean,\s*default:\s*true\s*\}/)
  assert.match(source, /__\('Recipient name \(optional\)'\)/)
  assert.match(source, /__\('Personal message \(optional\)'\)/)
  assert.doesNotMatch(source, /:placeholder="__\('Optional'\)"/)
  assert.match(source, /Leave blank to send right away\./)
  assert.match(source, /__\('Schedule gift card'\)/)

  function renderIssue(overrides = {}) {
    const app = createBaseApp(render, {
      open: true,
      dialogTitle: 'Issue gift card',
      submitting: false,
      isScheduled: false,
      reveal: {
        hasCode: Vue.ref(false),
        card: Vue.ref(null),
        code: Vue.ref(null),
        emailWarning: Vue.ref(null),
      },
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
      submit: () => {},
      copyCode: () => {},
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

  const hiddenHtml = await renderIssue({ emailDelivery: { mode: 'hidden', target: '', label: '' } })
  assert.doesNotMatch(hiddenHtml, /data-checkbox/)
  assert.doesNotMatch(hiddenHtml, /role="status"/)

  const toggleHtml = await renderIssue({
    emailDelivery: { mode: 'toggle', target: 'sam@example.com', label: 'Email the code to sam@example.com' },
  })
  assert.match(toggleHtml, /data-checkbox/)
  assert.match(toggleHtml, /Email the code to sam@example\.com/)

  const scheduledHtml = await renderIssue({
    draft: {
      initialValue: '500',
      currency: 'INR',
      customer: '',
      purchaserEmail: '',
      sendToRecipient: true,
      recipientEmail: 'sam@example.com',
      recipientName: '',
      recipientMessage: '',
      sendOn: '2026-12-30',
      customCode: '',
      expiresOn: '',
      note: '',
      sendEmail: true,
    },
    isScheduled: true,
    emailDelivery: {
      mode: 'scheduled',
      target: 'sam@example.com',
      label: 'The gift card email will be sent to sam@example.com on Dec 30, 2026.',
    },
  })
  assert.doesNotMatch(scheduledHtml, /data-checkbox/)
  assert.match(scheduledHtml, /The gift card email will be sent to sam@example\.com on Dec 30, 2026\./)
  assert.match(scheduledHtml, /Schedule gift card/)

  const disabledScheduledHtml = await renderIssue({
    draft: {
      initialValue: '500',
      currency: 'INR',
      customer: '',
      purchaserEmail: '',
      sendToRecipient: true,
      recipientEmail: 'sam@example.com',
      recipientName: '',
      recipientMessage: '',
      sendOn: '2026-12-30',
      customCode: '',
      expiresOn: '',
      note: '',
      sendEmail: true,
    },
    isScheduled: true,
    emailDelivery: {
      mode: 'disabled',
      target: 'sam@example.com',
      label: 'Activates on Dec 30, 2026. Recipient emails are off in Email settings, so share the code manually.',
    },
  })
  assert.doesNotMatch(disabledScheduledHtml, /data-checkbox/)
  assert.match(disabledScheduledHtml, /bg-surface-amber-1/)
  assert.match(
    disabledScheduledHtml,
    /Activates on Dec 30, 2026\. Recipient emails are off in Email settings, so share the code manually\./,
  )
  assert.match(disabledScheduledHtml, /Schedule gift card/)

  const disabledImmediateHtml = await renderIssue({
    isScheduled: false,
    emailDelivery: {
      mode: 'disabled',
      target: 'buyer@example.com',
      label: 'Gift card emails are off in Email settings, so share the code manually.',
    },
  })
  assert.doesNotMatch(disabledImmediateHtml, /data-checkbox/)
  assert.match(disabledImmediateHtml, /Gift card emails are off in Email settings, so share the code manually\./)
  assert.match(disabledImmediateHtml, /Issue gift card/)

  const shortRevealHtml = await renderIssue({
    reveal: {
      hasCode: Vue.ref(true),
      card: Vue.ref({ initial_value: 500, currency: 'INR', status: 'Active' }),
      code: Vue.ref('ABCD-1234-EFGH-5678'),
      emailWarning: Vue.ref(null),
    },
  })
  assert.match(shortRevealHtml, /whitespace-nowrap/)

  const longRevealHtml = await renderIssue({
    reveal: {
      hasCode: Vue.ref(true),
      card: Vue.ref({ initial_value: 500, currency: 'INR', status: 'Active' }),
      code: Vue.ref('SUPERLONGPARTNERPROMOCODE2026VIP'),
      emailWarning: Vue.ref(null),
    },
  })
  assert.match(longRevealHtml, /\[overflow-wrap:anywhere\]/)
})

test('BulkGiftCardDialog supports Generate batch and Import CSV modes with one-time download warning', () => {
  const source = readFileSync(
    new URL('../../src/components/BulkGiftCardDialog.vue', import.meta.url),
    'utf8',
  )
  assert.match(source, /gift_cards\.bulk_issue_gift_cards/)
  assert.match(source, /gift_cards\.get_bulk_gift_card_job/)
  assert.match(source, /gift_cards\.download_bulk_gift_card_csv/)
  assert.match(source, /Generate batch/)
  assert.match(source, /Import CSV/)
  assert.match(source, /downloaded only once/)
  assert.doesNotMatch(source, /<Dialog[\s\S]*<Dialog/)
})

test('RecognizeBreakageDialog previews eligible cards, formats counts, offers Try again on error, and renders zero closures neutrally', async () => {
  const { source, render } = compileTemplate('../../src/components/RecognizeBreakageDialog.vue')
  assert.match(source, /gift_cards\.preview_breakage/)
  assert.match(source, /gift_cards\.recognize_breakage/)
  assert.doesNotMatch(source, /<Dialog[\s\S]*<Dialog/)
  assert.match(source, /Try again/)
  assert.match(source, /count\(preview\.eligible_count\)/)
  assert.match(source, /No gift cards were closed/)

  function renderBreakage(overrides = {}) {
    const app = createBaseApp(render, {
      open: true,
      giftCard: null,
      dialogTitle: 'Recognize breakage',
      asOfDate: '',
      note: '',
      previewRequest: {
        loading: false,
        error: null,
        data: {
          eligible_count: 2,
          total_breakage: 350,
          currency: 'INR',
          liability_account: 'Gift Card Liability - Test',
          breakage_income_account: 'Gift Card Breakage Income - Test',
          gift_cards: [
            { name: 'GC-2026-00001', last_characters: '7K9P', masked_code: '•••• •••• •••• 7K9P', status: 'Expired', balance: 200, currency: 'INR', expires_on: '2026-12-01' },
            { name: 'GC-2026-00002', last_characters: '9M2X', masked_code: '•••• •••• •••• 9M2X', status: 'Disabled', balance: 150, currency: 'INR', disabled_at: '2026-12-10 10:00:00' },
          ],
        },
      },
      preview: {
        eligible_count: 2,
        total_breakage: 350,
        currency: 'INR',
        liability_account: 'Gift Card Liability - Test',
        breakage_income_account: 'Gift Card Breakage Income - Test',
        gift_cards: [
          { name: 'GC-2026-00001', last_characters: '7K9P', masked_code: '•••• •••• •••• 7K9P', status: 'Expired', balance: 200, currency: 'INR', expires_on: '2026-12-01' },
          { name: 'GC-2026-00002', last_characters: '9M2X', masked_code: '•••• •••• •••• 9M2X', status: 'Disabled', balance: 150, currency: 'INR', disabled_at: '2026-12-10 10:00:00' },
        ],
      },
      eligibleCards: [
        { name: 'GC-2026-00001', last_characters: '7K9P', masked_code: '•••• •••• •••• 7K9P', status: 'Expired', balance: 200, currency: 'INR', expires_on: '2026-12-01' },
        { name: 'GC-2026-00002', last_characters: '9M2X', masked_code: '•••• •••• •••• 9M2X', status: 'Disabled', balance: 150, currency: 'INR', disabled_at: '2026-12-10 10:00:00' },
      ],
      recognizedResult: null,
      recognizeAction: { loading: false },
      canSubmit: true,
      isSingleCard: false,
      loadPreview: () => {},
      submit: () => {},
      count: (value) => String(value),
      compactMaskedCode: (card) => `•••• ${card.last_characters}`,
      moneyIn: (amount, currency) => `${currency} ${amount}`,
      shortDate: (value) => value,
      giftCardStatusKey: (status) => String(status || '').toLowerCase(),
      erpnextLink: (dt, name) => `/app/${dt}/${name}`,
      errorMessage: (error) => String(error),
      ...overrides,
    })

    app.component('Dialog', {
      render() {
        return Vue.h('div', [this.$slots.default?.(), this.$slots.actions?.()])
      },
    })
    app.component('StatusBadge', {
      props: ['status'],
      render() { return Vue.h('span', this.status) },
    })
    app.component('Alert', {
      props: ['theme', 'title', 'description'],
      render() {
        return Vue.h('div', { 'data-alert-theme': this.theme }, [
          this.title,
          this.description,
          this.$slots.actions?.(),
        ])
      },
    })
    for (const name of ['Button', 'DatePicker', 'FormControl', 'Skeleton', 'Textarea']) {
      app.component(name, {
        props: ['label', 'title'],
        render() { return Vue.h('div', this.label || this.title || '') },
      })
    }
    return renderToString(app)
  }

  const previewHtml = await renderBreakage()
  assert.match(previewHtml, /INR 350/)
  assert.match(previewHtml, /•••• 7K9P/)
  assert.match(previewHtml, /•••• 9M2X/)
  assert.match(previewHtml, /Gift Card Liability - Test/)
  assert.match(previewHtml, /Gift Card Breakage Income - Test/)

  const zeroResultHtml = await renderBreakage({
    recognizedResult: { recognized_count: 0, total_breakage: 0, currency: 'INR', journal_entry: null },
  })
  assert.match(zeroResultHtml, /data-alert-theme="gray"/)
  assert.match(zeroResultHtml, /No gift cards were closed/)
  assert.doesNotMatch(zeroResultHtml, /data-alert-theme="green"/)

  const errorHtml = await renderBreakage({
    previewRequest: { loading: false, error: new Error('Network error'), data: null },
    preview: null,
  })
  assert.match(errorHtml, /Try again/)
})

test('GiftCards page formats compact codes, shows mobile owner context, moves Create product into mobile overflow, and trims stat repetition', () => {
  const source = readFileSync(
    new URL('../../src/pages/GiftCards.vue', import.meta.url),
    'utf8',
  )
  assert.match(source, /BulkGiftCardDialog/)
  assert.match(source, /RecognizeBreakageDialog/)
  assert.match(source, /Bulk issue or import CSV/)
  assert.match(source, /Recognize breakage/)
  assert.match(source, /compactMaskedCode\(item\)/)
  assert.doesNotMatch(source, /font-mono/)
  assert.match(source, /Search gift cards/)
  assert.match(source, /pe-3/)
  assert.match(source, /Number\(item\.balance\) !== Number\(item\.initial_value\)/)
  assert.match(source, /mobileSubline\(item\)/)
  assert.match(source, /giftCardMobileSubline/)
  assert.doesNotMatch(source, /sortKey:\s*'created'/)
  assert.match(source, /:recipient-email-enabled="recipientEmailEnabled"/)
  assert.match(source, /:issued-email-enabled="issuedEmailEnabled"/)
  assert.match(source, /v-if="!isMobile"/)
  assert.match(source, /isMobile\.value/)
  assert.match(source, /Unredeemed balances/)
  assert.match(source, /In last 30 days/)
  assert.doesNotMatch(source, /Purchased in last 30 days/)
  assert.doesNotMatch(source, /Spent in last 30 days/)

  const customerSource = readFileSync(
    new URL('../../src/pages/CustomerDetail.vue', import.meta.url),
    'utf8',
  )
  assert.match(customerSource, /compactMaskedCode\(card\)/)

  const listTabsSource = readFileSync(
    new URL('../../src/components/ListTabs.vue', import.meta.url),
    'utf8',
  )
  assert.match(listTabsSource, /snap-x/)
  assert.match(listTabsSource, /v-scroll-fade/)
})

test('GiftCardRail gates Freeze and Deduct balance, uses Add balance and Status labels, avoids display-contents dividers, and supports part splitting', async () => {
  const { source, render } = compileTemplate('../../src/components/gift_cards/GiftCardRail.vue')
  assert.match(source, /canFreeze = computed\(\(\) => props\.card\.status === 'Active'\)/)
  assert.match(source, /canDeductBalance = computed\(\(\) => props\.card\.status === 'Active' && Number\(props\.card\.balance \|\| 0\) > 0\)/)
  assert.doesNotMatch(source, /Disable permanently/)
  assert.doesNotMatch(source, /Add credit/)
  assert.doesNotMatch(source, /Added \{0\} credit/)
  assert.match(source, /Added \{0\} to balance/)
  assert.match(source, /adjustMode === 'credit' \? __\('Add balance'\) : __\('Deduct balance'\)/)
  assert.doesNotMatch(source, /__\('Lifecycle'\)/)
  assert.doesNotMatch(source, /'contents'/)
  assert.match(source, /<template v-if="showActions">/)
  assert.match(source, /<template v-if="showDetails">/)
  assert.match(source, /sm:rtl:divide-x-reverse/)
  assert.doesNotMatch(source, /text-sm font-medium text-ink-gray-8.*Balance adjustment/)
  assert.match(source, /text-xs font-medium text-ink-gray-6/)

  function renderRail(card, canRecognizeBreakage, part = 'all') {
    const isDisabled = card.status === 'Disabled'
    const isFrozen = card.status === 'Frozen'
    const canFreeze = card.status === 'Active'
    const app = createBaseApp(render, {
      card,
      stacked: false,
      part,
      showActions: part === 'all' || part === 'actions',
      showDetails: part === 'all' || part === 'details',
      isDisabled,
      isFrozen,
      isExpired: card.status === 'Expired',
      canAdjustBalance: !isDisabled && card.status !== 'Expired',
      canDeductBalance: card.status === 'Active' && Number(card.balance || 0) > 0,
      canFreeze,
      canRecognizeBreakage,
      hasLifecycleAction: canRecognizeBreakage || isFrozen || canFreeze,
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
    })
    app.component('Button', {
      props: ['label'],
      render() { return Vue.h('button', this.label) },
    })
    app.component('RouterLink', {
      props: ['to'],
      render() { return Vue.h('a', { href: this.to }, this.$slots.default?.()) },
    })
    for (const name of [
      'Alert', 'Combobox', 'DatePicker', 'FormControl', 'RecognizeBreakageDialog', 'Textarea',
    ]) {
      app.component(name, { render: () => null })
    }
    return renderToString(app)
  }

  const disabledEligibleHtml = await renderRail(
    { name: 'GC-1', status: 'Disabled', balance: 120, currency: 'INR', reserved_amount: 0, breakage_journal_entry: null },
    true,
  )
  assert.match(disabledEligibleHtml, /Recognize breakage/)
  assert.doesNotMatch(disabledEligibleHtml, /Disable permanently/)

  const activeHtml = await renderRail(
    { name: 'GC-2', status: 'Active', balance: 120, available_balance: 120, currency: 'INR', reserved_amount: 0, breakage_journal_entry: null },
    false,
  )
  assert.doesNotMatch(activeHtml, /Recognize breakage/)
  assert.match(activeHtml, /Status/)
  assert.match(activeHtml, /Freeze gift card/)
  assert.match(activeHtml, /Add balance/)
  assert.match(activeHtml, /Deduct balance/)

  const scheduledHtml = await renderRail(
    { name: 'GC-3', status: 'Scheduled', balance: 120, available_balance: 120, currency: 'INR', reserved_amount: 0, breakage_journal_entry: null },
    false,
  )
  assert.doesNotMatch(scheduledHtml, /Freeze gift card/)
  assert.doesNotMatch(scheduledHtml, /Deduct balance/)
  assert.doesNotMatch(scheduledHtml, /Status/)
  assert.match(scheduledHtml, /Add balance/)

  const actionsOnlyHtml = await renderRail(
    { name: 'GC-4', status: 'Active', balance: 120, available_balance: 120, currency: 'INR', reserved_amount: 0, breakage_journal_entry: null },
    false,
    'actions',
  )
  assert.match(actionsOnlyHtml, /Add balance/)
  assert.match(actionsOnlyHtml, /Freeze gift card/)
  assert.doesNotMatch(actionsOnlyHtml, /Expiration date/)
})

test('GiftCardDetail places 4px bar above metadata, wraps signed amounts in ltr spans, and collapses mobile recipient card until expanded', async () => {
  const { source, render } = compileTemplate('../../src/pages/GiftCardDetail.vue')
  assert.doesNotMatch(source, /<Progress\b/)
  assert.match(source, /role="meter"/)
  assert.match(source, /h-1 w-full/)
  assert.equal((source.match(/<span dir="ltr" class="inline-block">\{\{ formatSignedAmount\(tx\) \}\}<\/span>/g) ?? []).length, 2)
  assert.match(source, /Disable permanently/)
  assert.match(source, /No comments yet\./)
  assert.match(source, /Try again/)
  assert.match(source, /v-scroll-fade/)
  assert.match(source, /sm:hidden/)

  const card = {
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
      {
        name: 'GCT-1',
        transaction_type: 'Issue',
        amount: 2500,
        balance_after: 2500,
        currency: 'INR',
        processed_at: '2026-12-24 10:00:00',
        reference_doctype: 'Sales Order',
        reference_name: 'ORD-100',
      },
    ],
  }

  function renderDetail({
    hasRail,
    balance = card.balance,
    recipientExpanded = false,
    resolvedDeliveryStatus = 'sent',
    editingRecipient = false,
    allowEditRecipient = false,
  }) {
    const activeCard = {
      ...card,
      balance,
      delivery_status: resolvedDeliveryStatus,
      notification_delivered_at:
        resolvedDeliveryStatus === 'resend_failed' ? '2026-12-24 10:05:00' : null,
    }
    const app = createBaseApp(render, {
      card: activeCard,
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
      resolvedDeliveryStatus,
      deliveryBadge:
        resolvedDeliveryStatus === 'resend_failed'
          ? { label: 'Resend failed', theme: 'red' }
          : resolvedDeliveryStatus === 'failed'
            ? { label: 'Delivery failed', theme: 'red' }
            : { label: 'Sent', theme: 'green' },
      quickResendTarget: 'recipient',
      mobileHeaderShowsEdit:
        resolvedDeliveryStatus === 'failed' && allowEditRecipient && !editingRecipient,
      recipientSummaryLine: 'Amina Gift · amina@example.com',
      recipientExpanded,
      transactions: activeCard.transactions,
      editingRecipient,
      recipientDraft: { name: '', email: '', message: '', sendOn: '' },
      recipientEmailError: '',
      updateAction: { loading: false },
      disableAction: { loading: false },
      disableDialogOpen: false,
      disableReason: '',
      recognizeBreakage: false,
      resendingTarget: null,
      loadFailure: { icon: '', title: '', description: '' },
      compactMaskedCode: () => '•••• 2W6M',
      balancePercent: (b, i) => Math.round((b / i) * 100),
      balanceBarWidthClass: () => 'w-[60%]',
      giftCardStatusKey: (s) => s.toLowerCase(),
      sourceLabel: (s) => s,
      transactionTypeLabel: (t) => t,
      canEditRecipient: () => allowEditRecipient,
      canResendToRecipient: () => true,
      canResendToCustomer: () => false,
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
    })
    app.component('AppPageHeader', { render() { return Vue.h('header', this.$slots.title?.()) } })
    app.component('GiftCardRail', {
      props: ['part'],
      render() { return Vue.h('div', { 'data-rail-part': this.part || 'all' }) },
    })
    app.component('RecordActivity', {
      props: ['emptyLabel'],
      render() { return Vue.h('section', { 'data-activity-empty': this.emptyLabel }) },
    })
    app.component('RouterLink', {
      props: ['to'],
      render() { return Vue.h('a', { href: this.to }, this.$slots.default?.()) },
    })
    app.component('Badge', {
      props: ['label'],
      render() { return Vue.h('span', { 'data-badge': this.label }, this.label) },
    })
    app.component('Button', {
      props: ['label'],
      render() { return Vue.h('button', this.label) },
    })
    for (const name of ['ScrollArea', 'PageBody']) {
      app.component(name, { render() { return Vue.h('div', this.$slots.default?.()) } })
    }
    for (const name of [
      'Alert', 'Breadcrumbs', 'Checkbox', 'DatePicker', 'Dialog',
      'Dropdown', 'EmptyState', 'FormControl', 'Skeleton', 'StatusBadge', 'Textarea',
    ]) {
      app.component(name, { render: () => null })
    }
    return renderToString(app)
  }

  const partialHtml = await renderDetail({ hasRail: false, balance: 1500, recipientExpanded: false })
  assert.match(partialHtml, /of INR 2500/)
  assert.match(partialHtml, /role="meter"/)
  assert.ok(
    partialHtml.indexOf('role="meter"') < partialHtml.indexOf('GC-2026-00002'),
    'Static balance bar must appear before the metadata line',
  )
  assert.match(partialHtml, /data-badge="Sent"/)
  assert.match(partialHtml, /Amina Gift · amina@example\.com/)
  assert.match(partialHtml, /<button[^>]*>Resend<\/button>/)
  assert.doesNotMatch(partialHtml, /Happy birthday!/)
  assert.match(partialHtml, /data-activity-empty="No comments yet\."/)
  assert.ok(
    partialHtml.indexOf('data-rail-part="actions"') < partialHtml.indexOf('Transactions'),
    'Mobile actions must appear before Transactions',
  )
  assert.ok(
    partialHtml.indexOf('Transactions') < partialHtml.indexOf('data-rail-part="details"'),
    'Mobile details must appear after Transactions',
  )

  const expandedMobileHtml = await renderDetail({ hasRail: false, balance: 1500, recipientExpanded: true })
  assert.match(expandedMobileHtml, /Happy birthday!/)
  assert.match(expandedMobileHtml, /Origin order/)
  assert.match(expandedMobileHtml, /href="\/orders\/ORD-100"/)

  const fullBalanceHtml = await renderDetail({ hasRail: true, balance: 2500 })
  assert.doesNotMatch(fullBalanceHtml, /of INR 2500/)
  assert.match(fullBalanceHtml, /Happy birthday!/)

  const failedHtml = await renderDetail({
    hasRail: true,
    balance: 2500,
    resolvedDeliveryStatus: 'failed',
    allowEditRecipient: true,
  })
  assert.match(failedHtml, /Delivery failed\. Edit the recipient email if needed, then resend\./)
  assert.match(failedHtml, /<button[^>]*>Edit recipient<\/button>/)
  assert.match(failedHtml, /<button[^>]*>Resend to recipient<\/button>/)

  const editingFailedHtml = await renderDetail({
    hasRail: true,
    balance: 2500,
    resolvedDeliveryStatus: 'failed',
    allowEditRecipient: true,
    editingRecipient: true,
  })
  assert.doesNotMatch(editingFailedHtml, /<button[^>]*>Resend to recipient<\/button>/)

  const mobileEditableFailCollapsed = await renderDetail({
    hasRail: false,
    balance: 2500,
    resolvedDeliveryStatus: 'failed',
    allowEditRecipient: true,
    recipientExpanded: false,
  })
  assert.match(mobileEditableFailCollapsed, /data-badge="Delivery failed"/)
  assert.match(mobileEditableFailCollapsed, /<button[^>]*>Edit recipient<\/button>/)
  assert.doesNotMatch(mobileEditableFailCollapsed, /<button[^>]*>Resend<\/button>/)

  const mobileLockedFailCollapsed = await renderDetail({
    hasRail: false,
    balance: 2500,
    resolvedDeliveryStatus: 'resend_failed',
    allowEditRecipient: false,
    recipientExpanded: true,
  })
  assert.match(mobileLockedFailCollapsed, /data-badge="Resend failed"/)
  assert.match(mobileLockedFailCollapsed, /Sent Dec 24, 10:00 AM\. Latest resend failed\. Use Resend to try again\./)
  assert.match(mobileLockedFailCollapsed, /<button[^>]*>Resend<\/button>/)
  assert.doesNotMatch(mobileLockedFailCollapsed, /<button[^>]*>Edit recipient<\/button>/)
})

test('BulkGiftCardDialog preserves pending batch state across close and reopen, tucks optional fields, and uses concise copy', async () => {
  const { source, render } = compileTemplate('../../src/components/BulkGiftCardDialog.vue')
  assert.match(source, /import \{ errorMessage \} from '\.\.\/data\/errors'/)
  assert.match(source, /createBulkBatchState\(\)/)
  assert.match(source, /pendingBatch\.hasPending\(\)/)
  assert.match(source, /pendingBatch\.shouldResumePolling\(\)/)
  assert.match(source, /Reconnect to batch/)
  assert.match(source, /isExpiredBulkJobError/)
  assert.match(source, /jobRequest\.submit\(\{ job_token: jobToken \}\)/)
  assert.match(source, /Batch status expired/)
  assert.match(source, /We can no longer show this batch\\'s progress\. Created cards remain in your gift card list\./)
  assert.match(source, /the codes are deleted and cannot be retrieved again\./)
  assert.match(source, /Discard and start new/)
  assert.match(source, /requestStartAnotherBatch/)
  assert.match(source, /activeJobToken/)
  assert.match(source, /bulkProgressPercent/)
  assert.match(source, /Could not complete bulk job/)
  assert.match(source, /Importing gift cards in the background/)
  assert.match(source, /Bulk issue gift cards/)
  assert.match(source, /Record in accounts/)
  assert.match(source, /Posts one journal entry for the batch total\./)
  assert.match(source, /Max \{0\} per batch\./)
  assert.match(source, /Defaults to store expiration policy\./)
  assert.doesNotMatch(source, /store expiry policy/)
  assert.match(source, /grid-cols-\[minmax\(0,1fr\)_6\.5rem\]/)
  assert.match(source, /sm:grid-cols-\[minmax\(0,1fr\)_minmax\(0,1fr\)_7\.5rem\]/)
  assert.match(source, /postGl: Boolean\(settingsRequest\.data\?\.post_gl_on_manual_issue \?\? true\)/)

  function renderBulk(overrides = {}) {
    const app = createBaseApp(render, {
      open: true,
      dialogTitle: 'Bulk issue gift cards',
      bulkAction: { loading: false },
      isBusy: false,
      polling: false,
      result: null,
      progressPercent: null,
      pollDisconnectError: '',
      activeJobToken: null,
      jobFailedError: '',
      jobExpired: false,
      hasUndownloadedCsv: false,
      confirmingDiscardCsv: false,
      downloadConsumed: false,
      downloadAction: { loading: false },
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
      compactMaskedCode: (c) => `•••• ${c.last_characters}`,
      moneyIn: (a, c) => `${c} ${a}`,
      erpnextLink: (dt, n) => `/app/${dt}/${n}`,
      giftCardRoute: (n) => `/gift-cards/${n}`,
      handleSubmit: () => {},
      reconnectToBatch: () => {},
      requestStartAnotherBatch: () => {},
      resetAll: () => {},
      downloadGeneratedCsv: () => {},
      downloadSampleCsv: () => {},
      onCsvFilePicked: () => {},
      clearCsvFile: () => {},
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

  const defaultFormHtml = await renderBulk()
  assert.match(defaultFormHtml, /Expiration date/)
  assert.doesNotMatch(defaultFormHtml, /Expiration date \(optional\)/)

  const disconnectedHtml = await renderBulk({
    pollDisconnectError: 'Network timed out',
    activeJobToken: 'tok-123',
  })
  assert.match(disconnectedHtml, /Reconnect to batch/)
  assert.doesNotMatch(disconnectedHtml, /Start another batch/)

  const expiredHtml = await renderBulk({
    jobExpired: true,
    pollDisconnectError: '',
    activeJobToken: null,
  })
  assert.match(expiredHtml, /Batch status expired/)
  assert.match(expiredHtml, /Start another batch/)
  assert.doesNotMatch(expiredHtml, /Reconnect to batch/)

  const discardGuardHtml = await renderBulk({
    result: {
      status: 'completed',
      mode: 'generate',
      created_count: 10,
      total_amount: 5000,
      currency: 'INR',
      download_token: 'dl-123',
    },
    hasUndownloadedCsv: true,
    confirmingDiscardCsv: true,
    downloadConsumed: false,
  })
  assert.match(
    discardGuardHtml,
    /You haven&#39;t downloaded the one-time CSV of codes yet\. Starting another batch clears access to it\./,
  )
  assert.match(discardGuardHtml, /Download CSV/)
  assert.match(discardGuardHtml, /Discard and start new/)

  const downloadedBatchHtml = await renderBulk({
    result: {
      status: 'completed',
      mode: 'generate',
      created_count: 10,
      total_amount: 5000,
      currency: 'INR',
      download_token: 'dl-123',
    },
    hasUndownloadedCsv: false,
    confirmingDiscardCsv: false,
    downloadConsumed: true,
  })
  assert.doesNotMatch(downloadedBatchHtml, /Discard and start new/)
  assert.match(downloadedBatchHtml, /CSV downloaded and cleared/)

  const pollingUnknownTotalHtml = await renderBulk({
    polling: true,
    result: { mode: 'generate', total: 0, processed: 0 },
    progressPercent: null,
  })
  assert.doesNotMatch(pollingUnknownTotalHtml, /data-progress/)
  assert.match(pollingUnknownTotalHtml, /Close/)

  const pollingKnownTotalHtml = await renderBulk({
    polling: true,
    result: { mode: 'generate', total: 100, processed: 40 },
    progressPercent: 40,
  })
  assert.match(pollingKnownTotalHtml, /data-progress="40"/)

  const indexHtml = readFileSync(new URL('../../index.html', import.meta.url), 'utf8')
  assert.match(indexHtml, /viewport-fit=cover/)
})

test('Revenue page renders Gift cards ReportStats section when gift_cards data is present', async () => {
  const { render } = compileTemplate('../../src/pages/analytics/Revenue.vue')
  const giftCards = {
    sold: 2500,
    manually_issued: 500,
    redeemed: 1200,
    outstanding_liability: 1800,
    recognized_breakage: 100,
  }
  const app = createBaseApp(render, {
    ia: { density: 44 },
    range: 'Last 12 months',
    compare: true,
    stats: [],
    months: [],
    rows: [],
    discounts: { given: 0, orders: 0, top: [] },
    giftCards,
    giftCardStats: [
      { key: 'sold', label: 'Sold', value: 'INR 2500' },
      { key: 'manually_issued', label: 'Manually issued', value: 'INR 500' },
      { key: 'redeemed', label: 'Redeemed', value: 'INR 1200' },
      { key: 'outstanding_liability', label: 'Outstanding liability', value: 'INR 1800', note: 'Current balance' },
      { key: 'recognized_breakage', label: 'Recognized breakage', value: 'INR 100' },
    ],
    reportRequest: { loading: false, error: null, data: { months: [], gift_cards: giftCards } },
    hasValues: () => false,
    reportParams: () => ({ months: 12 }),
    period: null,
    ordersLink: '/orders',
    hasMonthlyActivity: false,
    money: (v) => `INR ${v}`,
    compactMoney: (v) => `INR ${v}`,
    noRevenueState: { icon: 'lucide-chart-line', title: 'No revenue in this period', description: 'Try a wider date range.' },
  })
  app.component('ReportStats', {
    props: ['stats'],
    render() {
      return Vue.h(
        'div',
        { 'data-report-stats': '' },
        (this.stats ?? []).map((s) => Vue.h('span', `${s.label}:${s.value}`)),
      )
    },
  })
  for (const name of ['ReportHeader', 'PageBody', 'ScrollArea', 'List', 'ListHeader', 'ListRow', 'ListCell', 'ListSkeleton', 'EmptyState']) {
    app.component(name, { render() { return Vue.h('div', this.$slots.default?.()) } })
  }
  for (const name of ['Button', 'RouterLink', 'ListHeaderCell', 'ListRows', 'AreaChart', 'BarChart', 'Skeleton']) {
    app.component(name, { render: () => null })
  }

  const html = await renderToString(app)
  assert.match(html, /Gift cards/)
  assert.match(html, /Sold:INR 2500/)
  assert.match(html, /Manually issued:INR 500/)
  assert.match(html, /Redeemed:INR 1200/)
  assert.match(html, /Outstanding liability:INR 1800/)
  assert.match(html, /Recognized breakage:INR 100/)
})
