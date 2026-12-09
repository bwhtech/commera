<script setup>
import { listRoute } from '../utils/useListQuery'
import { computed, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { useMediaQuery } from '@vueuse/core'
import { Breadcrumbs, Button, Dropdown, ScrollArea, Skeleton, toast } from 'frappe-ui'
import AppPageHeader from '../components/AppPageHeader.vue'
import EmptyState from '../components/EmptyState.vue'
import PageBody from '../components/PageBody.vue'
import StatusBadge from '../components/StatusBadge.vue'
import OrderProgress from '../components/OrderProgress.vue'
import OrderCustomerPanel from '../components/OrderCustomerPanel.vue'
import OrderItems from '../components/order/OrderItems.vue'
import OrderPaymentCard from '../components/order/OrderPaymentCard.vue'
import { nextStep, partShipped, shownPaymentMethod, unitsToShip } from '../components/order/orderView'
import OrderPluginFailures from '../components/OrderPluginFailures.vue'
import PluginActionDialog from '../components/PluginActionDialog.vue'
import PluginSlot from '../components/PluginSlot.vue'
import RefundDialog from '../components/RefundDialog.vue'
import RecordActivity from '../components/RecordActivity.vue'
import { useAdminRead, useAdminAction, useMethodRead, trySubmit } from '../data/api'
import { erpnextLink, printUrl } from '../data/erpnext'
import { emailCustomer } from '../data/recordEmail'
import { errorMessage } from '../data/errors'
import { money, shortDate } from '../data/format'
import { ORDER_STEP_ICONS } from '../data/orderSteps'
import { useRecordPlugins } from '../data/recordPlugins'
import { __ } from '../data/translation'
import { useIsMobile } from '../utils/useIsMobile'

const route = useRoute()

const orderRequest = useAdminRead('orders.get_order', {
  params: () => ({ sales_order: route.params.id }),
  refetch: true,
})
const order = computed(() => orderRequest.data)

// The Sales Order form owns the refund math, so the dashboard reads the same
// endpoint rather than a wrapper of its own.
const refundStatusRequest = useMethodRead('commera.api.orders.get_sales_order_refund_status', {
  params: () => ({ order_id: route.params.id }),
  refetch: true,
})
const refundStatus = computed(() => refundStatusRequest.data ?? {})
const refundOpen = ref(false)

watch(
  () => route.params.id,
  () => {
    orderRequest.reload()
    refundStatusRequest.reload()
  },
)

const { cards, actionGroup, openAction, record, reload: reloadPlugins } = useRecordPlugins(
  'order',
  'Sales Order',
  () => route.params.id,
  { onReload: () => orderRequest.reload() },
)

// From lg the payment and the customer ride a rail beside the order; below it they follow the activity.
const hasRail = useMediaQuery('(min-width: 1024px)')

// Below lg the header keeps the order id readable: the status moves into the body, the action shortens.
const hasWideHeader = useMediaQuery('(min-width: 1024px)')

// The order's events that the ladder above does not already date: refunds, a return, a cancellation.
const OFF_LADDER_STEPS = ['returned', 'cancelled']
const milestones = computed(() => [
  ...order.value.progress
    .filter((step) => OFF_LADDER_STEPS.includes(step.key))
    .map((step) => ({ key: step.key, label: step.label, at: step.at, icon: ORDER_STEP_ICONS[step.key] })),
  ...(order.value.refunds ?? []).map((refund) => ({
    key: `refund-${refund.name}`,
    label: __('Refunded'),
    detail: money(refund.amount),
    at: refund.date,
    icon: 'lucide-banknote',
  })),
])

const erpLink = computed(() => (order.value ? erpnextLink('Sales Order', order.value.name) : null))

function printInvoice() {
  window.open(printUrl('Sales Invoice', order.value.invoices, order.value.invoice_print_format), '_blank', 'noopener')
}

// Before anything ships there is no Delivery Note, so the slip is the order's own print view:
// it lists what goes in the box, which is what packing needs.
function printPackingSlip() {
  const deliveries = order.value.deliveries
  const url = deliveries.length
    ? printUrl('Delivery Note', deliveries, 'Commera Packing Slip')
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
  // An unpaid or uninvoiced order has no Sales Invoice to print, so the row is
  // not offered at all rather than offered and then apologised for.
  {
    label: __('Print invoice'),
    icon: 'lucide-printer',
    condition: () => Boolean(order.value?.invoices?.length),
    onClick: printInvoice,
  },
  {
    label: __('Print packing slip'),
    icon: 'lucide-file-text',
    condition: () => order.value?.state.key !== 'cancelled',
    onClick: printPackingSlip,
  },
  // Nothing is refundable on a COD, unpaid or already fully refunded order, so
  // the row is not offered at all rather than offered and then apologised for.
  {
    label: __('Refund'),
    icon: 'lucide-rotate-ccw',
    condition: () => Boolean(refundStatus.value.can_refund),
    onClick: () => (refundOpen.value = true),
  },
]

// The full record in ERPNext is a last resort for a small shop owner, so it comes last.
const erpActions = [
  {
    label: __('Open in ERPNext'),
    icon: 'lucide-external-link',
    onClick: () => window.open(erpLink.value, '_blank', 'noopener'),
  },
]

const moreActions = computed(() =>
  [{ group: __('Order'), options: orderActions }, actionGroup.value, { group: 'ERPNext', hideLabel: true, options: erpActions }].filter(
    Boolean,
  ),
)

const isConfirmationPending = computed(() => order.value?.state.key === 'confirmation_pending')
const canFulfil = computed(() => order.value.can_fulfil && order.value.items.some((item) => !item.delivered_by_supplier))
const shipLabel = computed(() =>
  order.value.state.key === 'partly_fulfilled' ? __('Mark the rest as shipped') : __('Mark as shipped'),
)
const shortShipLabel = computed(() => (order.value.state.key === 'partly_fulfilled' ? __('Ship rest') : __('Ship')))
const nextStepText = computed(() => nextStep(order.value))
const unitsLeft = computed(() => unitsToShip(order.value.items))

// Paid and cash on delivery are the normal case, so they are words in this line rather than a badge.
// Plain paid is in the payment rows with its method and amount, so only other states are named here.
const placedLine = computed(() => {
  const payment = order.value.payment_state
  const word = payment.key === 'paid' ? null : payment.label
  return [__('Placed {0}', [shortDate(order.value.placed_on)]), word].filter(Boolean).join(' · ')
})

// Customer first only while the order waits on a call to confirm it; otherwise the items are the work.
const isCustomerFirst = computed(() => isConfirmationPending.value)

// The team's newest comment, beside the next step it most likely explains.
const latestNote = computed(() => (nextStepText.value ? order.value.latest_comment : null))
const activity = ref(null)
const showActivity = () => activity.value?.$el?.scrollIntoView({ behavior: 'smooth', block: 'start' })

// Below lg the cards sit after the activity, so the summary at the top jumps to them.
const paymentCard = ref(null)
const customerCard = ref(null)
const showCard = (card) => (card?.$el ?? card)?.scrollIntoView({ behavior: 'smooth', block: 'start' })
const paymentSummary = computed(() =>
  [order.value.payment_state.label, shownPaymentMethod(order.value)].filter(Boolean).join(' · '),
)

const isMobile = useIsMobile()
const breadcrumbs = computed(() => [
  ...(isMobile.value ? [] : [{ label: __('Orders'), route: listRoute('/orders') }]),
  { label: order.value.name },
])

const confirmAction = useAdminAction('orders.confirm_order')
const confirming = ref(false)

async function confirmOrder() {
  if (confirming.value) return
  confirming.value = true
  try {
    const confirmed = await trySubmit(confirmAction, { sales_order: order.value.name })
    if (!confirmed) return
    toast.success(__('Order confirmed'))
    await orderRequest.reload()
  } finally {
    confirming.value = false
  }
}

const fulfilAction = useAdminAction('orders.fulfil_order')

// Held through the reload, not only the write: until the order is re-read it still says it can be
// fulfilled, and a second click would make a second delivery note.
const fulfilling = ref(false)

async function fulfil() {
  if (fulfilling.value) return
  fulfilling.value = true
  const units = unitsLeft.value
  try {
    const fulfilled = await trySubmit(fulfilAction, { sales_order: order.value.name })
    if (!fulfilled) return
    toast.success(units === 1 ? __('1 unit marked as shipped') : __('{0} units marked as shipped', [units]))
    await orderRequest.reload()
  } finally {
    fulfilling.value = false
  }
}

// A refund moves money and leaves a Payment Entry behind: both the order's
// payment state and what is still refundable are stale the moment it lands.
function reloadAfterRefund() {
  orderRequest.reload()
  refundStatusRequest.reload()
}

// A deleted order, a mistyped URL and a refusal all settle as a request with no order, so the
// wording comes from whether it kept an error (useAdminRead has already toasted it).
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
        <Breadcrumbs class="min-w-0" :items="breadcrumbs" />
        <StatusBadge class="ms-1 shrink-0 max-lg:hidden" :status="order.state.key" :label="order.state.label" />
      </template>
      <template #actions>
        <Dropdown :options="moreActions" align="end">
          <Button icon="lucide-ellipsis" :label="__('More actions')" />
        </Dropdown>
        <Button
          v-if="isConfirmationPending"
          :label="hasWideHeader ? __('Confirm order') : __('Confirm')"
          :tooltip="hasWideHeader ? undefined : __('Confirm order')"
          icon-left="lucide-check"
          variant="solid"
          theme="gray"
          :loading="confirming"
          @click="confirmOrder"
        />
        <Button
          v-else-if="canFulfil"
          :label="hasWideHeader ? shipLabel : shortShipLabel"
          :tooltip="hasWideHeader ? undefined : shipLabel"
          icon-left="lucide-truck"
          variant="solid"
          theme="gray"
          :loading="fulfilling"
          @click="fulfil"
        />
      </template>
    </AppPageHeader>

    <!-- The order is worked down the main column; from lg its money and its customer ride a rail of
         cards beside it, and below lg they follow the activity. -->
    <div class="flex min-h-0 flex-1 overflow-hidden">
      <ScrollArea v-scroll-fade class="min-w-0 flex-1">
        <PageBody>
          <div class="mx-auto max-w-6xl lg:flex lg:items-start lg:gap-6">
            <div class="min-w-0 flex-1">
              <div class="flex flex-wrap items-center gap-x-2 gap-y-1 text-base">
                <StatusBadge class="lg:hidden" :status="order.state.key" :label="order.state.label" />
                <span class="text-ink-gray-6 tabular-nums">{{ placedLine }}</span>
              </div>

              <div class="mt-4 grid grid-cols-2 rounded-5 border border-outline-gray-1 lg:hidden">
                <button
                  type="button"
                  class="min-w-0 rounded-s-5 px-3 py-2.5 text-start focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-outline-gray-3"
                  @click="showCard(paymentCard)"
                >
                  <p class="truncate text-sm text-ink-gray-6">{{ paymentSummary }}</p>
                  <p class="mt-0.5 truncate text-lg-semibold text-ink-gray-9 tabular-nums">{{ money(order.grand_total) }}</p>
                </button>
                <button
                  type="button"
                  class="min-w-0 rounded-e-5 border-s border-outline-gray-1 px-3 py-2.5 text-start focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-outline-gray-3"
                  @click="showCard(customerCard)"
                >
                  <p class="text-sm text-ink-gray-6">{{ __('Customer') }}</p>
                  <p class="mt-0.5 truncate text-base text-ink-gray-8">{{ order.customer }}</p>
                </button>
              </div>

              <!-- What the owner has to do next, first, and only when there is something to do. -->
              <p
                v-if="nextStepText"
                class="mt-4 flex items-start gap-2 rounded-5 bg-surface-amber-2 px-3 py-2.5 text-p-base text-ink-amber-8"
                role="status"
              >
                <span class="lucide-circle-alert mt-0.5 size-4 shrink-0" aria-hidden="true" />
                {{ nextStepText }}
              </p>
              <button
                v-if="latestNote"
                type="button"
                class="group mt-2 flex w-full min-w-0 flex-col gap-0.5 rounded px-3 text-start text-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-outline-gray-3 lg:flex-row lg:items-center lg:gap-1.5"
                :title="latestNote.text"
                @click="showActivity"
              >
                <!-- Dated, so an old "this afternoon" is not read as today's plan. Below lg the note gets its own lines. -->
                <span class="flex shrink-0 items-center gap-1.5 text-ink-gray-6 tabular-nums">
                  <span class="lucide-message-square size-3.5 shrink-0" aria-hidden="true" />
                  {{ [__('Latest note'), latestNote.author, shortDate(latestNote.at)].join(' · ') }}
                </span>
                <span class="min-w-0 text-ink-gray-8 group-hover:underline max-lg:line-clamp-2 lg:truncate">{{ latestNote.text }}</span>
              </button>

              <OrderPluginFailures class="mt-4" :failures="order.plugin_failures" @retried="orderRequest.reload()" />

              <!-- Where the order has reached, read in the reading direction. -->
              <OrderProgress class="mt-5" :progress="order.progress" :part-shipped="partShipped(order)" />

              <div class="mt-5 space-y-6">
                <!-- Below lg there is no rail: who the order is for comes first only while confirming
                     it means calling them. -->
                <section v-if="!hasRail && isCustomerFirst" ref="customerCard" class="rounded-5 border border-outline-gray-1">
                  <OrderCustomerPanel :order="order" stacked />
                </section>

                <section class="rounded-5 border border-outline-gray-1">
                  <h2 class="px-4 py-3 text-lg-semibold text-ink-gray-8">{{ __('Items') }}</h2>
                  <OrderItems :items="order.items" />
                </section>

                <div v-if="cards.length && !hasRail" class="space-y-6">
                  <PluginSlot :entries="cards" :record="record" frame="stack" @reload="reloadPlugins" />
                </div>

                <RecordActivity
                  ref="activity"
                  :key="order.name"
                  class="pt-2"
                  doctype="Sales Order"
                  :name="order.name"
                  :milestones="milestones"
                  :empty-label="__('No comments or emails yet.')"
                />
              </div>
            </div>

            <aside class="space-y-4 max-lg:mt-6 lg:w-72 lg:shrink-0 xl:w-80">
              <OrderPaymentCard
                ref="paymentCard"
                :order="order"
                :can-refund="Boolean(refundStatus.can_refund)"
                @print-invoice="printInvoice"
                @refund="refundOpen = true"
              />
              <section v-if="hasRail || !isCustomerFirst" ref="customerCard" class="rounded-5 border border-outline-gray-1">
                <OrderCustomerPanel :order="order" :stacked="!hasRail" />
              </section>
              <PluginSlot v-if="hasRail" :entries="cards" :record="record" frame="stack" @reload="reloadPlugins" />
            </aside>
          </div>
        </PageBody>
      </ScrollArea>
    </div>

    <PluginActionDialog v-model:entry="openAction" :record="record" @reload="reloadPlugins" />

    <RefundDialog
      v-model:open="refundOpen"
      :order-id="order.name"
      :status="refundStatus"
      @refunded="reloadAfterRefund"
    />
  </template>

  <!-- The order id is already in the route, so the header is real from the first
       frame and only the order's contents are placeholders. -->
  <template v-else-if="orderRequest.loading">
    <AppPageHeader
      :title="route.params.id"
      :back-to="listRoute('/orders')"
      :breadcrumbs="[{ label: __('Orders'), route: listRoute('/orders') }, { label: route.params.id }]"
    />

    <div class="flex min-h-0 flex-1 overflow-hidden">
      <ScrollArea v-scroll-fade class="min-w-0 flex-1">
        <PageBody>
          <div class="mx-auto max-w-6xl lg:flex lg:items-start lg:gap-6">
            <div class="min-w-0 flex-1">
              <div class="flex flex-wrap items-center gap-2">
                <Skeleton class="h-5 w-20 rounded-4" />
                <Skeleton class="h-4 w-32 rounded-4" />
              </div>

              <Skeleton class="mt-6 h-12 w-full rounded-4" />

              <section class="mt-5 rounded-5 border border-outline-gray-1">
                <div class="flex items-center justify-between px-4 py-3">
                  <Skeleton class="h-5 w-16 rounded-4" />
                  <Skeleton class="h-5 w-24 rounded-4" />
                </div>

                <div class="divide-y divide-outline-gray-1 border-t border-outline-gray-1">
                  <div v-for="placeholder in 3" :key="placeholder" class="flex items-center gap-3 px-4 py-3">
                    <Skeleton class="size-10 rounded-4" />
                    <div class="min-w-0 flex-1 space-y-2">
                      <Skeleton class="h-4 w-48 max-w-full rounded-4" />
                      <Skeleton class="h-3.5 w-32 max-w-full rounded-4" />
                    </div>
                    <Skeleton class="h-4 w-28 rounded-4 max-sm:hidden" />
                    <Skeleton class="h-4 w-24 rounded-4" />
                  </div>
                </div>
              </section>
            </div>

            <aside class="hidden shrink-0 space-y-4 lg:block lg:w-72 xl:w-80">
              <Skeleton class="h-48 w-full rounded-5" />
              <Skeleton class="h-40 w-full rounded-5" />
            </aside>
          </div>
        </PageBody>
      </ScrollArea>
    </div>
  </template>

  <!-- The request has settled with nothing to show. Without this branch a bad id
       or a refusal falls through every branch above and paints an empty screen. -->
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

