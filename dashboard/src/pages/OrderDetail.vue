<script setup>
import { computed, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { useMediaQuery } from '@vueuse/core'
import { Button, Dropdown, ScrollArea, Skeleton, Tooltip, toast } from 'frappe-ui'
import AppPageHeader from '../components/AppPageHeader.vue'
import EmptyState from '../components/EmptyState.vue'
import PageBody from '../components/PageBody.vue'
import StatusBadge from '../components/StatusBadge.vue'
import OrderProgress from '../components/OrderProgress.vue'
import OrderCustomerPanel from '../components/OrderCustomerPanel.vue'
import OrderPluginFailures from '../components/OrderPluginFailures.vue'
import PluginActionDialog from '../components/PluginActionDialog.vue'
import PluginSlot from '../components/PluginSlot.vue'
import Thumb from '../components/Thumb.vue'
import RefundDialog from '../components/RefundDialog.vue'
import { useAdminRead, useAdminAction, useMethodRead, trySubmit } from '../data/api'
import { erpnextLink, printUrl } from '../data/erpnext'
import { errorMessage } from '../data/errors'
import { discountMoney, longDate, money } from '../data/format'
import { useRecordPlugins } from '../data/recordPlugins'
import { __ } from '../data/translation'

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

const hasRail = useMediaQuery('(min-width: 1024px)')

// Shown before its discount so the shipping row and the discount rows under it add up.
const shippingBeforeDiscount = computed(
  () => order.value.shipping + (order.value.shipping_discounts ?? []).reduce((sum, row) => sum + row.amount, 0),
)

const erpLink = computed(() => (order.value ? erpnextLink('Sales Order', order.value.name) : null))

// "View in ERP" is here unconditionally rather than only below `sm`: the
// labelled button hides at `sm` (min-width: 640px) but a viewport-reactive
// menu would have to match that boundary exactly, and a fractional width in
// (639.98, 640) — reachable under browser zoom — would hide both copies and
// leave the action unreachable. The menu is the one route that always works;
// the labelled button is a desktop convenience on top of it.
const orderActions = [
  {
    label: __('View in ERP'),
    icon: 'lucide-external-link',
    onClick: () => window.open(erpLink.value, '_blank', 'noopener'),
  },
  // An unpaid or uninvoiced order has no Sales Invoice to print, so the row is
  // not offered at all rather than offered and then apologised for.
  {
    label: __('Print invoice'),
    icon: 'lucide-printer',
    condition: () => Boolean(order.value?.invoices?.length),
    onClick: () => window.open(printUrl('Sales Invoice', order.value.invoices, order.value.invoice_print_format), '_blank', 'noopener'),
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

const moreActions = computed(() => [{ group: __('Order'), options: orderActions }, actionGroup.value].filter(Boolean))

const isConfirmationPending = computed(() => order.value?.state.key === 'confirmation_pending')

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
  try {
    const fulfilled = await trySubmit(fulfilAction, { sales_order: order.value.name })
    if (!fulfilled) return
    toast.success(__('Fulfilment created'))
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

// A cancelled-and-deleted order, a typo in the URL and a permission refusal all
// settle the same way — a finished request holding no order — so the wording is
// chosen from whether the request also kept an error. §2: useAdminRead already
// toasted that error; it is read here to word the page, not to toast it again.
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
    <AppPageHeader
      :title="order.name"
      back-to="/orders"
      :breadcrumbs="[{ label: __('Orders'), route: '/orders' }, { label: order.name }]"
    >
      <template #actions>
        <!-- Three full label+icon buttons do not fit a phone header, so this one
             drops out below `sm` and the More menu's own entry carries it. -->
        <Button class="hidden sm:inline-flex" :label="__('View in ERP')" icon-right="lucide-external-link" :href="erpLink" />
        <Dropdown :options="moreActions">
          <Button icon="lucide-ellipsis" :label="__('More actions')" />
        </Dropdown>
        <Button
          v-if="isConfirmationPending"
          :label="__('Confirm order')"
          icon-left="lucide-check"
          variant="solid"
          theme="gray"
          :loading="confirming"
          @click="confirmOrder"
        />
        <Tooltip
          v-if="order.items.some((item) => !item.delivered_by_supplier)"
          :text="__('Confirm this order before fulfilling it.')"
          :disabled="!isConfirmationPending"
        >
          <span class="inline-flex">
            <Button
              :label="__('Fulfil items')"
              icon-left="lucide-truck"
              :variant="isConfirmationPending ? 'subtle' : 'solid'"
              theme="gray"
              :disabled="!order.can_fulfil"
              :loading="fulfilling"
              @click="fulfil"
            />
          </span>
        </Tooltip>
      </template>
    </AppPageHeader>

    <!-- Two panes, each with its own scroll: the order is worked down the left,
         and who it is for stays put on the right. -->
    <div class="flex min-h-0 flex-1 overflow-hidden">
      <ScrollArea v-scroll-fade class="min-w-0 flex-1">
        <PageBody width="narrow">
      <div class="flex flex-wrap items-center gap-2">
        <StatusBadge
          v-if="order.payment_state.key !== 'paid'"
          :status="order.payment_state.key"
          :label="order.payment_state.label"
        />
        <StatusBadge v-if="order.state.key === 'cancelled'" :status="order.state.key" :label="order.state.label" />
        <span class="text-sm text-ink-gray-5">{{ longDate(order.placed_on) }}</span>
      </div>

      <OrderPluginFailures class="mt-4" :failures="order.plugin_failures" @retried="orderRequest.reload()" />

      <!-- Where the order has reached, read in the reading direction. -->
      <OrderProgress class="mt-6" :progress="order.progress" />

      <!-- The lines and what they add up to are one thing, so they are one
           card: the total is the last row of the same table. -->
      <div class="mt-5 space-y-6">
        <section class="rounded-5 border border-outline-gray-1">
            <div class="flex items-center justify-between px-4 py-3">
              <h2 class="text-lg-semibold text-ink-gray-8">{{ __('Items') }}</h2>
              <div class="flex items-center gap-2">
                <span class="text-sm text-ink-gray-5">
                  {{ order.items.length === 1 ? __('1 line') : __('{0} lines', [order.items.length]) }}
                </span>
                <StatusBadge :status="order.state.key" :label="order.state.label" />
              </div>
            </div>

            <div class="divide-y divide-outline-gray-1 border-t border-outline-gray-1">
              <div v-for="item in order.items" :key="item.item_code" class="flex items-center gap-3 px-4 py-3">
                <Thumb :image="item.image" size="size-10" />
                <div class="min-w-0 flex-1">
                  <p class="line-clamp-2 text-base text-ink-gray-8">{{ item.title }}</p>
                  <p class="mt-1 truncate text-sm text-ink-gray-5">
                    <span v-if="item.option">{{ item.option }} · </span><span v-if="item.size">{{ item.size }} · </span>{{ item.item_code }}
                  </p>
                  <p class="mt-1 text-sm text-ink-gray-5 tabular-nums sm:hidden">
                    {{ money(item.rate) }} × {{ item.qty }}
                  </p>
                  <p
                    v-for="(discount, index) in item.discounts"
                    :key="`${index}-${discount.label}`"
                    class="mt-1 flex items-center gap-1 truncate text-sm text-ink-gray-6"
                  >
                    <span class="lucide-tag size-3.5 shrink-0" aria-hidden="true" />
                    {{ discount.label }} · {{ discountMoney(discount.amount) }}
                  </p>
                </div>
                <span class="w-28 text-end text-base text-ink-gray-5 tabular-nums max-sm:hidden">
                  {{ money(item.rate) }} × {{ item.qty }}
                </span>
                <span class="shrink-0 text-end text-base text-ink-gray-8 tabular-nums sm:w-24">
                  {{ money(item.amount) }}
                </span>
              </div>
            </div>

            <EmptyState v-if="!order.items.length" compact icon="lucide-package" :title="__('No items on this order')" />

            <div class="space-y-1.5 border-t border-outline-gray-1 px-4 py-3">
              <div class="flex justify-between text-base text-ink-gray-6">
                <span>{{ __('Subtotal') }}</span><span class="tabular-nums">{{ money(order.total) }}</span>
              </div>
              <div
                v-for="(discount, index) in order.order_discounts"
                :key="`${index}-${discount.label}`"
                class="flex justify-between gap-3 text-base text-ink-gray-6"
              >
                <span class="min-w-0 truncate">
                  {{ __('Discount') }}<span v-if="discount.label" class="text-ink-gray-5"> · {{ discount.label }}</span>
                </span>
                <span class="shrink-0 tabular-nums">{{ discountMoney(discount.amount) }}</span>
              </div>
              <div class="flex justify-between gap-3 text-base text-ink-gray-6">
                <!-- The service the shopper chose and paid for: an amount alone does not tell
                     whoever packs this which delivery option to book. -->
                <span class="min-w-0 truncate">
                  {{ __('Shipping') }}<span v-if="order.delivery_option" class="text-ink-gray-5">
                    · {{ order.delivery_option }}</span
                  >
                </span>
                <span class="shrink-0 tabular-nums">{{ shippingBeforeDiscount ? money(shippingBeforeDiscount) : __('Free') }}</span>
              </div>
              <div
                v-for="(discount, index) in order.shipping_discounts"
                :key="`${index}-${discount.label}`"
                class="flex justify-between gap-3 text-base text-ink-gray-6"
              >
                <span class="min-w-0 truncate">
                  {{ __('Shipping discount') }}<span class="text-ink-gray-5"> · {{ discount.label }}</span>
                </span>
                <span class="shrink-0 tabular-nums">{{ discountMoney(discount.amount) }}</span>
              </div>
              <div v-if="order.cod_charge" class="flex justify-between text-base text-ink-gray-6">
                <span>{{ __('Cash on delivery charge') }}</span><span class="tabular-nums">{{ money(order.cod_charge) }}</span>
              </div>
              <div class="flex justify-between text-base text-ink-gray-6">
                <span>{{ __('Tax') }}</span><span class="tabular-nums">{{ money(order.tax) }}</span>
              </div>
              <div
                v-for="fee in order.plugin_fees"
                :key="fee.description"
                class="flex justify-between text-base text-ink-gray-6"
              >
                <span>{{ fee.description }}</span><span class="tabular-nums">{{ money(fee.amount) }}</span>
              </div>
              <div class="flex justify-between pt-1 text-base-semibold text-ink-gray-9">
                <span>{{ __('Total') }}</span><span class="tabular-nums">{{ money(order.grand_total) }}</span>
              </div>
            </div>
        </section>

        <!-- Below lg there is no right rail, so the same panel stacks under the
             items rather than the order losing its customer entirely. -->
        <section class="rounded-5 border border-outline-gray-1 lg:hidden">
          <OrderCustomerPanel :order="order" />
        </section>

        <div v-if="cards.length && !hasRail" class="space-y-6">
          <PluginSlot :entries="cards" :record="record" frame="stack" @reload="reloadPlugins" />
        </div>
      </div>
        </PageBody>
      </ScrollArea>

      <aside class="hidden w-[19rem] shrink-0 flex-col border-s border-outline-gray-1 lg:flex">
        <ScrollArea v-scroll-fade class="min-h-0 flex-1">
          <OrderCustomerPanel :order="order" />
          <PluginSlot v-if="hasRail" :entries="cards" :record="record" frame="rail" @reload="reloadPlugins" />
        </ScrollArea>
      </aside>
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
      back-to="/orders"
      :breadcrumbs="[{ label: __('Orders'), route: '/orders' }, { label: route.params.id }]"
    />

    <div class="flex min-h-0 flex-1 overflow-hidden">
      <ScrollArea v-scroll-fade class="min-w-0 flex-1">
        <PageBody width="narrow">
          <div class="flex flex-wrap items-center gap-2">
            <Skeleton class="h-5 w-20 rounded-4" />
            <Skeleton class="h-4 w-32 rounded-4" />
          </div>

          <Skeleton class="mt-6 h-12 w-full rounded-4" />

          <div class="mt-5 space-y-6">
            <section class="rounded-5 border border-outline-gray-1">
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

              <div class="space-y-1.5 border-t border-outline-gray-1 px-4 py-3">
                <div v-for="placeholder in 4" :key="placeholder" class="flex justify-between">
                  <Skeleton class="h-4 w-24 rounded-4" />
                  <Skeleton class="h-4 w-16 rounded-4" />
                </div>
              </div>
            </section>
          </div>
        </PageBody>
      </ScrollArea>

      <aside class="hidden w-[19rem] shrink-0 flex-col gap-4 border-s border-outline-gray-1 p-4 lg:flex">
        <Skeleton class="h-4 w-24 rounded-4" />
        <Skeleton class="h-4 w-40 rounded-4" />
        <Skeleton class="h-24 w-full rounded-4" />
        <Skeleton class="h-24 w-full rounded-4" />
      </aside>
    </div>
  </template>

  <!-- The request has settled with nothing to show. Without this branch a bad id
       or a refusal falls through every branch above and paints an empty screen. -->
  <template v-else>
    <AppPageHeader
      :title="route.params.id"
      back-to="/orders"
      :breadcrumbs="[{ label: __('Orders'), route: '/orders' }, { label: route.params.id }]"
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

