<script setup>
import { listRoute } from '../utils/useListQuery'
import { computed, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { useResizeObserver } from '@vueuse/core'
import { usePageQuery } from '../utils/pageWidth'
import { Badge, Breadcrumbs, Button, Dropdown, ScrollArea, Skeleton, Tooltip, dayjs } from 'frappe-ui'
import { BarChart } from 'frappe-ui/charts'
import AppPageHeader from '../components/AppPageHeader.vue'
import PageBody from '../components/PageBody.vue'
import ReportStats from '../components/ReportStats.vue'
import StatusBadge from '../components/StatusBadge.vue'
import Thumb from '../components/Thumb.vue'
import EmptyState from '../components/EmptyState.vue'
import PluginActionDialog from '../components/PluginActionDialog.vue'
import PluginSlot from '../components/PluginSlot.vue'
import RecordActivity from '../components/RecordActivity.vue'
import CustomerContact from '../components/customer/CustomerContact.vue'
import CustomerPanel from '../components/customer/CustomerPanel.vue'
import CustomerB2BCard from '../components/customer/CustomerB2BCard.vue'
import { chartMonths, firstNameOf, lifecycleOf, orderCountNote } from '../components/customer/customerView'
import OrderPaymentStatus from '../components/order/OrderPaymentStatus.vue'
import { useAdminRead } from '../data/api'
import { b2bEnabled } from '../data/boot'
import { erpnextLink } from '../data/erpnext'
import { emailCustomer } from '../data/recordEmail'
import { errorMessage } from '../data/errors'
import { count, discountMoney, longDate, money, moneyIn, shortDate } from '../data/format'
import { activeCustomerBalanceByCurrency, compactMaskedCode, giftCardStatusKey } from '../data/giftCards'
import { giftCardRoute, orderRoute, productRoute } from '../ia/routes'
import { useRecordPlugins } from '../data/recordPlugins'
import { __ } from '../data/translation'
import { useIsMobile } from '../utils/useIsMobile'

const route = useRoute()

const customerRequest = useAdminRead('customers.get_customer', {
  params: () => ({ customer: route.params.id }),
  refetch: true,
})

const customer = computed(() => customerRequest.data)
const theirOrders = computed(() => customer.value?.recent_orders ?? [])
const topProducts = computed(() => customer.value?.top_products ?? [])
const discountUses = computed(() => customer.value?.discount_uses ?? [])
const hasOrders = computed(() => Boolean(customer.value?.orders))

const customerGiftCardsRequest = useAdminRead('gift_cards.get_gift_cards', {
  params: () => ({ customer: route.params.id, page_length: 10 }),
  refetch: true,
  quiet: true,
})
const customerGiftCards = computed(() => customerGiftCardsRequest.data?.gift_cards ?? [])
const customerGiftCardsTotal = computed(() => customerGiftCardsRequest.data?.total ?? 0)
const activeGiftCardBalanceText = computed(() => {
  const serverBalances = customerGiftCardsRequest.data?.customer_active_balances
  const balances = Array.isArray(serverBalances)
    ? serverBalances
    : activeCustomerBalanceByCurrency(customerGiftCards.value)
  if (!balances.length) return ''
  return balances.map(({ currency, amount }) => moneyIn(amount, currency)).join(' + ')
})
// Set once per customer from the profile payload, so the card never jumps on load or after approval.
const wholesaleOnTop = ref(false)
watch(
  () => customer.value?.id,
  () => {
    const b2b = customer.value?.b2b_status
    wholesaleOnTop.value = b2b === 'Pending' || (b2b === 'Approved' && !hasOrders.value)
  },
  { immediate: true },
)

const loadFailure = computed(() =>
  customerRequest.error
    ? {
        icon: 'lucide-triangle-alert',
        title: __('Could not load this customer'),
        description: errorMessage(customerRequest.error),
      }
    : {
        icon: 'lucide-search-x',
        title: __('Customer not found'),
        description: __('No customer matches {0}. They may have been deleted or merged.', [route.params.id]),
      },
)

const lifecycle = computed(() => {
  const { last_order } = customer.value
  return lifecycleOf(customer.value, last_order ? dayjs().diff(dayjs(last_order), 'day') : null)
})

// Each tile's second line says what its number means, so no tile carries a blank line. The Orders
// note lists the parts of its count; cancelled orders are listed below but kept out of every figure.
const stats = computed(() => {
  const record = customer.value
  return [
    {
      label: __('Orders'),
      value: count(record.orders),
      note: record.spent === undefined ? null : orderCountNote(record),
      subnote: record.cancelled_orders ? __('Plus {0} cancelled', [record.cancelled_orders]) : null,
    },
    ...(record.spent === undefined ? [] : [
      { label: __('Spent'), value: money(record.spent), note: __('After refunds') },
      {
        label: __('Avg order'),
        value: record.paid_orders ? money(record.average_order) : '—',
        note: record.paid_orders ? __('Per order with net receipts') : __('No paid orders'),
      },
    ]),
    { label: __('Last order'), value: shortDate(record.last_order), note: record.last_order && dayjs(record.last_order).isSame(dayjs(), 'day') ? __('Today') : null },
  ]
})

const spentByMonth = computed(() => chartMonths(customer.value?.spent_by_month ?? []))

const sinceLine = computed(() =>
  [__('Customer since {0}', [longDate(customer.value.since)]), customer.value.city].filter(Boolean).join(' · '),
)

const firstName = computed(() => firstNameOf(customer.value.name) || customer.value.name)

function emailThem() {
  emailCustomer('Customer', customer.value.id, customer.value.email)
}

// The note saves itself; the record keeps the saved text so the rail shows it if it remounts.
function onNoteSaved(note) {
  customer.value.note = note
}

const { cards, actionGroup, openAction, record, reload: reloadPlugins } = useRecordPlugins(
  'customer',
  'Customer',
  () => route.params.id,
  { onReload: () => customerRequest.reload() },
)

const moreActions = computed(() =>
  [
    {
      group: __('Customer'),
      options: [
        {
          label: __('Email customer'),
          icon: 'lucide-mail',
          condition: () => Boolean(customer.value?.email),
          onClick: emailThem,
        },
      ],
    },
    actionGroup.value,
    // The full record in ERPNext is a last resort for a small shop owner, so it comes last.
    {
      group: 'ERPNext',
      hideLabel: true,
      options: [
        {
          label: __('Open in ERPNext'),
          icon: 'lucide-external-link',
          onClick: () => window.open(erpnextLink('Customer', customer.value.id), '_blank', 'noopener'),
        },
      ],
    },
  ].filter(Boolean),
)

// A cancelled order took no money, so "Not charged" beside its Cancelled badge says nothing new.
const showsPayment = (order) => order.payment_state &&
  !(order.state.key === 'cancelled' && order.payment_state.key === 'not_charged')

const isMobile = useIsMobile()
const phoneTitle = ref(null)
const isTitleCut = ref(false)
useResizeObserver(phoneTitle, ([entry]) => (isTitleCut.value = entry.target.scrollWidth > entry.target.clientWidth))
// The rail needs xl: at lg the main column would be too narrow for an order row, as on Order detail.
const hasRail = usePageQuery('(min-width: 1280px)')
// Set once per customer, so saving a first note in the lower panel does not move the box being typed in.
const hasNoteOnTop = ref(false)
watch(() => customer.value?.id, () => (hasNoteOnTop.value = Boolean(customer.value?.note)), { immediate: true })
const foldPart = computed(() => {
  if (!isMobile.value) return 'all'
  return hasNoteOnTop.value ? 'note' : null
})
const breadcrumbs = computed(() => [{ label: __('Customers'), route: listRoute('/customers') }, { label: customer.value.name }])

// The rows are the top few products, so the caption says when the unit total covers more than them.
const mostBoughtCaption = computed(() => {
  const { units, product_count: productCount } = customer.value
  const allTime = __('{0} all time', [unitCount(units)])
  if (productCount <= topProducts.value.length) return allTime
  return __('Top {0} of {1} products · {2}', [topProducts.value.length, productCount, allTime])
})

// Recent orders holds the newest few (customers.CUSTOMER_ORDER_LIMIT); the Orders list, filtered to
// this customer, holds every one of them, cancelled ones too.
const placedOrders = computed(() => customer.value.orders + customer.value.cancelled_orders)
const allOrdersRoute = computed(() => ({
  path: '/orders',
  query: { filters: JSON.stringify([['customer', '=', customer.value.id]]) },
}))

const unitCount = (value) => (value === 1 ? __('1 unit') : __('{0} units', [count(value)]))
</script>

<template>
  <template v-if="customer">
    <AppPageHeader :title="customer.name" :back-to="listRoute('/customers')">
      <template #title>
        <!-- A phone has no breadcrumbs, and a long name must ellipsise rather than push More actions
             onto a second row: max-w-48 leaves the back button, the badge and the menu their room. -->
        <h1
          v-if="isMobile"
          ref="phoneTitle"
          class="max-w-48 truncate text-lg-semibold text-ink-gray-8"
          dir="auto"
          :title="customer.name"
        >
          {{ customer.name }}
        </h1>
        <Breadcrumbs v-else class="min-w-0" :items="breadcrumbs" />
        <Tooltip v-if="hasOrders && lifecycle" :text="lifecycle.hint">
          <!-- Focusable, so a keyboard reaches the rule behind the badge as a pointer does. -->
          <Badge
            class="ms-1 shrink-0 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-outline-gray-3"
            :label="lifecycle.label"
            theme="gray"
            variant="subtle"
            tabindex="0"
          />
        </Tooltip>
      </template>
      <template #actions>
        <Dropdown :options="moreActions" align="end">
          <Button icon="lucide-ellipsis" :label="__('More actions')" />
        </Dropdown>
      </template>
    </AppPageHeader>

    <!-- Two panes, each with its own scroll: the customer's orders are read down the left,
         and how to reach them stays put on the right. -->
    <div class="flex min-h-0 flex-1 overflow-hidden">
      <ScrollArea v-scroll-fade class="min-w-0 flex-1">
        <PageBody width="narrow">
          <!-- The name shows once: the body repeats it only when the phone header cuts it short. -->
          <p v-if="isMobile && isTitleCut" class="mb-1 break-words text-xl-semibold text-ink-gray-9" dir="auto">{{ customer.name }}</p>
          <p class="text-base text-ink-gray-6 tabular-nums">{{ sinceLine }}</p>
          <!-- Below xl there is no rail, so how to reach the customer sits under their name. -->
          <CustomerContact v-if="!hasRail" class="mt-2" :customer="customer" inline />

          <div class="mt-4 flex flex-col gap-6">
            <ReportStats v-if="hasOrders" :stats="stats" wide-from="lg" />

            <section v-else-if="customer.orders !== undefined" class="rounded-5 border border-outline-gray-1">
              <EmptyState
                icon="lucide-shopping-bag"
                :title="__('{0} has not ordered yet', [firstName])"
                :description="__('Their orders, spending, and favourite products will show here.')"
                compact
              >
                <Button
                  v-if="customer.email"
                  class="mt-1.5"
                  :label="__('Email {0}', [firstName])"
                  icon-left="lucide-mail"
                  @click="emailThem"
                />
              </EmptyState>
            </section>

            <!-- Below xl there is no rail: the address, note and facts fold in right after the stats, as on Order detail.
                 A phone keeps only a written note here, so Recent orders starts on the first screen. -->
            <section v-if="!hasRail && foldPart" class="rounded-5 border border-outline-gray-1">
              <CustomerPanel :key="customer.id" :customer="customer" :part="foldPart" stacked @note-saved="onNoteSaved" />
            </section>

            <section v-if="spentByMonth.length" class="rounded-5 border border-outline-gray-1 p-4">
              <div class="flex items-baseline justify-between">
                <h2 class="text-lg-semibold text-ink-gray-8">{{ __('Spent by month') }}</h2>
                <span class="text-sm text-ink-gray-6">{{ __('Last {0} months', [spentByMonth.length]) }}</span>
              </div>
              <div class="mt-2 h-40">
                <BarChart :data="spentByMonth" x="label" :y="['spent']" palette="categorical" />
              </div>
            </section>

            <section v-if="theirOrders.length">
              <h2 class="text-lg-semibold text-ink-gray-8">{{ __('Recent orders') }}</h2>
              <ul class="mt-2 divide-y divide-outline-gray-1 rounded-5 border border-outline-gray-1">
                <li v-for="order in theirOrders" :key="order.name">
                  <!-- Below xl the badges take a second line, so the order number is never squeezed. -->
                  <router-link
                    :to="orderRoute(order.name)"
                    class="flex flex-wrap items-center gap-x-4 gap-y-1.5 rounded-4 px-4 py-2.5 hover:bg-surface-gray-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-outline-gray-3"
                  >
                    <div class="min-w-0 flex-1">
                      <p class="truncate text-base text-ink-gray-8 tabular-nums">{{ order.name }}</p>
                      <p class="mt-0.5 text-sm text-ink-gray-6 tabular-nums">
                        {{ shortDate(order.placed_on) }} · {{ unitCount(order.item_count) }}
                      </p>
                    </div>
                    <div class="order-last flex basis-full flex-wrap items-center gap-2 text-sm xl:order-none xl:basis-auto">
                      <span v-if="order.remaining" class="font-medium tabular-nums text-ink-amber-7">
                        {{ __('{0} still due', [moneyIn(order.remaining, order.currency)]) }}
                      </span>
                      <OrderPaymentStatus v-if="showsPayment(order)" :state="order.payment_state" />
                      <StatusBadge :status="order.state.key" :label="order.state.label" />
                    </div>
                    <p
                      class="shrink-0 text-end text-base tabular-nums"
                      :class="order.state.key === 'cancelled' ? 'text-ink-gray-6 line-through' : 'text-ink-gray-8'"
                    >
                      {{ moneyIn(order.total, order.currency) }}
                    </p>
                    <span class="lucide-chevron-right size-4 shrink-0 text-ink-gray-4 rtl:-scale-x-100" aria-hidden="true" />
                  </router-link>
                </li>
              </ul>
              <Button
                v-if="placedOrders > theirOrders.length"
                class="mt-2"
                variant="ghost"
                :label="__('View all orders')"
                :route="allOrdersRoute"
              />
            </section>

            <!-- Ranked by units kept from paid orders over the customer's whole history, one row per product. -->
            <section v-if="topProducts.length">
              <div class="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
                <h2 class="text-lg-semibold text-ink-gray-8">{{ __('Most bought') }}</h2>
                <span class="text-sm text-ink-gray-6 tabular-nums">{{ mostBoughtCaption }}</span>
              </div>
              <ul class="mt-2 divide-y divide-outline-gray-1 rounded-5 border border-outline-gray-1">
                <li v-for="product in topProducts" :key="product.product">
                  <router-link
                    :to="productRoute(product.product)"
                    class="flex items-center gap-3 rounded-4 px-4 py-2.5 hover:bg-surface-gray-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-outline-gray-3"
                  >
                    <Thumb :image="product.image" size="size-9" />
                    <div class="min-w-0 flex-1">
                      <p class="truncate text-base text-ink-gray-8">{{ product.name }}</p>
                      <p v-if="product.variants.length" class="mt-0.5 truncate text-sm text-ink-gray-6">
                        {{ product.variants.join(', ') }}
                      </p>
                    </div>
                    <div class="shrink-0 text-end">
                      <p class="text-base text-ink-gray-8 tabular-nums">{{ unitCount(product.units) }}</p>
                      <p class="mt-0.5 text-sm text-ink-gray-6 tabular-nums">{{ money(product.spend) }}</p>
                    </div>
                    <span class="lucide-chevron-right size-4 shrink-0 text-ink-gray-4 rtl:-scale-x-100" aria-hidden="true" />
                  </router-link>
                </li>
              </ul>
            </section>

            <section v-if="isMobile" class="rounded-5 border border-outline-gray-1">
              <CustomerPanel
                :key="customer.id"
                :customer="customer"
                :part="hasNoteOnTop ? 'details' : 'all'"
                stacked
                @note-saved="onNoteSaved"
              />
            </section>

            <section v-if="customerGiftCards.length">
              <div class="flex flex-wrap items-baseline justify-between gap-2">
                <h2 class="text-lg-semibold text-ink-gray-8">{{ __('Gift cards') }}</h2>
                <span v-if="activeGiftCardBalanceText" class="text-sm tabular-nums text-ink-gray-6">
                  {{ __('{0} active balance', [activeGiftCardBalanceText]) }}
                </span>
              </div>
              <ul class="mt-2 divide-y divide-outline-gray-1 rounded-5 border border-outline-gray-1">
                <li v-for="card in customerGiftCards" :key="card.name">
                  <router-link
                    :to="giftCardRoute(card.name)"
                    class="flex flex-wrap items-center gap-x-4 gap-y-1.5 rounded-4 px-4 py-2.5 hover:bg-surface-gray-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-outline-gray-3"
                  >
                    <div class="min-w-0 flex-1">
                      <p class="truncate text-base font-medium tabular-nums text-ink-gray-9" dir="ltr">
                        {{ compactMaskedCode(card) }}
                      </p>
                      <p class="mt-0.5 truncate text-sm tabular-nums text-ink-gray-6">
                        {{ card.name }}<template v-if="card.expires_on"> · {{ __('Expires {0}', [shortDate(card.expires_on)]) }}</template>
                      </p>
                    </div>
                    <StatusBadge :status="giftCardStatusKey(card.status)" />
                    <div class="shrink-0 text-end">
                      <p class="text-base font-medium tabular-nums text-ink-gray-9">
                        {{ moneyIn(card.balance, card.currency) }}
                      </p>
                      <p
                        v-if="Number(card.balance) !== Number(card.initial_value)"
                        class="text-xs tabular-nums text-ink-gray-5"
                      >
                        {{ __('of {0}', [moneyIn(card.initial_value, card.currency)]) }}
                      </p>
                    </div>
                    <span class="lucide-chevron-right size-4 shrink-0 text-ink-gray-4 rtl:-scale-x-100" aria-hidden="true" />
                  </router-link>
                </li>
              </ul>
              <Button
                v-if="customerGiftCardsTotal > customerGiftCards.length"
                class="mt-2"
                variant="ghost"
                :label="__('View all gift cards')"
                :route="{ path: '/gift-cards', query: { search: customer.name } }"
              />
            </section>

            <section v-if="discountUses.length">
              <div class="flex items-baseline justify-between">
                <h2 class="text-lg-semibold text-ink-gray-8">{{ __('Discounts used') }}</h2>
                <span class="text-sm text-ink-gray-6">{{ __('{0} saved all time', [money(customer.discount_saved)]) }}</span>
              </div>
              <ul class="mt-2 divide-y divide-outline-gray-1 rounded-5 border border-outline-gray-1">
                <li v-for="use in discountUses" :key="`${use.sales_order}-${use.code}-${use.title}`">
                  <router-link
                    :to="orderRoute(use.sales_order)"
                    class="flex items-center gap-4 rounded-4 px-4 py-2.5 hover:bg-surface-gray-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-outline-gray-3"
                  >
                    <div class="min-w-0 flex-1">
                      <p class="truncate text-base text-ink-gray-8">{{ use.code || use.title || __('Discount') }}</p>
                      <p class="mt-0.5 truncate text-sm text-ink-gray-6">
                        {{ use.sales_order }} · {{ shortDate(use.used_on) }}
                      </p>
                    </div>
                    <p class="shrink-0 text-end text-base text-ink-gray-8 tabular-nums">
                      {{ discountMoney(use.amount) }}
                    </p>
                    <span class="lucide-chevron-right size-4 shrink-0 text-ink-gray-4 rtl:-scale-x-100" aria-hidden="true" />
                  </router-link>
                </li>
              </ul>
            </section>

            <CustomerB2BCard
              v-if="b2bEnabled"
              :key="customer.id"
              :class="{ 'order-first': wholesaleOnTop }"
              :customer-id="customer.id"
              @changed="customerRequest.reload()"
            />

            <div v-if="cards.length && !hasRail" class="space-y-6">
              <PluginSlot :entries="cards" :record="record" frame="stack" @reload="reloadPlugins" />
            </div>

            <!-- Activity and its comment box close the page, as on Order and Product detail. -->
            <RecordActivity
              :key="customer.id"
              class="pt-2"
              doctype="Customer"
              :name="customer.id"
              :empty-label="__('No comments or emails yet.')"
            />
          </div>
        </PageBody>
      </ScrollArea>

      <aside v-if="hasRail" class="flex w-72 shrink-0 flex-col border-s border-outline-gray-1">
        <ScrollArea v-scroll-fade class="min-h-0 flex-1">
          <CustomerPanel :key="customer.id" :customer="customer" @note-saved="onNoteSaved" />
          <PluginSlot :entries="cards" :record="record" frame="rail" @reload="reloadPlugins" />
        </ScrollArea>
      </aside>
    </div>

    <PluginActionDialog v-model:entry="openAction" :record="record" @reload="reloadPlugins" />
  </template>

  <template v-else-if="customerRequest.loading">
    <AppPageHeader
      :title="route.params.id"
      :back-to="listRoute('/customers')"
      :breadcrumbs="[{ label: __('Customers'), route: listRoute('/customers') }, { label: route.params.id }]"
    />

    <div class="flex min-h-0 flex-1 overflow-hidden">
      <ScrollArea class="min-w-0 flex-1">
        <PageBody width="narrow">
          <Skeleton class="h-4 w-56 rounded-4" />
          <ReportStats class="mt-4" :stats="[{ label: __('Orders') }, { label: __('Spent') }, { label: __('Avg order') }, { label: __('Last order') }]" wide-from="lg" loading />

          <section class="mt-6">
            <Skeleton class="h-5 w-32 rounded-4" />
            <div class="mt-2 divide-y divide-outline-gray-1 rounded-5 border border-outline-gray-1">
              <div v-for="placeholder in 3" :key="placeholder" class="flex items-center gap-4 px-4 py-3">
                <div class="min-w-0 flex-1 space-y-2">
                  <Skeleton class="h-4 w-44 max-w-full rounded-4" />
                  <Skeleton class="h-3.5 w-24 max-w-full rounded-4" />
                </div>
                <Skeleton class="h-5 w-20 rounded-4" />
              </div>
            </div>
          </section>
        </PageBody>
      </ScrollArea>

      <aside v-if="hasRail" class="flex w-72 shrink-0 flex-col gap-4 border-s border-outline-gray-1 p-4">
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
      :back-to="listRoute('/customers')"
      :breadcrumbs="[{ label: __('Customers'), route: listRoute('/customers') }, { label: route.params.id }]"
    />

    <PageBody width="narrow">
      <EmptyState
        :icon="loadFailure.icon"
        :title="loadFailure.title"
        :description="loadFailure.description"
      >
        <Button :label="__('Back to customers')" variant="subtle" theme="gray" route="/customers" />
      </EmptyState>
    </PageBody>
  </template>
</template>
