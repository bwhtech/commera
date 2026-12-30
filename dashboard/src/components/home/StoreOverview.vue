<script setup>
import { computed } from 'vue'
import { Avatar, Button, ScrollArea, Skeleton } from 'frappe-ui'
import { LineChart } from 'frappe-ui/charts'
import { List, ListCell, ListHeader, ListHeaderCell, ListRow, ListRows } from 'frappe-ui/list'
import ReportStats from '../ReportStats.vue'
import StatusBadge from '../StatusBadge.vue'
import OrderPaymentStatus from '../order/OrderPaymentStatus.vue'
import Thumb from '../Thumb.vue'
import ListSkeleton from '../ListSkeleton.vue'
import EmptyState from '../EmptyState.vue'
import { useAdminRead } from '../../data/api'
import { hasValues } from '../../data/analytics'
import { errorMessage } from '../../data/errors'
import { compactMoney, count, initialOf, money, shortDate } from '../../data/format'
import { __ } from '../../data/translation'
import { ia } from '../../ia/store'
import { orderRoute, productRoute } from '../../ia/routes'

// get_overview carries no bestsellers or revenue trend, so two more calls add them.
const overviewRequest = useAdminRead('orders.get_overview')
const topProductsRequest = useAdminRead('catalog.get_top_products', { params: () => ({ limit: 4 }) })
const revenueRequest = useAdminRead('analytics.get_revenue_report', { params: () => ({ months: 12 }) })

const overview = computed(() => overviewRequest.data)

// ReportStats renders a fixed grid of whatever it is handed, so before the first answer arrives the
// strip still needs four entries to skeleton — an empty array would collapse it to nothing.
const kpiPlaceholders = Array.from({ length: 4 }, (tile, index) => ({ key: `placeholder-${index}` }))

const kpiTiles = computed(() => {
  const stats = overview.value?.stats ?? []
  if (!stats.length) return kpiPlaceholders
  return stats.map((stat) => ({
    key: stat.key,
    label: stat.label,
    value: stat.format === 'currency' ? money(stat.value) : count(stat.value),
    delta: stat.delta == null ? null : `${stat.delta >= 0 ? '+' : ''}${stat.delta}%`,
    up: stat.delta >= 0,
    note: stat.note,
  }))
})

// Only what is waiting. Pending payments stay out: Cash on Delivery reads as pending until the courier collects.
const attention = computed(() => {
  if (!overview.value) return []
  const toFulfil = overview.value.stats.find((stat) => stat.key === 'to_fulfil')
  // The panels below carry five rows each; these tiles count the whole store, so they read the
  // totals the endpoint sends rather than the length of the preview.
  const lowStockCount = overview.value.running_low_total
  const needsAttentionCount = overview.value.needs_attention_total
  const toFulfilCount = toFulfil?.value ?? 0
  return [
    {
      count: toFulfilCount,
      icon: 'lucide-package-open',
      title: toFulfilCount === 1 ? __('1 order to ship') : __('{0} orders to ship', [toFulfilCount]),
      note: toFulfil?.note,
      action: __('Ship orders'),
      to: '/orders?tab=to_ship',
    },
    {
      count: lowStockCount,
      icon: 'lucide-triangle-alert',
      title: lowStockCount === 1 ? __('1 variant low on stock') : __('{0} variants low on stock', [lowStockCount]),
      note: __('At or below five units'),
      action: __('Restock'),
      to: '/inventory',
    },
    {
      count: needsAttentionCount,
      icon: 'lucide-file-pen-line',
      title:
        needsAttentionCount === 1
          ? __('1 product needs attention')
          : __('{0} products need attention', [needsAttentionCount]),
      note: __('Missing a size before it can publish'),
      action: __('Open catalog'),
      to: '/products',
    },
  ].filter((row) => Number(row.count) !== 0)
})

const recentOrders = computed(() => overview.value?.recent_orders ?? [])
const topProducts = computed(() => topProductsRequest.data?.products ?? [])
const revenueByMonth = computed(() => revenueRequest.data?.months ?? [])
</script>

<template>
  <div>
    <ReportStats
      :stats="kpiTiles"
      compare
      :loading="overviewRequest.loading && !overview"
    />

    <slot name="after-stats" />

    <!-- One row, the least a settled store shows, so the block grows instead of pushing the chart down. -->
    <section v-if="overviewRequest.loading && !overview" class="mt-6" aria-hidden="true">
      <Skeleton class="h-5 w-36 rounded-4" />
      <div class="mt-2 rounded-5 border border-outline-gray-1">
        <div class="flex items-center gap-3 px-4 py-3">
          <Skeleton class="size-8 rounded-full" />
          <div class="min-w-0 flex-1">
            <Skeleton class="h-4 w-48 rounded-4" />
            <Skeleton class="mt-2 h-3.5 w-32 rounded-4" />
          </div>
          <Skeleton class="h-7 w-24 rounded-4" />
        </div>
      </div>
    </section>

    <section v-else-if="attention.length" class="mt-6">
      <h2 class="text-lg-semibold text-ink-gray-8">{{ __('Needs attention') }}</h2>
      <div class="mt-2 divide-y divide-outline-gray-1 rounded-5 border border-outline-gray-1">
        <div v-for="row in attention" :key="row.title" class="flex items-center gap-3 px-4 py-3">
          <span class="grid size-8 shrink-0 place-items-center rounded-full bg-surface-gray-2 text-ink-gray-6">
            <span :class="[row.icon, 'size-4']" aria-hidden="true" />
          </span>
          <div class="min-w-0 flex-1">
            <p class="truncate text-base text-ink-gray-8">{{ row.title }}</p>
            <p class="mt-1 truncate text-sm text-ink-gray-5" :title="row.note">{{ row.note }}</p>
          </div>
          <Button :label="row.action" :route="row.to" />
        </div>
      </div>
    </section>

    <!-- The skeleton, the empty state and the plot share one height, so a card keeps its size while it
         loads and when a new range empties it or fills it. -->
    <section class="mt-6 rounded-5 border border-outline-gray-1 p-4">
      <div class="flex items-center justify-between">
        <h2 class="text-lg-semibold text-ink-gray-8">{{ __('Revenue') }}</h2>
        <div class="flex items-center gap-2">
          <span class="text-sm text-ink-gray-5">{{ __('Last 12 months') }}</span>
          <Button
            variant="ghost"
            :label="__('Sales report')"
            icon-right="lucide-arrow-right rtl:-scale-x-100"
            route="/analytics/sales"
          />
        </div>
      </div>
      <Skeleton v-if="revenueRequest.loading && !revenueByMonth.length" class="h-72 w-full rounded-4" />
      <EmptyState
        v-else-if="revenueRequest.error && !revenueRequest.data"
        class="h-72"
        icon="lucide-triangle-alert"
        :title="__('Could not load revenue')"
        :description="errorMessage(revenueRequest.error)"
        compact
      >
        <Button :label="__('Try again')" variant="subtle" theme="gray" :loading="revenueRequest.loading" @click="revenueRequest.reload()" />
      </EmptyState>
      <EmptyState
        v-else-if="!hasValues(revenueByMonth, 'revenue')"
        class="h-72"
        icon="lucide-chart-line"
        :title="__('No revenue yet')"
        compact
      />
      <div v-else class="h-72">
        <LineChart :data="revenueByMonth" x="label" :y="['revenue']" palette="categorical" />
      </div>
    </section>

    <section class="mt-6 rounded-5 border border-outline-gray-1">
      <div class="flex items-center justify-between px-4 py-3">
        <h2 class="text-lg-semibold text-ink-gray-8">{{ __('Recent orders') }}</h2>
        <Button variant="ghost" :label="__('View all')" icon-right="lucide-arrow-right rtl:-scale-x-100" route="/orders" />
      </div>
      <ScrollArea orientation="horizontal" viewport-class="px-2 pb-2">
        <!-- A Badge does not shrink, so payment and shipping get a track each. Below 56rem the
             customer track starves (the rest are fixed at 43rem), so the wrapper scrolls instead. -->
        <List
          class="min-w-[56rem]"
          :columns="['11rem', '6rem', 'minmax(0,1fr)', '9rem', '10rem', '7rem']"
          :row-height="Math.max(ia.density, 48)"
        >
          <!-- gray-6: frappe-ui's gray-5 header is under AA for 13px text, as on Orders.vue. -->
          <ListHeader class="text-ink-gray-6">
            <ListHeaderCell>{{ __('Order') }}</ListHeaderCell>
            <ListHeaderCell>{{ __('Placed') }}</ListHeaderCell>
            <ListHeaderCell>{{ __('Customer') }}</ListHeaderCell>
            <ListHeaderCell>{{ __('Payment') }}</ListHeaderCell>
            <ListHeaderCell>{{ __('Shipping') }}</ListHeaderCell>
            <ListHeaderCell class="justify-end">{{ __('Total') }}</ListHeaderCell>
          </ListHeader>
          <!-- Four rows match the space the empty state below reserves. Keep the two heights in step. -->
          <ListSkeleton v-if="overviewRequest.loading && !recentOrders.length" :columns="6" :rows="4" />
          <ListRows v-else :items="recentOrders" row-key="name" v-slot="{ item }">
            <ListRow :route="orderRoute(item.name)" :value="item.name">
              <ListCell>
                <span class="truncate text-base text-ink-gray-7 tabular-nums">{{ item.name }}</span>
              </ListCell>
              <ListCell>
                <span class="text-base text-ink-gray-6 tabular-nums">{{ shortDate(item.placed_on) }}</span>
              </ListCell>
              <ListCell>
                <div class="flex min-w-0 items-center gap-2">
                  <Avatar :label="item.customer" size="sm">
                    <span class="flex size-full items-center justify-center">{{ initialOf(item.customer) }}</span>
                  </Avatar>
                  <span class="truncate text-base text-ink-gray-8">{{ item.customer }}</span>
                </div>
              </ListCell>
              <ListCell class="text-base">
                <OrderPaymentStatus :state="item.payment_state" />
              </ListCell>
              <ListCell>
                <StatusBadge :status="item.state.key" :label="item.state.label" />
              </ListCell>
              <ListCell>
                <span class="w-full text-end text-base text-ink-gray-8 tabular-nums">{{ money(item.total) }}</span>
              </ListCell>
            </ListRow>
          </ListRows>
        </List>
      </ScrollArea>

      <div v-if="!overviewRequest.loading && !recentOrders.length" class="grid min-h-48 place-items-center">
        <EmptyState
          v-if="overviewRequest.error && !overviewRequest.data"
          icon="lucide-triangle-alert"
          :title="__('Could not load recent orders')"
          :description="errorMessage(overviewRequest.error)"
          compact
        >
          <Button :label="__('Try again')" variant="subtle" theme="gray" :loading="overviewRequest.loading" @click="overviewRequest.reload()" />
        </EmptyState>
        <EmptyState
          v-else
          icon="lucide-shopping-bag"
          :title="__('No orders yet')"
          compact
        />
      </div>
    </section>

    <section class="mt-6 rounded-5 border border-outline-gray-1">
      <div class="flex items-center justify-between px-4 py-3">
        <h2 class="text-lg-semibold text-ink-gray-8">{{ __('Top products') }}</h2>
        <Button variant="ghost" :label="__('All products')" icon-right="lucide-arrow-right rtl:-scale-x-100" route="/products" />
      </div>
      <div class="divide-y divide-outline-gray-1 border-t border-outline-gray-1">
        <template v-if="topProductsRequest.loading && !topProducts.length">
          <div v-for="row in 4" :key="row" class="flex items-center gap-3 px-4 py-3">
            <Skeleton class="size-8 rounded-4" />
            <div class="min-w-0 flex-1">
              <Skeleton class="h-4 w-40 rounded-4" />
              <Skeleton class="mt-2 h-3.5 w-24 rounded-4" />
            </div>
            <Skeleton class="h-3.5 w-16 rounded-4" />
            <Skeleton class="h-4 w-16 rounded-4" />
          </div>
        </template>

        <template v-else-if="topProducts.length">
          <RouterLink
            v-for="product in topProducts"
            :key="product.name"
            :to="productRoute(product.name)"
            class="flex items-center gap-3 rounded-4 px-4 py-3 hover:bg-surface-gray-1"
          >
            <Thumb :image="product.image" size="size-8" />
            <div class="min-w-0 flex-1">
              <p class="truncate text-base text-ink-gray-8">{{ product.title }}</p>
              <p class="mt-1 text-sm text-ink-gray-5">
                {{ product.tracks_stock === false ? __('Not tracked') : __('{0} in stock', [product.stock]) }}
              </p>
            </div>
            <span class="w-20 text-end text-sm text-ink-gray-5 tabular-nums">{{ __('{0} sold', [product.units]) }}</span>
            <span class="w-24 text-end text-base text-ink-gray-7 tabular-nums">
              {{ compactMoney(product.revenue) }}
            </span>
          </RouterLink>
        </template>

        <!-- Holds most of the skeleton's height, so the section below barely moves for a store with no sales. -->
        <div v-else class="grid min-h-52 place-items-center">
          <EmptyState
            v-if="topProductsRequest.error && !topProductsRequest.data"
            icon="lucide-triangle-alert"
            :title="__('Could not load top products')"
            :description="errorMessage(topProductsRequest.error)"
            compact
          >
            <Button :label="__('Try again')" variant="subtle" theme="gray" :loading="topProductsRequest.loading" @click="topProductsRequest.reload()" />
          </EmptyState>
          <EmptyState
            v-else
            icon="lucide-package"
            :title="__('No sales yet')"
            compact
          />
        </div>
      </div>
    </section>
  </div>
</template>

