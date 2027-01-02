<script setup>
import { computed } from 'vue'
import { Button, ScrollArea, Skeleton } from 'frappe-ui'
import { AreaChart, BarChart } from 'frappe-ui/charts'
import { List, ListCell, ListHeader, ListHeaderCell, ListRow, ListRows } from 'frappe-ui/list'
import ReportHeader from '../../components/ReportHeader.vue'
import ReportStats from '../../components/ReportStats.vue'
import PageBody from '../../components/PageBody.vue'
import EmptyState from '../../components/EmptyState.vue'
import ListSkeleton from '../../components/ListSkeleton.vue'
import { useAdminRead } from '../../data/api'
import { errorMessage } from '../../data/errors'
import { hasValues, reportParams, REPORT_RANGES } from '../../data/analytics'
import { compactMoney, count, money } from '../../data/format'
import { ia } from '../../ia/store'
import { __ } from '../../data/translation'

import { useListQuery } from '../../utils/useListQuery'

const { range, compare } = useListQuery({ range: 'Last 12 months', compare: true })
if (!Object.hasOwn(REPORT_RANGES, range.value)) range.value = 'Last 12 months'

// A draft Cash on Delivery order counts as revenue (is_webshop_order), as on Home and the Orders list.
const reportRequest = useAdminRead('analytics.get_revenue_report', {
  params: () => reportParams(range.value),
  refetch: true,
})

const period = computed(() => reportRequest.data?.period)
const ordersLink = computed(() => ({
  path: '/orders',
  query: { filters: JSON.stringify([
    ['transaction_date', '>=', period.value?.from],
    ['transaction_date', '<=', period.value?.to],
  ]) },
}))
const months = computed(() => reportRequest.data?.months ?? [])
const totals = computed(() => reportRequest.data?.stats ?? {})
const discounts = computed(() => reportRequest.data?.discounts ?? { given: 0, orders: 0, top: [] })
const giftCards = computed(() => reportRequest.data?.gift_cards ?? null)

const giftCardStats = computed(() => {
  if (!giftCards.value) return []
  return [
    { key: 'sold', label: __('Sold'), value: compactMoney(giftCards.value.sold ?? 0) },
    { key: 'manually_issued', label: __('Manually issued'), value: compactMoney(giftCards.value.manually_issued ?? 0) },
    { key: 'redeemed', label: __('Redeemed'), value: compactMoney(giftCards.value.redeemed ?? 0) },
    {
      key: 'outstanding_liability',
      label: __('Outstanding liability'),
      value: compactMoney(giftCards.value.outstanding_liability ?? 0),
      note: __('Current balance'),
    },
    { key: 'recognized_breakage', label: __('Recognized breakage'), value: compactMoney(giftCards.value.recognized_breakage ?? 0) },
  ]
})

function delta(stat) {
  if (!stat || !stat.previous) return null
  return Math.round(((stat.value - stat.previous) / stat.previous) * 1000) / 10
}

function deltaLabel(stat) {
  const change = delta(stat)
  return change == null ? null : `${change >= 0 ? '+' : ''}${change}%`
}

const stats = computed(() => {
  const revenue = totals.value.revenue
  const orders = totals.value.orders
  const aov = totals.value.aov
  const refunds = totals.value.refunds
  return [
    { label: __('Gross order value'), value: compactMoney(revenue?.value ?? 0), delta: deltaLabel(revenue), up: (delta(revenue) ?? 0) >= 0 },
    { label: __('Orders'), value: count(orders?.value), delta: deltaLabel(orders), up: (delta(orders) ?? 0) >= 0 },
    { label: __('Avg. order value'), value: money(aov?.value ?? 0), delta: deltaLabel(aov), up: (delta(aov) ?? 0) >= 0 },
    { label: __('Refunded'), value: compactMoney(refunds?.value ?? 0), delta: deltaLabel(refunds), up: (delta(refunds) ?? 0) <= 0 },
  ]
})

const rows = computed(() =>
  [...months.value].reverse().map((row) => ({ ...row, net: row.revenue - row.refunds })),
)

const hasMonthlyActivity = computed(() => hasValues(months.value, 'revenue', 'orders', 'discounts', 'refunds'))

// Every panel on this report is empty for the same reason — the chosen window holds no orders —
// so they say it in one voice.
const noRevenueState = {
  icon: 'lucide-chart-line',
  title: __('No revenue in this period'),
  description: __('Try a wider date range.'),
}
</script>

<template>
  <ReportHeader :title="__('Sales')" v-model:range="range" v-model:compare="compare" />

  <PageBody width="narrow">
    <div>
      <h1 class="text-2xl text-ink-gray-9">{{ __('Sales') }}</h1>
      <p class="mt-1 text-p-base text-ink-gray-6">
        {{ __('{0} · Order value includes unconfirmed orders. Refunds follow the order date.', [reportRequest.data?.period?.label ?? __(range)]) }}
      </p>
    </div>

    <RouterLink v-if="period" :to="ordersLink" class="mt-2 inline-flex items-center gap-1 text-sm font-medium text-ink-gray-8 hover:underline">
      {{ __('View orders in this period') }} <span class="lucide-arrow-up-right size-3.5" aria-hidden="true" />
    </RouterLink>
    <ReportStats
      v-if="!(reportRequest.error && !reportRequest.data)"
      class="mt-5"
      :stats="stats"
      :compare="compare"
      :loading="reportRequest.loading && !reportRequest.data"
    />

    <section v-if="reportRequest.data?.gift_cards" class="mt-6">
      <div class="flex flex-wrap items-baseline justify-between gap-2">
        <h2 class="text-lg-semibold text-ink-gray-8">{{ __('Gift cards') }}</h2>
        <span class="text-sm text-ink-gray-5">{{ __('Liability activity, excluded from merchandise sales') }}</span>
      </div>
      <ReportStats class="mt-2.5" :stats="giftCardStats" wide-from="lg" />
    </section>

    <!-- A failed read is not an empty period: say so once, with a retry, instead of empty charts. -->
    <EmptyState
      v-if="reportRequest.error && !reportRequest.data"
      class="mt-6"
      icon="lucide-triangle-alert"
      :title="__('Revenue report could not be loaded')"
      :description="errorMessage(reportRequest.error)"
    >
      <Button :label="__('Try again')" variant="subtle" theme="gray" :loading="reportRequest.loading" @click="reportRequest.reload()" />
    </EmptyState>

    <template v-else>
      <!-- The skeleton, the empty state and the plot share one height, so a card keeps its size while it
           loads and when a new range empties it or fills it. -->
      <section class="mt-6 rounded-5 border border-outline-gray-1 p-4">
        <h2 class="text-lg-semibold text-ink-gray-8">{{ __('Revenue over time') }}</h2>
        <Skeleton v-if="reportRequest.loading && !months.length" class="h-72 w-full rounded-4" />
        <EmptyState v-else-if="!hasValues(months, 'revenue')" class="h-72" compact v-bind="noRevenueState" />
        <div v-else class="h-72">
          <AreaChart :data="months" x="label" :y="['revenue']" palette="categorical" />
        </div>
      </section>

      <div class="mt-6 grid gap-6 lg:grid-cols-2">
        <section class="rounded-5 border border-outline-gray-1 p-4">
          <div class="flex flex-wrap items-baseline justify-between gap-x-3">
            <h2 class="text-lg-semibold text-ink-gray-8">{{ __('Discounts given') }}</h2>
            <span v-if="discounts.orders" class="text-sm text-ink-gray-5 tabular-nums">
              {{
                discounts.orders === 1
                  ? __('{0} on 1 order', [money(discounts.given)])
                  : __('{0} on {1} orders', [money(discounts.given), discounts.orders])
              }}
            </span>
          </div>
          <Skeleton v-if="reportRequest.loading && !months.length" class="h-56 w-full rounded-4" />
          <EmptyState v-else-if="!hasValues(months, 'discounts')" class="h-56" compact icon="lucide-ticket-percent" :title="__('No discounts in this period')" />
          <div v-else class="h-56">
            <BarChart :data="months" x="label" :y="['discounts']" />
          </div>
        </section>
        <section class="rounded-5 border border-outline-gray-1 p-4">
          <h2 class="text-lg-semibold text-ink-gray-8">{{ __('Average order value') }}</h2>
          <Skeleton v-if="reportRequest.loading && !months.length" class="h-56 w-full rounded-4" />
          <EmptyState v-else-if="!hasValues(months, 'aov')" class="h-56" compact v-bind="noRevenueState" />
          <div v-else class="h-56">
            <BarChart :data="months" x="label" :y="['aov']" />
          </div>
        </section>
      </div>

      <section class="mt-6 rounded-5 border border-outline-gray-1">
        <h2 class="px-4 py-3 text-lg-semibold text-ink-gray-8">{{ __('Top discounts') }}</h2>
        <div class="px-2 pb-2">
          <List :columns="['minmax(0,1fr)', '6rem', '8rem']" :row-height="Math.max(ia.density, 44)">
            <ListHeader>
              <ListHeaderCell>{{ __('Discount') }}</ListHeaderCell>
              <ListHeaderCell>{{ __('Orders') }}</ListHeaderCell>
              <ListHeaderCell>{{ __('Given') }}</ListHeaderCell>
            </ListHeader>
            <ListSkeleton v-if="reportRequest.loading && !reportRequest.data" :columns="3" />
            <ListRows v-else :items="discounts.top" row-key="label" v-slot="{ item }">
              <ListRow :value="item.label">
                <ListCell><span class="truncate text-base text-ink-gray-8">{{ item.label }}</span></ListCell>
                <ListCell><span class="text-base text-ink-gray-6 tabular-nums">{{ item.orders }}</span></ListCell>
                <ListCell><span class="text-base text-ink-gray-7 tabular-nums">{{ money(item.given) }}</span></ListCell>
              </ListRow>
            </ListRows>
          </List>
          <EmptyState
            v-if="!reportRequest.loading && !reportRequest.error && !discounts.top.length"
            compact
            icon="lucide-ticket-percent"
            :title="__('No discounts in this period')"
            :description="__('Orders that use a code or an automatic discount show up here.')"
          />
        </div>
      </section>

      <section class="mt-6 rounded-5 border border-outline-gray-1">
        <h2 class="px-4 py-3 text-lg-semibold text-ink-gray-8">{{ reportParams(range).days ? __('By day') : __('By month') }}</h2>
        <ScrollArea orientation="horizontal" viewport-class="px-2 pb-2">
          <List
            class="min-w-[46rem]"
            :columns="['minmax(6rem,1fr)', '8rem', '6rem', '7rem', '7rem', '8rem']"
            :row-height="Math.max(ia.density, 44)"
          >
            <ListHeader>
              <ListHeaderCell>{{ reportParams(range).days ? __('Date') : __('Month') }}</ListHeaderCell>
              <ListHeaderCell>{{ __('Revenue') }}</ListHeaderCell>
              <ListHeaderCell>{{ __('Orders') }}</ListHeaderCell>
              <ListHeaderCell>{{ __('Discounts') }}</ListHeaderCell>
              <ListHeaderCell>{{ __('Refunds') }}</ListHeaderCell>
              <ListHeaderCell>{{ __('Net') }}</ListHeaderCell>
            </ListHeader>
            <ListSkeleton v-if="reportRequest.loading && !rows.length" :columns="6" />
            <ListRows v-else-if="hasMonthlyActivity" :items="rows" row-key="month" v-slot="{ item }">
              <ListRow :value="item.month">
                <ListCell><span class="text-base text-ink-gray-8">{{ item.label }}</span></ListCell>
                <ListCell><span class="text-base text-ink-gray-7 tabular-nums">{{ money(item.revenue) }}</span></ListCell>
                <ListCell><span class="text-base text-ink-gray-6 tabular-nums">{{ item.orders }}</span></ListCell>
                <ListCell><span class="text-base text-ink-gray-6 tabular-nums">{{ money(item.discounts) }}</span></ListCell>
                <ListCell>
                  <!-- Red is a warning, so a month with no refunds stays gray. -->
                  <span
                    class="text-base tabular-nums"
                    :class="item.refunds ? 'text-ink-red-6' : 'text-ink-gray-6'"
                  >{{ money(item.refunds) }}</span>
                </ListCell>
                <ListCell><span class="text-base text-ink-gray-8 tabular-nums">{{ money(item.net) }}</span></ListCell>
              </ListRow>
            </ListRows>
          </List>
          <EmptyState v-if="!reportRequest.loading && !hasMonthlyActivity" compact v-bind="noRevenueState" />
        </ScrollArea>
      </section>
    </template>
  </PageBody>
</template>
