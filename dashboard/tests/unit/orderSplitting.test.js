import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import * as Vue from 'vue'
import { findNode, loadComponent, mount } from '../helpers/mountVue.js'
import {
  PACKAGE_STATUS,
  hasSplittableLines,
  packageStatusMeta,
  sumLinesUnits,
  unitsLabel,
  whenTime,
} from '../../src/components/order/fulfilmentView.js'
import { usePackageSplit } from '../../src/components/order/usePackageSplit.js'
import { webUrl } from '../../src/utils/webUrl.js'

const __ = (text, args = []) =>
  String(text).replace(/\{(\d+)\}/g, (_, index) => (args[Number(index)] ?? `{${index}}`))

const ButtonStub = {
  props: ['label', 'disabled', 'loading', 'variant', 'icon', 'iconLeft', 'iconRight', 'theme', 'size'],
  render() {
    return Vue.h(
      'button',
      {
        disabled: this.disabled,
        label: this.label,
        variant: this.variant,
        onClick: this.$attrs.onClick,
      },
      this.label,
    )
  },
}

const CheckboxStub = {
  props: ['modelValue', 'ariaLabel'],
  emits: ['update:modelValue'],
  render() {
    return Vue.h('checkbox', {
      checked: this.modelValue,
      'aria-label': this.ariaLabel,
      onToggle: () => this.$emit('update:modelValue', !this.modelValue),
    })
  },
}

const BadgeStub = {
  props: ['label', 'theme'],
  render() {
    return Vue.h('badge', { label: this.label, theme: this.theme }, this.label)
  },
}

const DropdownStub = {
  props: ['options'],
  render() {
    return Vue.h('dropdown', { options: this.options }, this.$slots.default?.())
  },
}

const TooltipStub = {
  render() {
    return Vue.h('tooltip', {}, this.$slots.default?.())
  },
}

const RowStub = {
  props: ['item', 'qty', 'selectable', 'picked', 'showDiscounts', 'currency'],
  emits: ['toggle', 'step'],
  render() {
    return Vue.h('item-row', {
      itemCode: this.item?.item_code,
      qty: this.qty,
      selectable: this.selectable,
      picked: this.picked,
      onToggle: () => this.$emit('toggle'),
      onStep: (delta) => this.$emit('step', delta),
    })
  },
}

const testVue = {
  ...Vue,
  TransitionGroup: {
    render() {
      return Vue.h('ul', {}, this.$slots.default?.())
    },
  },
}

const textOf = (node) =>
  (node.text || '') + (node.children ?? []).map(textOf).join('')

const collect = (root, predicate, out = []) => {
  if (predicate(root)) out.push(root)
  for (const child of root.children ?? []) collect(child, predicate, out)
  return out
}

const findButton = (root, label) =>
  findNode(root, (node) => node.type === 'button' && node.props.label === label)

const itemsByDetail = {
  'line-1': { item_code: 'TEE', title: 'Cotton Tee', qty: 2, rate: 500, amount: 1000 },
  'line-2': { item_code: 'CAP', title: 'Canvas Cap', qty: 3, rate: 300, amount: 900 },
}

const SplitSelectCheckbox = loadComponent('components/order/SplitSelectCheckbox', {
  Vue: testVue,
  Checkbox: CheckboxStub,
  __: __,
})

const SplitFooter = loadComponent('components/order/SplitFooter', {
  Vue: testVue,
  Button: ButtonStub,
  __: __,
  unitsLabel,
})

const PackageActionFooter = loadComponent('components/order/PackageActionFooter', {
  Vue: testVue,
  Button: ButtonStub,
})

function mountToShip(lines, extra = {}) {
  const events = []
  const Card = loadComponent('components/order/UnfulfilledCard', {
    Vue: testVue,
    usePageQuery: () => Vue.ref(false),
    Button: ButtonStub,
    Dropdown: DropdownStub,
    FulfilmentItemRow: RowStub,
    PackageActionFooter,
    SplitFooter,
    SplitSelectCheckbox,
    usePackageSplit,
    __: __,
    hasSplittableLines,
    sumLinesUnits,
    unitsLabel,
  })
  const view = mount({
    render: () =>
      Vue.h(Card, {
        lines,
        itemsByDetail,
        packages: extra.packages ?? [],
        isStorePickup: extra.isStorePickup ?? false,
        canAct: extra.canAct ?? true,
        confirmationPending: extra.confirmationPending ?? false,
        busyAction: extra.busyAction ?? null,
        onMarkProcessing: (payload) => events.push(['mark-processing', payload]),
        onFulfilNow: (payload) => events.push(['fulfil-now', payload]),
        onAddToPackage: (payload) => events.push(['add-to-package', payload]),
      }),
  })
  return { ...view, events }
}

function mountPackage(pkg, extra = {}) {
  const events = []
  const Card = loadComponent('components/order/PackageCard', {
    Vue: testVue,
    usePageQuery: () => Vue.ref(false),
    useClipboard: () => ({ copy: async () => {} }),
    Badge: BadgeStub,
    Button: ButtonStub,
    Dropdown: DropdownStub,
    Tooltip: TooltipStub,
    toast: { success: () => {} },
    erpnextLink: () => '',
    FulfilmentItemRow: RowStub,
    PackageActionFooter,
    SplitFooter,
    SplitSelectCheckbox,
    usePackageSplit,
    __: __,
    PACKAGE_STATUS,
    hasSplittableLines,
    packageStatusMeta,
    sumLinesUnits,
    unitsLabel,
    webUrl,
    whenTime,
  })
  const view = mount({
    render: () =>
      Vue.h(Card, {
        pkg,
        isStorePickup: extra.isStorePickup ?? false,
        itemsByDetail,
        busyAction: extra.busyAction ?? null,
        onMarkFulfilled: (id) => events.push(['mark-fulfilled', id]),
        onDeliver: (id) => events.push(['deliver', id]),
        onTracking: (id) => events.push(['tracking', id]),
        onSplitPackage: (payload) => events.push(['split-package', payload]),
        onRemoveFromPackage: (payload) => events.push(['remove-from-package', payload]),
      }),
  })
  return { ...view, events }
}

test('To ship card hides checkboxes until Split into packages is clicked and emits partial picks', async () => {
  const view = mountToShip([
    { so_detail: 'line-1', item_code: 'TEE', qty: 2 },
    { so_detail: 'line-2', item_code: 'CAP', qty: 3 },
  ])
  assert.match(textOf(view.root), /To ship/)
  assert.ok(findButton(view.root, 'Start packing'))
  assert.ok(findButton(view.root, 'Mark as shipped'))
  assert.ok(findButton(view.root, 'Split into packages'))
  assert.equal(collect(view.root, (node) => node.type === 'item-row' && node.props.selectable).length, 0)

  findButton(view.root, 'Split into packages').props.onClick()
  await Vue.nextTick()

  const rows = collect(view.root, (node) => node.type === 'item-row')
  assert.equal(rows.every((row) => row.props.selectable), true)
  assert.equal(findButton(view.root, 'Pack selected').props.disabled, true)
  assert.equal(findButton(view.root, 'Ship selected').props.disabled, true)

  rows[0].props.onStep(1)
  await Vue.nextTick()
  assert.equal(findButton(view.root, 'Pack selected').props.disabled, false)
  assert.match(textOf(view.root), /Packs into a new package\. 4 units stay in To ship\./)

  findButton(view.root, 'Pack selected').props.onClick()
  assert.deepEqual(view.events, [['mark-processing', [{ so_detail: 'line-1', qty: 1 }]]])

  findButton(view.root, 'Cancel').props.onClick()
  await Vue.nextTick()
  assert.equal(collect(view.root, (node) => node.type === 'item-row' && node.props.selectable).length, 0)
  view.unmount()
})

test('single-unit To ship card omits Split into packages and starts packing directly', () => {
  const view = mountToShip([{ so_detail: 'line-1', item_code: 'TEE', qty: 1 }])
  assert.equal(findButton(view.root, 'Split into packages'), undefined)
  findButton(view.root, 'Start packing').props.onClick()
  assert.deepEqual(view.events, [['mark-processing', null]])
  view.unmount()
})

test('Packing package card supports mid-pack split, label warning, and remove to To ship', async () => {
  const view = mountPackage({
    id: 'DN-001',
    no: 1,
    status: 'in_progress',
    held: null,
    label_printed_at: '2026-12-12 10:00:00',
    created_at: '2026-12-12 09:30:00',
    lines: [
      { so_detail: 'line-1', item_code: 'TEE', qty: 2 },
      { so_detail: 'line-2', item_code: 'CAP', qty: 3 },
    ],
  })

  assert.match(textOf(view.root), /Packing/)
  assert.match(textOf(view.root), /Label printed/)
  assert.ok(findButton(view.root, 'Reprint shipping label'))
  assert.ok(findButton(view.root, 'Ship package 1'))
  assert.ok(findButton(view.root, 'Split package'))

  findButton(view.root, 'Split package').props.onClick()
  await Vue.nextTick()
  assert.match(textOf(view.root), /A shipping label was already printed for this package/)
  assert.equal(findButton(view.root, 'Move to new package').props.disabled, true)
  assert.equal(findButton(view.root, 'Remove from package').props.disabled, true)

  const rows = collect(view.root, (node) => node.type === 'item-row')
  rows[0].props.onToggle()
  await Vue.nextTick()
  assert.equal(findButton(view.root, 'Move to new package').props.disabled, false)
  assert.equal(findButton(view.root, 'Remove from package').props.disabled, false)

  findButton(view.root, 'Move to new package').props.onClick()
  assert.deepEqual(view.events[0], [
    'split-package',
    { deliveryNote: 'DN-001', items: [{ so_detail: 'line-1', qty: 2 }] },
  ])

  rows[1].props.onToggle()
  await Vue.nextTick()
  assert.equal(findButton(view.root, 'Move to new package').props.disabled, true)
  assert.ok(findButton(view.root, 'Unpack package'))
  findButton(view.root, 'Unpack package').props.onClick()
  assert.deepEqual(view.events[1], [
    'remove-from-package',
    {
      deliveryNote: 'DN-001',
      items: [
        { so_detail: 'line-1', qty: 2 },
        { so_detail: 'line-2', qty: 3 },
      ],
    },
  ])
  view.unmount()
})

test('Shipped package without tracking keeps Mark as delivered visible beside Add tracking', () => {
  const view = mountPackage({
    id: 'DN-002',
    no: 1,
    status: 'fulfilled',
    held: null,
    tracking: null,
    fulfilled_at: '2026-12-12 11:00:00',
    lines: [{ so_detail: 'line-1', item_code: 'TEE', qty: 1 }],
  })
  assert.match(textOf(view.root), /Shipped/)
  assert.ok(findButton(view.root, 'Add tracking'))
  assert.ok(findButton(view.root, 'Mark as delivered'))
  findButton(view.root, 'Mark as delivered').props.onClick()
  assert.deepEqual(view.events, [['deliver', 'DN-002']])
  view.unmount()
})

test('a pickup order asks for ready and picked up, never a label, courier, or tracking', () => {
  const pkg = {
    id: 'DN-002',
    no: 1,
    held: null,
    tracking: null,
    lines: [{ so_detail: 'line-1', item_code: 'TEE', qty: 1 }],
  }
  const packing = mountPackage({ ...pkg, status: 'in_progress' }, { isStorePickup: true })
  assert.ok(findButton(packing.root, 'Mark as ready for pickup'))
  assert.doesNotMatch(textOf(packing.root), /label|tracking|ship/i)
  packing.unmount()

  const ready = mountPackage({ ...pkg, status: 'fulfilled' }, { isStorePickup: true })
  assert.match(textOf(ready.root), /Ready for pickup/)
  assert.doesNotMatch(textOf(ready.root), /label|tracking|ship|deliver/i)
  findButton(ready.root, 'Mark as picked up').props.onClick()
  assert.deepEqual(ready.events, [['deliver', 'DN-002']])
  ready.unmount()

  const toPrepare = mountToShip(pkg.lines, { isStorePickup: true })
  assert.match(textOf(toPrepare.root), /To prepare/)
  assert.ok(findButton(toPrepare.root, 'Mark as ready for pickup'))
  assert.doesNotMatch(textOf(toPrepare.root), /ship/i)
  toPrepare.unmount()
})

test('FulfilmentItemRow exposes quantity stepper as soon as selectable on multi-unit rows', () => {
  const Row = loadComponent('components/order/FulfilmentItemRow', {
    Vue: testVue,
    useResizeObserver: () => {},
    Button: ButtonStub,
    Checkbox: CheckboxStub,
    Thumb: { render: () => Vue.h('thumb') },
    discountMoney: (v) => String(v),
    moneyIn: (v) => String(v),
    __: __,
  })
  const view = mount({
    render: () =>
      Vue.h(Row, {
        item: itemsByDetail['line-2'],
        qty: 3,
        selectable: true,
        picked: 0,
      }),
  })
  assert.match(textOf(view.root), /0 of 3/)
  assert.equal(findButton(view.root, 'One fewer').props.disabled, true)
  assert.equal(findButton(view.root, 'One more').props.disabled, false)
  view.unmount()
})

test('OrderActivityFeed registers every timeline icon emitted by admin order APIs', () => {
  const feed = readFileSync(new URL('../../src/components/order/OrderActivityFeed.vue', import.meta.url), 'utf8')
  const backendFiles = [
    new URL('../../../commera/api/admin/fulfilment.py', import.meta.url),
    new URL('../../../commera/api/admin/orders.py', import.meta.url),
    new URL('../../../commera/orders/fulfilment_actions.py', import.meta.url),
    new URL('../../../commera/orders/invoicing.py', import.meta.url),
    new URL('../../../commera/orders/packages.py', import.meta.url),
  ]
  const icons = new Set()
  for (const file of backendFiles) {
    for (const match of readFileSync(file, 'utf8').matchAll(/lucide-[a-z0-9-]+/g)) icons.add(match[0])
  }
  assert.ok(icons.has('lucide-banknote'))
  assert.ok(icons.has('lucide-package-minus'))
  for (const icon of icons) {
    assert.ok(feed.includes(`'${icon}'`), `missing ${icon} in OrderActivityFeed.vue`)
  }
})

test('PackageCard targets exact dn_detail when two rows share an order line', async () => {
  const view = mountPackage({
    id: 'DN-003',
    no: 1,
    status: 'in_progress',
    held: null,
    created_at: '2026-12-12 09:30:00',
    lines: [
      { dn_detail: 'dni-1', so_detail: 'line-1', item_code: 'TEE', qty: 1 },
      { dn_detail: 'dni-2', so_detail: 'line-1', item_code: 'TEE', qty: 2 },
    ],
  })

  findButton(view.root, 'Split package').props.onClick()
  await Vue.nextTick()

  // Select all selects both rows (total 3 units, not 2).
  findNode(view.root, (node) => node.type === 'checkbox').props.onToggle()
  await Vue.nextTick()
  assert.equal(findButton(view.root, 'Move to new package').props.disabled, true)
  findButton(view.root, 'Unpack package').props.onClick()
  assert.deepEqual(view.events[0], [
    'remove-from-package',
    {
      deliveryNote: 'DN-003',
      items: [
        { dn_detail: 'dni-1', so_detail: 'line-1', qty: 1 },
        { dn_detail: 'dni-2', so_detail: 'line-1', qty: 2 },
      ],
    },
  ])

  // Clear selection, then pick only the second row.
  findNode(view.root, (node) => node.type === 'button' && textOf(node).trim() === 'Clear').props.onClick()
  await Vue.nextTick()
  const rows = collect(view.root, (node) => node.type === 'item-row')
  rows[1].props.onToggle()
  await Vue.nextTick()
  assert.equal(rows[0].props.picked, 0)
  assert.equal(rows[1].props.picked, 2)
  findButton(view.root, 'Move to new package').props.onClick()
  assert.deepEqual(view.events[1], [
    'split-package',
    { deliveryNote: 'DN-003', items: [{ dn_detail: 'dni-2', so_detail: 'line-1', qty: 2 }] },
  ])
  view.unmount()
})

test('PackageCard preserves in-progress split selection across an unchanged order reload', async () => {
  const pkgRef = Vue.ref({
    id: 'DN-004',
    no: 1,
    status: 'in_progress',
    held: null,
    created_at: '2026-12-12 09:30:00',
    lines: [
      { dn_detail: 'dni-1', so_detail: 'line-1', item_code: 'TEE', qty: 2 },
      { dn_detail: 'dni-2', so_detail: 'line-2', item_code: 'CAP', qty: 3 },
    ],
  })
  const Card = loadComponent('components/order/PackageCard', {
    Vue: testVue,
    usePageQuery: () => Vue.ref(false),
    useClipboard: () => ({ copy: async () => {} }),
    Badge: BadgeStub,
    Button: ButtonStub,
    Dropdown: DropdownStub,
    Tooltip: TooltipStub,
    toast: { success: () => {} },
    erpnextLink: () => '',
    FulfilmentItemRow: RowStub,
    PackageActionFooter,
    SplitFooter,
    SplitSelectCheckbox,
    usePackageSplit,
    __: __,
    PACKAGE_STATUS,
    hasSplittableLines,
    packageStatusMeta,
    sumLinesUnits,
    unitsLabel,
    webUrl,
    whenTime,
  })
  const view = mount({ render: () => Vue.h(Card, { pkg: pkgRef.value, itemsByDetail }) })

  findButton(view.root, 'Split package').props.onClick()
  await Vue.nextTick()
  collect(view.root, (node) => node.type === 'item-row')[0].props.onStep(1)
  await Vue.nextTick()
  assert.equal(collect(view.root, (node) => node.type === 'item-row')[0].props.picked, 1)

  // Simulate reloading the order with fresh object/array identities while this package is unchanged.
  pkgRef.value = {
    ...pkgRef.value,
    lines: pkgRef.value.lines.map((line) => ({ ...line })),
  }
  await Vue.nextTick()
  const rowsAfterReload = collect(view.root, (node) => node.type === 'item-row')
  assert.equal(rowsAfterReload[0].props.selectable, true)
  assert.equal(rowsAfterReload[0].props.picked, 1)

  // Changing the package lines resets split mode.
  pkgRef.value = {
    ...pkgRef.value,
    lines: [{ dn_detail: 'dni-1', so_detail: 'line-1', item_code: 'TEE', qty: 2 }],
  }
  await Vue.nextTick()
  assert.equal(collect(view.root, (node) => node.type === 'item-row')[0].props.selectable, false)
  view.unmount()
})

test('UnfulfilledCard flags packages with printed labels in the Add to package menu', () => {
  const view = mountToShip([{ so_detail: 'line-1', item_code: 'TEE', qty: 2 }], {
    packages: [
      { id: 'DN-1', no: 1, status: 'in_progress', held: null, label_printed_at: '2026-12-12 10:00:00' },
      { id: 'DN-2', no: 2, status: 'in_progress', held: null, label_printed_at: null },
    ],
  })
  const dropdown = findNode(view.root, (node) => node.type === 'dropdown')
  const labels = dropdown.props.options.map((opt) => opt.label)
  assert.ok(labels.includes('Add to Package 1 · reprint label'))
  assert.ok(labels.includes('Add to Package 2'))
  view.unmount()
})

test('LabelDialog passes package revision and closes the popup without printing when rejected', () => {
  const opened = []
  const prevWindow = globalThis.window
  globalThis.window = {
    open() {
      const win = {
        opener: {},
        closed: false,
        written: '',
        location: { replace: () => {} },
        document: { open() {}, write(html) { win.written += html }, close() {} },
        close() { win.closed = true },
      }
      opened.push(win)
      return win
    },
  }
  try {
    const DialogStub = {
      props: ['open', 'title'],
      render() {
        return Vue.h('dialog', {}, [this.$slots.default?.(), this.$slots.actions?.()])
      },
    }
    const TabButtonsStub = { render: () => Vue.h('tabs') }
    const events = []
    const LabelDialog = loadComponent('components/order/LabelDialog', {
      Vue: testVue,
      code128: () => ({ bars: [], width: 10 }),
      Button: ButtonStub,
      Dialog: DialogStub,
      TabButtons: TabButtonsStub,
      moneyIn: (v) => String(v),
      __: __,
      packageCodAmount: () => ({ amount: 0, split: false }),
      shortOrderName: (v) => v,
      sumLinesUnits,
      unitsLabel,
      webUrl,
    })
    const view = mount({
      render: () =>
        Vue.h(LabelDialog, {
          open: true,
          order: { name: 'ORD-001', customer: 'Test', is_cod: false },
          pkg: {
            id: 'DN-1',
            no: 1,
            status: 'in_progress',
            revision: 'rev-abc123',
            lines: [{ dn_detail: 'dni-1', so_detail: 'line-1', item_code: 'TEE', qty: 3 }],
          },
          onPrinted: (payload) => events.push(payload),
        }),
    })

    assert.match(
      textOf(view.root),
      /No tracking ID yet\. This label prints the order number as text, with no scannable barcode\./,
    )
    assert.doesNotMatch(textOf(view.root), /Summary preview only/)
    findButton(view.root, 'Print label').props.onClick()
    assert.equal(events.length, 1)
    assert.equal(events[0].revision, 'rev-abc123')
    events[0].complete(false)
    assert.equal(opened[0].closed, true)
    assert.equal(opened[0].written, '')

    assert.match(
      textOf(view.root),
      /No tracking ID yet\. This label prints the order number as text, with no scannable barcode\./,
    )
    assert.doesNotMatch(textOf(view.root), /Summary preview only/)
    findButton(view.root, 'Print label').props.onClick()
    events[1].complete(true)
    assert.equal(opened[1].closed, false)
    assert.match(opened[1].written, /3 units/)
    view.unmount()
  } finally {
    globalThis.window = prevWindow
  }
})

function printCarrierLabel(labelUrl) {
  const visited = []
  const popup = { opener: {}, written: '', location: { replace: (url) => visited.push(url) }, close() {} }
  popup.document = { open() {}, write(html) { popup.written += html }, close() {} }
  const previousWindow = globalThis.window
  globalThis.window = { open: () => popup }
  try {
    const LabelDialog = loadComponent('components/order/LabelDialog', {
      Vue: testVue,
      code128: () => ({ bars: [], width: 10 }),
      Button: ButtonStub,
      Dialog: { render() { return Vue.h('dialog', {}, [this.$slots.default?.(), this.$slots.actions?.()]) } },
      TabButtons: { render: () => Vue.h('tabs') },
      moneyIn: String,
      __: __,
      packageCodAmount: () => ({ amount: 0, split: false }),
      shortOrderName: (name) => name,
      sumLinesUnits,
      unitsLabel,
      webUrl,
    })
    const pkg = { id: 'DN-3', no: 1, status: 'fulfilled', label_url: labelUrl, lines: [] }
    const order = { name: 'ORD-003', customer: 'Test', is_cod: false }
    const view = mount({
      render: () => Vue.h(LabelDialog, { open: true, order, pkg, onPrinted: (payload) => payload.complete(true) }),
    })
    const button = findButton(view.root, 'Open carrier label') ?? findButton(view.root, 'Print label')
    button.props.onClick()
    view.unmount()
  } finally {
    globalThis.window = previousWindow
  }
  return { visited, written: popup.written }
}

test('LabelDialog opens a carrier label only at a web address, and prints its own label otherwise', () => {
  const url = 'https://carrier.example/label.pdf'
  assert.deepEqual(printCarrierLabel(url), { visited: [url], written: '' })

  const printed = printCarrierLabel('javascript:alert(1)')
  assert.deepEqual(printed.visited, [])
  assert.match(printed.written, /ORD-003/)
})

test('PackageCard links to tracking only at a web address', () => {
  const findLink = (url) => {
    const view = mountPackage({
      id: 'DN-7', no: 1, status: 'fulfilled', held: null, lines: [],
      tracking: { courier: 'Courier', number: 'AWB-1', url },
    })
    const [link] = collect(view.root, (node) => node.type === 'a')
    view.unmount()
    return link?.props.href
  }

  assert.equal(findLink('https://carrier.example/AWB-1'), 'https://carrier.example/AWB-1')
  assert.equal(findLink('javascript:alert(1)'), undefined)
})

test('PackageCard disables Move to new package when fractional rows are all selected in reverse order', async () => {
  const view = mountPackage({
    id: 'DN-005',
    no: 1,
    status: 'in_progress',
    held: null,
    created_at: '2026-12-12 09:30:00',
    lines: [
      { dn_detail: 'dni-a', so_detail: 'line-1', item_code: 'TEE', qty: 2 },
      { dn_detail: 'dni-b', so_detail: 'line-2', item_code: 'CAP', qty: 0.2 },
      { dn_detail: 'dni-c', so_detail: 'line-2', item_code: 'CAP', qty: 0.1 },
    ],
  })

  findButton(view.root, 'Split package').props.onClick()
  await Vue.nextTick()

  const rows = collect(view.root, (node) => node.type === 'item-row')
  rows[2].props.onToggle()
  rows[1].props.onToggle()
  rows[0].props.onToggle()
  await Vue.nextTick()

  assert.equal(findButton(view.root, 'Move to new package').props.disabled, true)
  assert.ok(findButton(view.root, 'Unpack package'))
  assert.equal(findButton(view.root, 'Unpack package').props.disabled, false)
  view.unmount()
})

test('both To ship and Packing cards allow splitting two fractional lines totaling 1', async () => {
  const toShip = mountToShip([
    { so_detail: 'line-1', item_code: 'TEE', qty: 0.6 },
    { so_detail: 'line-2', item_code: 'CAP', qty: 0.4 },
  ])
  assert.ok(findButton(toShip.root, 'Split into packages'))
  findButton(toShip.root, 'Split into packages').props.onClick()
  await Vue.nextTick()
  const shipRows = collect(toShip.root, (node) => node.type === 'item-row')
  shipRows[0].props.onToggle()
  await Vue.nextTick()
  assert.equal(findButton(toShip.root, 'Pack selected').props.disabled, false)
  findButton(toShip.root, 'Pack selected').props.onClick()
  assert.deepEqual(toShip.events, [['mark-processing', [{ so_detail: 'line-1', qty: 0.6 }]]])
  toShip.unmount()

  const pkg = mountPackage({
    id: 'DN-006',
    no: 1,
    status: 'in_progress',
    held: null,
    created_at: '2026-12-12 09:30:00',
    lines: [
      { dn_detail: 'dni-1', so_detail: 'line-1', item_code: 'TEE', qty: 0.6 },
      { dn_detail: 'dni-2', so_detail: 'line-2', item_code: 'CAP', qty: 0.4 },
    ],
  })
  assert.ok(findButton(pkg.root, 'Split package'))
  findButton(pkg.root, 'Split package').props.onClick()
  await Vue.nextTick()
  const pkgRows = collect(pkg.root, (node) => node.type === 'item-row')
  pkgRows[0].props.onToggle()
  await Vue.nextTick()
  assert.equal(findButton(pkg.root, 'Move to new package').props.disabled, false)
  findButton(pkg.root, 'Move to new package').props.onClick()
  assert.deepEqual(pkg.events, [
    ['split-package', { deliveryNote: 'DN-006', items: [{ dn_detail: 'dni-1', so_detail: 'line-1', qty: 0.6 }] }],
  ])
  pkg.unmount()
})

test('LabelDialog blocks printing a carrier label whose booked COD amount no longer matches due amount', () => {
  const opened = []
  const prevWindow = globalThis.window
  globalThis.window = {
    open() {
      opened.push(true)
      return { opener: null, location: { replace: () => {} }, close() {} }
    },
  }
  try {
    const DialogStub = {
      props: ['open', 'title'],
      render() {
        return Vue.h('dialog', {}, [this.$slots.default?.(), this.$slots.actions?.()])
      },
    }
    const TabButtonsStub = { render: () => Vue.h('tabs') }
    const events = []
    const LabelDialog = loadComponent('components/order/LabelDialog', {
      Vue: testVue,
      code128: () => ({ bars: [], width: 10 }),
      Button: ButtonStub,
      Dialog: DialogStub,
      TabButtons: TabButtonsStub,
      moneyIn: (v) => `₹${v}`,
      __: __,
      packageCodAmount: () => ({ amount: 0, split: false }),
      shortOrderName: (v) => v,
      sumLinesUnits,
      unitsLabel,
      webUrl,
    })
    const view = mount({
      render: () =>
        Vue.h(LabelDialog, {
          open: true,
          order: { name: 'ORD-002', customer: 'Test', is_cod: true, grand_total: 200, paid_amount: 200 },
          pkg: {
            id: 'DN-2',
            no: 1,
            status: 'fulfilled',
            revision: 'rev-fresh',
            label_url: 'https://carrier.example/stale-cod-label.pdf',
            booked_cod_amount: 200,
            carrier_label_mismatch: { booked_cod: 200, expected_cod: 0 },
            lines: [{ dn_detail: 'dni-1', so_detail: 'line-1', item_code: 'TEE', qty: 1, amount: 200 }],
          },
          onPrinted: (payload) => events.push(payload),
        }),
    })

    assert.match(textOf(view.root), /booked to collect ₹200 on delivery, but no cash is due now/)
    assert.match(
      textOf(view.root),
      /Summary preview only\. Opening the label loads the carrier's printable file in a new tab\./,
    )
    const printBtn = findButton(view.root, 'Open carrier label')
    assert.equal(printBtn.props.disabled, true)
    printBtn.props.onClick()
    assert.equal(events.length, 0)
    assert.equal(opened.length, 0)
    view.unmount()
  } finally {
    globalThis.window = prevWindow
  }
})
