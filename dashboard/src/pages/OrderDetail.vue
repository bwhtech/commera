<script setup>
import { computed, reactive, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { usePageQuery } from '../utils/pageWidth'
import { Badge, Breadcrumbs, Button, Dropdown, ScrollArea, Skeleton, toast } from 'frappe-ui'
import AppPageHeader from '../components/AppPageHeader.vue'
import EmptyState from '../components/EmptyState.vue'
import PageBody from '../components/PageBody.vue'
import StatusBadge from '../components/StatusBadge.vue'
import OrderPluginFailures from '../components/OrderPluginFailures.vue'
import PluginActionDialog from '../components/PluginActionDialog.vue'
import PluginSlot from '../components/PluginSlot.vue'
import ReturnDialog from '../components/order/ReturnDialog.vue'
import RefundDialog from '../components/RefundDialog.vue'
import UnfulfilledCard from '../components/order/UnfulfilledCard.vue'
import PackageCard from '../components/order/PackageCard.vue'
import FulfilmentItemRow from '../components/order/FulfilmentItemRow.vue'
import OrderRail from '../components/order/OrderRail.vue'
import OrderActivityFeed from '../components/order/OrderActivityFeed.vue'
import TrackingDialog from '../components/order/TrackingDialog.vue'
import HoldDialog from '../components/order/HoldDialog.vue'
import DeliverDialog from '../components/order/DeliverDialog.vue'
import LabelDialog from '../components/order/LabelDialog.vue'
import PaymentDialog from '../components/order/PaymentDialog.vue'
import {
  deriveOrderFulfilmentStatus,
  deriveOrderPaymentBadge,
  orderDueAmount,
  sentenceCase,
  shortOrderName,
  sumLinesUnits,
  unitsLabel,
} from '../components/order/fulfilmentView'
import { useAdminAction, useAdminRead, useMethodRead, trySubmit } from '../data/api'
import { erpnextLink, printUrl } from '../data/erpnext'
import { errorMessage } from '../data/errors'
import { moneyIn, shortDate } from '../data/format'
import { compactMaskedCode, giftCardStatusKey } from '../data/giftCards'
import { describeCancellation } from '../data/orderCancellation'
import { emailCustomer } from '../data/recordEmail'
import { useRecordPlugins } from '../data/recordPlugins'
import { __ } from '../data/translation'
import { askConfirm } from '../utils/confirmDialog'
import { useIsMobile } from '../utils/useIsMobile'
import { giftCardRoute, orderRoute } from '../ia/routes'
import { listRoute, orderNeighbours } from '../utils/useListQuery'

const route = useRoute()
const neighbours = computed(() => orderNeighbours(route.params.id))

const orderRequest = useAdminRead('orders.get_order', {
  params: () => ({ sales_order: route.params.id }),
  refetch: true,
})
const order = computed(() => orderRequest.data)

const refundStatusRequest = useMethodRead('commera.api.admin.refunds.get_sales_order_refund_status', {
  params: () => ({ order_id: route.params.id }),
  refetch: true,
})
const refundStatus = computed(() => refundStatusRequest.data ?? {})
// The Refund action is hidden once a gift card sold on this order is used, so say why.
const usedGiftCardReason = computed(() =>
  !refundStatus.value.can_refund && refundStatus.value.purchased_gift_cards?.length ? refundStatus.value.reason : '',
)
const refundOpen = ref(false)
const returnOpen = ref(false)
watch(() => route.params.id, () => {
  returnOpen.value = false
  refundOpen.value = false
  ui.dialog = null
  ui.packageId = null
})

const { cards, actionGroup, openAction, record, reload: reloadPlugins } = useRecordPlugins(
  'order',
  'Sales Order',
  () => route.params.id,
  { onReload: () => orderRequest.reload() },
)

const isMobile = useIsMobile()
const hasRail = usePageQuery('(min-width: 1280px)')

const itemsByDetail = computed(() => {
  const map = {}
  for (const item of order.value?.items ?? []) {
    if (item.so_detail) map[item.so_detail] = item
  }
  return map
})

const isStorePickup = computed(() => Boolean(order.value?.is_store_pickup))
const packages = computed(() => order.value?.packages ?? [])
const unfulfilledLines = computed(() => order.value?.unfulfilled_lines ?? [])
const supplierItems = computed(() => (order.value?.items ?? []).filter((item) => item.delivered_by_supplier))
const giftCardItems = computed(() => (order.value?.items ?? []).filter((item) => item.is_gift_card))
const issuedGiftCards = computed(() => order.value?.issued_gift_cards ?? [])
const issuedGiftCardsByLine = computed(() => {
  const byLine = {}
  for (const card of issuedGiftCards.value) {
    if (!card.sales_order_item) continue
    byLine[card.sales_order_item] ??= []
    byLine[card.sales_order_item].push(card)
  }
  return byLine
})
const refundIssuedGiftCards = computed(() =>
  issuedGiftCards.value.filter((card) => !card.sales_order_item),
)
const isConfirmationPending = computed(() => order.value?.state?.key === 'confirmation_pending')
const isCancelledOrReturned = computed(() => ['cancelled', 'returned', 'Closed'].includes(order.value?.state?.key))

const unfulfilledUnits = computed(() => sumLinesUnits(unfulfilledLines.value))
const shippedUnits = computed(() =>
  packages.value
    .filter((pkg) => pkg.status === 'fulfilled' || pkg.status === 'delivered')
    .reduce((sum, pkg) => sum + sumLinesUnits(pkg.lines), 0),
)
const totalStoreUnits = computed(
  () =>
    unfulfilledUnits.value +
    packages.value.reduce((sum, pkg) => sum + sumLinesUnits(pkg.lines), 0),
)
const partlyFulfilled = computed(
  () => shippedUnits.value > 0 && shippedUnits.value < totalStoreUnits.value,
)
const heldCount = computed(() => packages.value.filter((pkg) => pkg.held).length)
const due = computed(() => orderDueAmount(order.value))

const statusMeta = computed(() => deriveOrderFulfilmentStatus(order.value))
const paymentBadge = computed(() => deriveOrderPaymentBadge(order.value))

const canActOnPool = computed(
  () => !isConfirmationPending.value && !isCancelledOrReturned.value && unfulfilledLines.value.length > 0,
)

const metaLine = computed(() => {
  if (!order.value) return ''
  const parts = [__('Placed {0}', [shortDate(order.value.placed_on)])]
  if (isStorePickup.value) parts.push(__('Store pickup'))
  else if (order.value.delivery_option) parts.push(sentenceCase(order.value.delivery_option))
  if (order.value.is_cod) parts.push(isStorePickup.value ? __('Pay at pickup') : __('Cash on delivery'))
  // A buyer's own PO number often starts with "PO" already, so the prefix is added only when missing.
  const po = order.value.po_no
  if (po) parts.push(/^PO\b/i.test(po) ? po : __('PO {0}', [po]))
  return parts.join(' · ')
})

const breadcrumbs = computed(() =>
  isMobile.value
    ? [{ label: shortOrderName(order.value.name) }]
    : [{ label: __('Orders'), route: listRoute('/orders') }, { label: order.value.name }],
)

const erpLink = computed(() => (order.value ? erpnextLink('Sales Order', order.value.name) : null))

function printInvoice() {
  window.open(
    printUrl('Sales Invoice', order.value.invoices, order.value.invoice_print_format),
    '_blank',
    'noopener',
  )
}

function printPackingSlip(deliveryNote = null) {
  const names = deliveryNote ? [deliveryNote] : order.value.deliveries
  const url = names?.length
    ? printUrl('Delivery Note', names, 'Commera Packing Slip')
    : `/printview?${new URLSearchParams({ doctype: 'Sales Order', name: order.value.name })}`
  window.open(url, '_blank', 'noopener')
}

const orderActions = [
  {
    label: __('Email customer'),
    icon: 'lucide-mail',
    condition: () => Boolean(order.value?.email),
    onClick: () => emailCustomer('Sales Order', order.value.name, order.value.email),
  },
  {
    label: __('Print invoice'),
    icon: 'lucide-printer',
    condition: () => Boolean(order.value?.invoices?.length),
    onClick: printInvoice,
  },
  {
    label: __('Print packing slip'),
    icon: 'lucide-file-text',
    condition: () => order.value?.needs_shipping && order.value.state?.key !== 'cancelled',
    onClick: () => printPackingSlip(),
  },
  {
    label: __('Return items'),
    icon: 'lucide-package-open',
    condition: () => Boolean(Object.keys(order.value?.returns?.eligible ?? {}).length),
    onClick: () => (returnOpen.value = true),
  },
  {
    label: __('Refund'),
    icon: 'lucide-rotate-ccw',
    condition: () => Boolean(!refundStatusRequest.loading && !refundStatusRequest.error && refundStatus.value.can_refund && order.value?.can_record_payment),
    onClick: () => (refundOpen.value = true),
  },
  {
    label: __('Cancel order'),
    icon: 'lucide-ban',
    theme: 'red',
    condition: () => Boolean(!refundStatusRequest.loading && !refundStatusRequest.error && refundStatus.value.cancellation),
    onClick: handleCancelOrder,
  },
]

const erpActions = [
  {
    label: __('Open in ERPNext'),
    icon: 'lucide-external-link',
    onClick: () => window.open(erpLink.value, '_blank', 'noopener'),
  },
]

const moreActions = computed(() =>
  [
    { group: __('Order'), options: orderActions },
    actionGroup.value,
    { group: 'ERPNext', hideLabel: true, options: erpActions },
  ].filter(Boolean),
)

// Dialog state for per-package and payment actions.
const ui = reactive({ dialog: null, packageId: null })
const openDialog = (dialog, packageId = null) => Object.assign(ui, { dialog, packageId })
const dialogOpen = (name) =>
  computed({
    get: () => ui.dialog === name,
    set: (value) => {
      if (!value) ui.dialog = null
    },
  })
const trackingOpen = dialogOpen('tracking')
const holdOpen = dialogOpen('hold')
const deliverOpen = dialogOpen('deliver')
const labelOpen = dialogOpen('label')
const paymentOpen = dialogOpen('payment')
const activePackage = computed(() => packages.value.find((pkg) => pkg.id === ui.packageId) ?? null)

// Admin write actions.
const confirmAction = useAdminAction('orders.confirm_order')
const cancelOrderAction = useAdminAction('orders.cancel_order')
const markProcessingAction = useAdminAction('fulfilment.mark_processing')
const fulfilItemsAction = useAdminAction('fulfilment.fulfil_items')
const addToPackageAction = useAdminAction('fulfilment.add_to_package')
const splitPackageAction = useAdminAction('fulfilment.split_package')
const removeFromPackageAction = useAdminAction('fulfilment.remove_from_package')
const markPackageFulfilledAction = useAdminAction('fulfilment.mark_package_fulfilled')
const unpackPackageAction = useAdminAction('fulfilment.unpack_package')
const cancelFulfilmentAction = useAdminAction('fulfilment.cancel_package_fulfilment')
const holdPackageAction = useAdminAction('fulfilment.hold_package')
const releaseHoldAction = useAdminAction('fulfilment.release_package_hold')
const setTrackingAction = useAdminAction('fulfilment.set_package_tracking')
const markDeliveredAction = useAdminAction('fulfilment.mark_package_delivered')
const markNotDeliveredAction = useAdminAction('fulfilment.mark_package_not_delivered')
const recordPaymentAction = useAdminAction('fulfilment.record_payment')
const recordLabelAction = useAdminAction('fulfilment.record_label_printed')

const moreActionsButton = ref(null)
const busyAction = ref(null)
const confirming = ref(false)
const dialogBusy = ref(false)

async function runAction(key, action, params, successMessage) {
  if (busyAction.value) return false
  busyAction.value = key
  try {
    const ok = await trySubmit(action, params)
    if (!ok) return false
    const message = typeof successMessage === 'function' ? successMessage(action.data) : successMessage
    if (typeof message === 'string' && message) toast.success(message)
    else if (message?.title) toast.success(message.title, message.options)
    await orderRequest.reload()
    refundStatusRequest.reload()
    return true
  } finally {
    busyAction.value = null
  }
}

async function confirmOrder() {
  if (confirming.value) return
  confirming.value = true
  try {
    const ok = await trySubmit(confirmAction, { sales_order: order.value.name })
    if (!ok) return
    toast.success(__('Order confirmed'))
    await orderRequest.reload()
  } finally {
    confirming.value = false
  }
}

const shippedMessage = (no, units) =>
  isStorePickup.value
    ? __('Package {0} is ready for pickup · {1}', [no, unitsLabel(units)])
    : __('Package {0} marked as shipped · {1}', [no, unitsLabel(units)])

const deliveredMessage = (no) =>
  isStorePickup.value ? __('Package {0} picked up', [no]) : __('Package {0} marked as delivered', [no])

const unpackedMessage = (no) =>
  isStorePickup.value
    ? __('Package {0} unpacked · items back in To prepare', [no])
    : __('Package {0} unpacked · items back in To ship', [no])

async function handleCancelOrder() {
  if (busyAction.value) return
  const salesOrder = order.value.name
  const { cancellation, currency, precision } = refundStatus.value
  const confirmed = await askConfirm({
    title: __('Cancel this order?'),
    message: describeCancellation(cancellation, (amount) => moneyIn(amount, currency, precision)),
    confirmLabel: __('Cancel order'),
    cancelLabel: __('Keep order'),
    returnFocus: () => moreActionsButton.value?.$el?.focus({ preventScroll: true }),
  })
  if (!confirmed) return
  const cancelled = await runAction(
    'cancel_order',
    cancelOrderAction,
    { sales_order: salesOrder, expected_version: cancellation.version },
    __('Order cancelled'),
  )
  if (!cancelled) reloadAfterRefund()
}

function handleMarkProcessing(items) {
  const units = items ? sumLinesUnits(items) : unfulfilledUnits.value
  const nextNo = packages.value.length + 1
  runAction(
    'mark_processing',
    markProcessingAction,
    { sales_order: order.value.name, items: items ? JSON.stringify(items) : undefined },
    (res) => __('Started packing Package {0} · {1}', [res?.package_no ?? nextNo, unitsLabel(units)]),
  )
}

function handleFulfilNow(items) {
  const units = items ? sumLinesUnits(items) : unfulfilledUnits.value
  const nextNo = packages.value.length + 1
  runAction(
    'fulfil_items',
    fulfilItemsAction,
    { sales_order: order.value.name, items: items ? JSON.stringify(items) : undefined },
    (res) => shippedMessage(res?.package_no ?? nextNo, units),
  )
}

function handleAddToPackage({ deliveryNote, items }) {
  const pkg = packages.value.find((entry) => entry.id === deliveryNote)
  const units = items ? sumLinesUnits(items) : unfulfilledUnits.value
  runAction(
    'add_to_package',
    addToPackageAction,
    {
      sales_order: order.value.name,
      delivery_note: deliveryNote,
      items: items ? JSON.stringify(items) : undefined,
    },
    (res) => {
      const no = res?.package_no ?? pkg?.no ?? ''
      return res?.label_invalidated
        ? {
            title: __('Added {0} to Package {1}', [unitsLabel(units), no]),
            options: { description: __('Package {0} changed — reprint its shipping label.', [no]) },
          }
        : __('Added {0} to Package {1}', [unitsLabel(units), no])
    },
  )
}

function handleSplitPackage({ deliveryNote, items }) {
  const pkg = packages.value.find((entry) => entry.id === deliveryNote)
  const units = sumLinesUnits(items)
  const fallbackNext = packages.value.length + 1
  runAction(
    `split:${deliveryNote}`,
    splitPackageAction,
    {
      sales_order: order.value.name,
      delivery_note: deliveryNote,
      items: JSON.stringify(items),
    },
    (res) => {
      const newNo = res?.package_no ?? fallbackNext
      const sourceNo = res?.source_package_no ?? pkg?.no ?? ''
      return res?.label_invalidated
        ? {
            title: __('Moved {0} to Package {1}', [unitsLabel(units), newNo]),
            options: { description: __('Package {0} changed — reprint its shipping label.', [sourceNo]) },
          }
        : __('Moved {0} to Package {1}', [unitsLabel(units), newNo])
    },
  )
}

function handleRemoveFromPackage({ deliveryNote, items }) {
  const pkg = packages.value.find((entry) => entry.id === deliveryNote)
  const units = sumLinesUnits(items)
  runAction(
    `remove:${deliveryNote}`,
    removeFromPackageAction,
    {
      sales_order: order.value.name,
      delivery_note: deliveryNote,
      items: JSON.stringify(items),
    },
    (res) => {
      const no = res?.package_no ?? pkg?.no ?? ''
      if (res?.unpacked) return unpackedMessage(no)
      return res?.label_invalidated
        ? {
            title: __('Removed {0} from Package {1}', [unitsLabel(units), no]),
            options: { description: __('Package {0} changed — reprint its shipping label.', [no]) },
          }
        : __('Removed {0} from Package {1}', [unitsLabel(units), no])
    },
  )
}

function handleMarkPackageFulfilled(deliveryNote) {
  const pkg = packages.value.find((entry) => entry.id === deliveryNote)
  runAction(
    `fulfil:${deliveryNote}`,
    markPackageFulfilledAction,
    { sales_order: order.value.name, delivery_note: deliveryNote },
    shippedMessage(pkg?.no ?? '', sumLinesUnits(pkg?.lines)),
  )
}

function handleUnpack(deliveryNote) {
  const pkg = packages.value.find((entry) => entry.id === deliveryNote)
  runAction(
    `unpack:${deliveryNote}`,
    unpackPackageAction,
    { sales_order: order.value.name, delivery_note: deliveryNote },
    unpackedMessage(pkg?.no ?? ''),
  )
}

async function handleCancelFulfilment(deliveryNote) {
  if (busyAction.value) return
  const pkg = packages.value.find((entry) => entry.id === deliveryNote)
  const no = pkg?.no ?? ''
  const confirmed = await askConfirm(
    isStorePickup.value
      ? {
          title: __('Mark Package {0} as not ready?', [no]),
          message: __('Returns these items to To prepare, restores their stock in ERPNext, and cancels this Delivery Note.'),
          confirmLabel: __('Mark as not ready'),
          cancelLabel: __('Keep ready'),
        }
      : {
          title: __('Cancel Package {0} shipment?', [no]),
          message: __(
            'Returns these items to To ship, restores their stock in ERPNext, and cancels this Delivery Note. Re-shipping creates a new package.',
          ),
          confirmLabel: __('Cancel shipment'),
          cancelLabel: __('Keep shipped'),
        },
  )
  if (!confirmed) return
  runAction(
    `cancel:${deliveryNote}`,
    cancelFulfilmentAction,
    { sales_order: order.value.name, delivery_note: deliveryNote },
    isStorePickup.value
      ? __('Package {0} is no longer ready · items back in To prepare', [no])
      : __('Shipment of Package {0} cancelled · items back in To ship', [no]),
  )
}

function handleReleaseHold(deliveryNote) {
  const pkg = packages.value.find((entry) => entry.id === deliveryNote)
  runAction(
    `release:${deliveryNote}`,
    releaseHoldAction,
    { sales_order: order.value.name, delivery_note: deliveryNote },
    __('Hold released on Package {0}', [pkg?.no ?? '']),
  )
}

function handleDeliverClick(deliveryNote) {
  if (order.value.is_cod && due.value > 0) {
    openDialog('deliver', deliveryNote)
    return
  }
  const pkg = packages.value.find((entry) => entry.id === deliveryNote)
  runAction(
    `deliver:${deliveryNote}`,
    markDeliveredAction,
    { sales_order: order.value.name, delivery_note: deliveryNote },
    deliveredMessage(pkg?.no ?? ''),
  )
}

async function handleNotDelivered(deliveryNote) {
  if (busyAction.value) return
  const pkg = packages.value.find((entry) => entry.id === deliveryNote)
  const no = pkg?.no ?? ''
  const confirmed = await askConfirm(
    isStorePickup.value
      ? {
          title: __('Mark Package {0} as not picked up?', [no]),
          message: __(
            'Moves Package {0} back to Ready for pickup. Any payment or invoice already recorded stays in place, and the customer is not emailed.',
            [no],
          ),
          confirmLabel: __('Mark as not picked up'),
          cancelLabel: __('Keep picked up'),
        }
      : {
          title: __('Mark Package {0} as not delivered?', [no]),
          message: __(
            'Moves Package {0} back to Shipped. Any payment or invoice already recorded stays in place, and the customer is not emailed.',
            [no],
          ),
          confirmLabel: __('Mark as not delivered'),
          cancelLabel: __('Keep delivered'),
        },
  )
  if (!confirmed) return
  runAction(
    `undeliver:${deliveryNote}`,
    markNotDeliveredAction,
    { sales_order: order.value.name, delivery_note: deliveryNote },
    isStorePickup.value ? __('Package {0} marked as not picked up', [no]) : __('Package {0} marked as not delivered', [no]),
  )
}

async function handleSaveTracking({ deliveryNote, courier, number, url, notify }) {
  if (dialogBusy.value) return
  dialogBusy.value = true
  try {
    const isEdit = Boolean(activePackage.value?.tracking)
    const ok = await trySubmit(setTrackingAction, {
      sales_order: order.value.name,
      delivery_note: deliveryNote,
      courier,
      number,
      url,
      notify: notify ? 1 : 0,
    })
    if (!ok) return
    ui.dialog = null
    if (notify && !setTrackingAction.data?.notified) {
      toast.warning(__('Tracking saved. The email could not be queued. Check email settings and try again.'))
    } else {
      toast.success(isEdit ? __('Tracking updated') : __('Tracking added'))
    }
    await orderRequest.reload()
  } finally {
    dialogBusy.value = false
  }
}

async function handleSaveHold({ deliveryNote, reason, note }) {
  if (dialogBusy.value) return
  dialogBusy.value = true
  try {
    const pkg = activePackage.value
    const ok = await trySubmit(holdPackageAction, {
      sales_order: order.value.name,
      delivery_note: deliveryNote,
      reason,
      note,
    })
    if (!ok) return
    ui.dialog = null
    toast.success(__('Package {0} put on hold', [pkg?.no ?? '']))
    await orderRequest.reload()
  } finally {
    dialogBusy.value = false
  }
}

async function handleConfirmDeliver({ deliveryNote, collected, amount, requestKey }) {
  if (dialogBusy.value) return
  dialogBusy.value = true
  try {
    const pkg = activePackage.value
    const ok = await trySubmit(markDeliveredAction, {
      sales_order: order.value.name,
      delivery_note: deliveryNote,
      collected,
      amount,
      request_key: requestKey,
    })
    if (!ok) return
    ui.dialog = null
    toast.success(deliveredMessage(pkg?.no ?? ''))
    await orderRequest.reload()
    refundStatusRequest.reload()
  } finally {
    dialogBusy.value = false
  }
}

async function handleLabelPrinted({ deliveryNote, paperSize, revision, complete }) {
  const pkg = packages.value.find((entry) => entry.id === deliveryNote)
  dialogBusy.value = true
  let ok = false
  try {
    ok = await trySubmit(recordLabelAction, {
      sales_order: order.value.name,
      delivery_note: deliveryNote,
      paper_size: paperSize,
      revision,
    })
  } finally {
    complete?.(ok)
    dialogBusy.value = false
  }
  if (!ok) {
    await orderRequest.reload()
    if (!activePackage.value) ui.dialog = null
    return
  }
  ui.dialog = null
  toast.success(
    pkg?.label_url
      ? __('Carrier label opened and marked as printed')
      : __('Print dialog opened and label marked as printed'),
  )
  await orderRequest.reload()
}

async function handleRecordPayment({ amount, method, requestKey }) {
  if (dialogBusy.value) return
  dialogBusy.value = true
  try {
    const ok = await trySubmit(recordPaymentAction, {
      sales_order: order.value.name,
      expected_due: order.value.amount_due,
      amount,
      method,
      request_key: requestKey,
    })
    if (!ok) return
    ui.dialog = null
    toast.success(__('Recorded {0}', [moneyIn(amount, order.value.currency)]))
    await orderRequest.reload()
    refundStatusRequest.reload()
  } finally {
    dialogBusy.value = false
  }
}

function reloadAfterRefund() {
  orderRequest.reload()
  refundStatusRequest.reload()
}

const loadFailure = computed(() =>
  orderRequest.error
    ? {
        icon: 'lucide-triangle-alert',
        title: __('Could not load this order'),
        description: errorMessage(orderRequest.error),
      }
    : {
        icon: 'lucide-search-x',
        title: __('Order not found'),
        description: __('No order matches {0}. It may have been deleted.', [route.params.id]),
      },
)
</script>

<template>
  <template v-if="order">
    <AppPageHeader :title="order.name" :back-to="listRoute('/orders')">
      <template #title>
        <div class="flex min-w-0 items-center gap-2 overflow-hidden">
          <Breadcrumbs class="min-w-0" :items="breadcrumbs" />
          <Badge class="hidden shrink-0 lg:inline-flex" :label="statusMeta.label()" :theme="statusMeta.theme" variant="subtle" />
          <Badge
            v-if="paymentBadge"
            class="hidden shrink-0 lg:inline-flex"
            :label="paymentBadge.label"
            :theme="paymentBadge.theme"
            variant="subtle"
          />
          <Badge
            v-if="heldCount"
            class="hidden shrink-0 lg:inline-flex"
            :label="__('{0} on hold', [heldCount])"
            theme="red"
            variant="subtle"
          />
        </div>
      </template>
      <template #actions>
        <div v-if="!isMobile && (neighbours.previous || neighbours.next)" class="flex gap-1">
          <RouterLink v-for="key in ['previous', 'next']" :key="key" :to="orderRoute(neighbours[key] || order.name)"
            :class="{ 'pointer-events-none opacity-30': !neighbours[key] }" :tabindex="neighbours[key] ? 0 : -1"
            :aria-disabled="!neighbours[key]" :aria-label="key === 'previous' ? __('Previous order') : __('Next order')"
            class="grid size-7 place-items-center rounded-4 hover:bg-surface-gray-2">
            <span class="size-4 rtl:-scale-x-100" :class="key === 'previous' ? 'lucide-chevron-left' : 'lucide-chevron-right'" />
          </RouterLink>
        </div>
        <Button
          v-if="isConfirmationPending"
          :label="isMobile ? __('Confirm') : __('Confirm order')"
          icon-left="lucide-check"
          variant="solid"
          theme="gray"
          :loading="confirming"
          @click="confirmOrder"
        />
        <Dropdown :options="moreActions" align="end">
          <Button
            ref="moreActionsButton"
            icon="lucide-ellipsis"
            :label="__('More actions')"
            class="max-sm:relative max-sm:before:absolute max-sm:before:-inset-1"
          />
        </Dropdown>
      </template>
    </AppPageHeader>

    <!-- Two panes, each with its own scroll: fulfilment and activity down the left,
         money, customer and address in the right rail from xl, folded below xl. -->
    <div class="flex min-h-0 flex-1 overflow-hidden">
      <ScrollArea v-scroll-fade class="min-w-0 flex-1">
        <div class="mx-auto max-w-[56rem] space-y-6 px-3 pb-16 pt-5 sm:px-5">
          <div class="space-y-4">
            <p v-if="refundStatus?.pending" role="status" class="text-sm text-ink-gray-7">
              {{ __('A refund is pending confirmation from the payment provider.') }}
            </p>
            <p v-if="usedGiftCardReason" class="text-sm text-ink-gray-7">{{ usedGiftCardReason }}</p>
            <div class="flex flex-col gap-2">
              <!-- Badges drop below the header under lg so order id and actions never collide. -->
              <div class="flex flex-wrap items-center gap-1.5 lg:hidden" data-order-badges-inline>
                <Badge :label="statusMeta.label()" :theme="statusMeta.theme" variant="subtle" />
                <Badge
                  v-if="paymentBadge"
                  :label="paymentBadge.label"
                  :theme="paymentBadge.theme"
                  variant="subtle"
                />
                <Badge
                  v-if="heldCount"
                  :label="__('{0} on hold', [heldCount])"
                  theme="red"
                  variant="subtle"
                />
              </div>
              <div class="flex flex-wrap items-center gap-x-4 gap-y-2">
                <p class="text-sm text-ink-gray-6">{{ metaLine }}</p>
                <span class="flex-1" />
                <p v-if="partlyFulfilled" class="hidden text-sm text-ink-gray-6 sm:block">
                  <span class="tabular-nums text-ink-gray-9">{{ shippedUnits }}</span>
                  {{
                    isStorePickup
                      ? __('of {0} ready or picked up', [unitsLabel(totalStoreUnits)])
                      : __('of {0} shipped', [unitsLabel(totalStoreUnits)])
                  }}
                </p>
              </div>
            </div>

            <OrderPluginFailures :failures="order.plugin_failures" @retried="orderRequest.reload()" />

            <TransitionGroup
              tag="div"
              class="space-y-4"
              enter-active-class="transition duration-300 ease-out motion-reduce:transition-opacity"
              enter-from-class="opacity-0 -translate-y-2 motion-reduce:translate-y-0"
              leave-active-class="transition duration-200 ease-in"
              leave-to-class="opacity-0"
            >
              <UnfulfilledCard
                :currency="order.currency"
                v-if="unfulfilledLines.length && !isCancelledOrReturned"
                key="pool"
                :lines="unfulfilledLines"
                :items-by-detail="itemsByDetail"
                :packages="packages"
                :can-act="canActOnPool"
                :is-store-pickup="isStorePickup"
                :confirmation-pending="isConfirmationPending"
                :busy-action="busyAction"
                @mark-processing="handleMarkProcessing"
                @fulfil-now="handleFulfilNow"
                @add-to-package="handleAddToPackage"
                @print-packing-slip="printPackingSlip()"
              />

              <PackageCard
                :currency="order.currency"
                v-for="pkg in packages"
                :key="pkg.id"
                :pkg="pkg"
                :is-store-pickup="isStorePickup"
                :items-by-detail="itemsByDetail"
                :busy-action="busyAction"
                @tracking="openDialog('tracking', $event)"
                @hold="openDialog('hold', $event)"
                @release="handleReleaseHold"
                @deliver="handleDeliverClick"
                @not-delivered="handleNotDelivered"
                @label="openDialog('label', $event)"
                @mark-fulfilled="handleMarkPackageFulfilled"
                @unpack="handleUnpack"
                @cancel-fulfilment="handleCancelFulfilment"
                @print-packing-slip="printPackingSlip($event)"
                @split-package="handleSplitPackage"
                @remove-from-package="handleRemoveFromPackage"
              />

              <section
                v-if="isCancelledOrReturned && !packages.length && order.items?.length"
                key="settled-items"
                class="overflow-hidden rounded-5 border border-outline-gray-2 bg-surface-base"
              >
                <header class="flex min-h-11 items-center gap-2.5 px-4 py-2">
                  <h2 class="text-base font-semibold text-ink-gray-9">{{ __('Items') }}</h2>
                  <span class="text-sm tabular-nums text-ink-gray-5">
                    {{ unitsLabel(sumLinesUnits(order.items)) }}
                  </span>
                </header>
                <ul class="divide-y divide-outline-gray-1 border-t border-outline-gray-1">
                  <FulfilmentItemRow
                    v-for="(item, index) in order.items"
                    :key="item.so_detail || `${item.item_code}-${index}`"
                    :item="item"
                    :qty="item.qty"
                    :currency="order.currency"
                  />
                </ul>
              </section>

              <section
                v-if="giftCardItems?.length && !isCancelledOrReturned"
                key="gift-card-items"
                class="overflow-hidden rounded-5 border border-outline-gray-2 bg-surface-base"
              >
                <header class="flex min-h-11 items-center gap-2.5 px-4 py-2">
                  <h2 class="text-base font-semibold text-ink-gray-9">{{ __('Digital gift cards') }}</h2>
                  <span class="text-sm tabular-nums text-ink-gray-5">
                    {{ unitsLabel(sumLinesUnits(giftCardItems)) }}
                  </span>
                </header>
                <ul class="divide-y divide-outline-gray-1 border-t border-outline-gray-1">
                  <li
                    v-for="(item, index) in giftCardItems"
                    :key="item.so_detail || `${item.item_code}-${index}`"
                  >
                    <FulfilmentItemRow :currency="order.currency" :item="item" :qty="item.qty" show-discounts />
                    <div
                      v-if="(issuedGiftCardsByLine?.[item.so_detail] ?? []).length"
                      class="space-y-1.5 border-t border-outline-gray-1 bg-surface-gray-1 px-4 py-2.5"
                    >
                      <router-link
                        v-for="card in issuedGiftCardsByLine[item.so_detail]"
                        :key="card.name"
                        :to="giftCardRoute(card.name)"
                        class="flex flex-wrap items-center justify-between gap-2 rounded-4 px-2 py-1 text-sm hover:bg-surface-gray-2"
                      >
                        <div class="flex min-w-0 items-center gap-2">
                          <span class="lucide-gift size-3.5 shrink-0 text-ink-gray-5" aria-hidden="true" />
                          <span class="font-mono font-medium text-ink-gray-9" dir="ltr">{{ compactMaskedCode(card) }}</span>
                          <StatusBadge :status="giftCardStatusKey(card.status)" />
                          <span v-if="card.recipient_email" class="truncate text-ink-gray-6">
                            · {{ card.recipient_email }}
                          </span>
                        </div>
                        <span class="inline-flex items-center gap-1 tabular-nums text-ink-gray-7">
                          {{ moneyIn(card.initial_value, card.currency) }}
                          <span class="lucide-chevron-right size-3.5 text-ink-gray-4 rtl:-scale-x-100" aria-hidden="true" />
                        </span>
                      </router-link>
                    </div>
                  </li>
                </ul>
              </section>

              <section
                v-if="refundIssuedGiftCards?.length"
                key="refund-gift-cards"
                class="overflow-hidden rounded-5 border border-outline-gray-2 bg-surface-base"
              >
                <header class="flex min-h-11 items-center gap-2.5 px-4 py-2">
                  <h2 class="text-base font-semibold text-ink-gray-9">{{ __('Refund gift cards issued') }}</h2>
                </header>
                <ul class="divide-y divide-outline-gray-1 border-t border-outline-gray-1">
                  <li v-for="card in refundIssuedGiftCards" :key="card.name">
                    <router-link
                      :to="giftCardRoute(card.name)"
                      class="flex flex-wrap items-center justify-between gap-2 px-4 py-2.5 text-sm hover:bg-surface-gray-1"
                    >
                      <div class="flex min-w-0 items-center gap-2">
                        <span class="lucide-gift size-3.5 shrink-0 text-ink-gray-5" aria-hidden="true" />
                        <span class="font-mono font-medium text-ink-gray-9" dir="ltr">{{ compactMaskedCode(card) }}</span>
                        <StatusBadge :status="giftCardStatusKey(card.status)" />
                      </div>
                      <span class="inline-flex items-center gap-1 tabular-nums text-ink-gray-8">
                        {{ moneyIn(card.balance, card.currency) }}
                        <span class="lucide-chevron-right size-3.5 text-ink-gray-4 rtl:-scale-x-100" aria-hidden="true" />
                      </span>
                    </router-link>
                  </li>
                </ul>
              </section>

              <section
                v-if="supplierItems.length && !isCancelledOrReturned"
                key="supplier-items"
                class="overflow-hidden rounded-5 border border-outline-gray-2 bg-surface-base"
              >
                <header class="flex min-h-11 items-center gap-2.5 px-4 py-2">
                  <h2 class="text-base font-semibold text-ink-gray-9">{{ __('Shipped by supplier') }}</h2>
                  <span class="text-sm tabular-nums text-ink-gray-5">
                    {{ unitsLabel(sumLinesUnits(supplierItems)) }}
                  </span>
                </header>
                <ul class="divide-y divide-outline-gray-1 border-t border-outline-gray-1">
                  <FulfilmentItemRow
                    v-for="(item, index) in supplierItems"
                    :key="item.so_detail || `${item.item_code}-${index}`"
                    :item="item"
                    :qty="item.qty"
                    :currency="order.currency"
                  />
                </ul>
              </section>
            </TransitionGroup>
          </div>

          <section v-if="!hasRail" class="rounded-5 border border-outline-gray-1">
            <OrderRail :order="order" stacked @record-payment="openDialog('payment')" />
          </section>

          <div v-if="cards.length && !hasRail" class="space-y-4">
            <PluginSlot :entries="cards" :record="record" frame="stack" @reload="reloadPlugins" />
          </div>

          <a v-for="note in order.returns?.notes" :key="note.name" :href="erpnextLink('Delivery Note', note.name)"
            class="flex items-center justify-between rounded-4 border border-outline-gray-2 p-3 text-base hover:bg-surface-gray-1">
            {{ note.docstatus ? __('Returned · {0}', [note.name]) : __('Review return draft · {0}', [note.name]) }}
            <span class="lucide-arrow-up-right size-4" aria-hidden="true" />
          </a>
          <OrderActivityFeed :key="order.name" :order="order" />
        </div>
      </ScrollArea>

      <aside v-if="hasRail" class="flex w-80 shrink-0 flex-col border-s border-outline-gray-1">
        <ScrollArea v-scroll-fade class="min-h-0 flex-1">
          <OrderRail :order="order" @record-payment="openDialog('payment')" />
          <div v-if="cards.length" class="space-y-4 border-t border-outline-gray-1 p-4">
            <PluginSlot :entries="cards" :record="record" frame="stack" @reload="reloadPlugins" />
          </div>
        </ScrollArea>
      </aside>
    </div>

    <TrackingDialog
      v-model:open="trackingOpen"
      :order="order"
      :pkg="activePackage"
      :loading="dialogBusy"
      @save="handleSaveTracking"
    />
    <HoldDialog
      v-model:open="holdOpen"
      :order="order"
      :pkg="activePackage"
      :loading="dialogBusy"
      @save="handleSaveHold"
    />
    <DeliverDialog
      v-model:open="deliverOpen"
      :order="order"
      :pkg="activePackage"
      :loading="dialogBusy"
      @confirm="handleConfirmDeliver"
    />
    <LabelDialog
      v-model:open="labelOpen"
      :order="order"
      :pkg="activePackage"
      :loading="dialogBusy"
      @tracking="openDialog('tracking', $event)"
      @printed="handleLabelPrinted"
    />
    <PaymentDialog
      v-model:open="paymentOpen"
      :order="order"
      :loading="dialogBusy"
      @save="handleRecordPayment"
    />
    <PluginActionDialog v-model:entry="openAction" :record="record" @reload="reloadPlugins" />
    <ReturnDialog v-if="returnOpen" v-model:open="returnOpen" :order="order" @created="orderRequest.reload()" />
    <RefundDialog v-if="refundOpen"
      v-model:open="refundOpen"
      :order-id="order.name"
      :status="refundStatus"
      @refresh="reloadAfterRefund"
    />
  </template>

  <template v-else-if="orderRequest.loading">
    <AppPageHeader
      :title="route.params.id"
      :back-to="listRoute('/orders')"
      :breadcrumbs="[{ label: __('Orders'), route: listRoute('/orders') }, { label: route.params.id }]"
    />

    <div class="flex min-h-0 flex-1 overflow-hidden">
      <ScrollArea v-scroll-fade class="min-w-0 flex-1">
        <div class="mx-auto max-w-[56rem] space-y-6 px-3 pb-16 pt-5 sm:px-5">
          <Skeleton class="h-4 w-56 rounded-4" />
          <section class="rounded-5 border border-outline-gray-1">
            <div class="flex items-center justify-between px-4 py-3">
              <Skeleton class="h-5 w-28 rounded-4" />
              <Skeleton class="h-5 w-8 rounded-4" />
            </div>
            <div class="divide-y divide-outline-gray-1 border-t border-outline-gray-1">
              <div v-for="placeholder in 3" :key="placeholder" class="flex items-center gap-3 px-4 py-3">
                <Skeleton class="size-10 rounded-4" />
                <div class="min-w-0 flex-1 space-y-2">
                  <Skeleton class="h-4 w-56 max-w-full rounded-4" />
                  <Skeleton class="h-3.5 w-24 max-w-full rounded-4" />
                </div>
                <Skeleton class="h-4 w-10 rounded-4" />
                <Skeleton class="h-4 w-20 rounded-4" />
              </div>
            </div>
          </section>
        </div>
      </ScrollArea>

      <aside class="hidden w-80 shrink-0 flex-col border-s border-outline-gray-1 p-4 xl:flex">
        <Skeleton class="h-24 w-full rounded-4" />
        <Skeleton class="mt-4 h-36 w-full rounded-4" />
        <Skeleton class="mt-4 h-24 w-full rounded-4" />
      </aside>
    </div>
  </template>

  <template v-else>
    <AppPageHeader
      :title="route.params.id"
      :back-to="listRoute('/orders')"
      :breadcrumbs="[{ label: __('Orders'), route: listRoute('/orders') }, { label: route.params.id }]"
    />

    <PageBody width="narrow">
      <EmptyState
        :icon="loadFailure.icon"
        :title="loadFailure.title"
        :description="loadFailure.description"
      >
        <Button :label="__('Back to orders')" variant="subtle" theme="gray" route="/orders" />
      </EmptyState>
    </PageBody>
  </template>
</template>
