<script setup>
import { computed } from 'vue'
import { Button, Skeleton } from 'frappe-ui'
import { AreaChart, DonutChart, FunnelChart } from 'frappe-ui/charts'
import { List, ListCell, ListHeader, ListHeaderCell, ListRow, ListRows } from 'frappe-ui/list'
import ReportHeader from '../../components/ReportHeader.vue'
import ReportStats from '../../components/ReportStats.vue'
import PageBody from '../../components/PageBody.vue'
import EmptyState from '../../components/EmptyState.vue'
import ListSkeleton from '../../components/ListSkeleton.vue'
import { useAdminRead } from '../../data/api'
import { errorMessage } from '../../data/errors'
import { hasValues, reportParams, REPORT_RANGES } from '../../data/analytics'
import { count } from '../../data/format'
import { ia } from '../../ia/store'
import { __ } from '../../data/translation'

import { useListQuery } from '../../utils/useListQuery'

const { range, compare } = useListQuery({ range: 'Last 12 months', compare: true })
if (!Object.hasOwn(REPORT_RANGES, range.value)) range.value = 'Last 12 months'

// Shares the Desk analytics page's queries, so both agree on what a session or a conversion means.
const reportRequest = useAdminRead('analytics.get_storefront_report', {
  params: () => reportParams(range.value),
  refetch: true,
})

const report = computed(() => reportRequest.data)
const sessionsByMonth = computed(() => report.value?.sessions_by_month ?? [])
const channels = computed(() => report.value?.channels ?? [])
// This half-width chart clips a stage label to about seven characters, so the server's long ones are shortened.
const FUNNEL_STAGE_LABELS = {
  'Viewed Product': __('Viewed'),
  'Added to Cart': __('Added'),
  'Reached Checkout': __('Checkout', null, 'Storefront checkout'),
  Purchased: __('Bought'),
}

const funnel = computed(() =>
  (report.value?.funnel ?? []).map((row) => ({
    ...row,
    stage: FUNNEL_STAGE_LABELS[row.stage] ?? row.stage,
  })),
)
const topPages = computed(() => report.value?.top_pages ?? [])

function delta(stat) {
  if (!stat || !stat.previous) return null
  return Math.round((stat.value - stat.previous) * 10) / 10
}

function ratePointsLabel(stat) {
  const change = delta(stat)
  return change == null ? null : `${change >= 0 ? '+' : ''}${change}pt`
}

function countDeltaLabel(stat) {
  if (!stat || !stat.previous) return null
  const change = Math.round(((stat.value - stat.previous) / stat.previous) * 1000) / 10
  return `${change >= 0 ? '+' : ''}${change}%`
}

const stats = computed(() => {
  const stat = report.value?.stats ?? {}
  return [
    {
      label: __('Sessions'),
      value: count(stat.sessions?.value),
      delta: countDeltaLabel(stat.sessions),
      up: (stat.sessions?.value ?? 0) >= (stat.sessions?.previous ?? 0),
    },
    {
      label: __('Conversion'),
      value: `${stat.conversion_rate?.value ?? 0}%`,
      delta: ratePointsLabel(stat.conversion_rate),
      up: (stat.conversion_rate?.value ?? 0) >= (stat.conversion_rate?.previous ?? 0),
    },
    {
      label: __('Add to cart'),
      value: `${stat.add_to_cart_rate?.value ?? 0}%`,
      delta: ratePointsLabel(stat.add_to_cart_rate),
      up: (stat.add_to_cart_rate?.value ?? 0) >= (stat.add_to_cart_rate?.previous ?? 0),
    },
    {
      label: __('Checkout completion'),
      value: `${stat.checkout_completion_rate?.value ?? 0}%`,
      delta: ratePointsLabel(stat.checkout_completion_rate),
      up: (stat.checkout_completion_rate?.value ?? 0) >= (stat.checkout_completion_rate?.previous ?? 0),
    },
  ]
})
</script>

<template>
  <ReportHeader :title="__('Storefront')" v-model:range="range" v-model:compare="compare" />

  <PageBody width="narrow">
    <div>
      <h1 class="text-2xl text-ink-gray-9">{{ __('Storefront') }}</h1>
      <p class="mt-1 text-p-base text-ink-gray-6">
        {{ __('Who reaches the store, what they look at, where they drop out. {0}.', [reportRequest.data?.period?.label ?? __(range)]) }}
      </p>
    </div>

    <ReportStats
      class="mt-5"
      :stats="stats"
      :compare="compare"
      :loading="reportRequest.loading && !report"
    />

    <!-- A failed read is not an empty period: say so once, with a retry, instead of empty charts. -->
    <EmptyState
      v-if="reportRequest.error && !report"
      class="mt-6"
      icon="lucide-triangle-alert"
      :title="__('Storefront report could not be loaded')"
      :description="errorMessage(reportRequest.error)"
    >
      <Button :label="__('Try again')" variant="subtle" theme="gray" :loading="reportRequest.loading" @click="reportRequest.reload()" />
    </EmptyState>

    <template v-else>
      <!-- The skeleton, the empty state and the plot share one height, so a card keeps its size while it
           loads and when a new range empties it or fills it. -->
      <section class="mt-6 rounded-5 border border-outline-gray-1 p-4">
        <h2 class="text-lg-semibold text-ink-gray-8">{{ __('Sessions over time') }}</h2>
        <Skeleton v-if="reportRequest.loading && !sessionsByMonth.length" class="h-72 w-full rounded-4" />
        <EmptyState
          v-else-if="!hasValues(sessionsByMonth, 'sessions')"
          class="h-72"
          compact
          icon="lucide-chart-line"
          :title="__('No sessions in this period')"
          :description="__('Try a wider date range.')"
        />
        <div v-else class="h-72">
          <AreaChart :data="sessionsByMonth" x="label" :y="['sessions']" palette="categorical" />
        </div>
      </section>

      <!-- The funnel gets three fifths: an even split leaves a stage too narrow for the label "Checkout". -->
      <div class="mt-6 grid gap-6 lg:grid-cols-5">
        <section class="rounded-5 border border-outline-gray-1 p-4 lg:col-span-2">
          <h2 class="text-lg-semibold text-ink-gray-8">{{ __('Where they come from') }}</h2>
          <Skeleton v-if="reportRequest.loading && !channels.length" class="h-64 w-full rounded-4" />
          <EmptyState
            v-else-if="!hasValues(channels, 'sessions')"
            class="h-64"
            compact
            icon="lucide-chart-pie"
            :title="__('No traffic sources yet')"
            :description="__('Channels appear once shoppers reach the storefront.')"
          />
          <div v-else class="h-64">
            <DonutChart :data="channels" category="channel" value="sessions" />
          </div>
        </section>
        <section class="rounded-5 border border-outline-gray-1 p-4 lg:col-span-3">
          <h2 class="text-lg-semibold text-ink-gray-8">{{ __('Checkout funnel') }}</h2>
          <Skeleton v-if="reportRequest.loading && !funnel.length" class="h-64 w-full rounded-4" />
          <EmptyState
            v-else-if="!hasValues(funnel, 'count')"
            class="h-64"
            compact
            icon="lucide-filter"
            :title="__('No checkout activity yet')"
            :description="__('The funnel fills in once shoppers start browsing.')"
          />
          <div v-else class="h-64">
            <FunnelChart :data="funnel" category="stage" value="count" />
          </div>
        </section>
      </div>

      <section class="mt-6 rounded-5 border border-outline-gray-1">
        <h2 class="px-4 py-3 text-lg-semibold text-ink-gray-8">{{ __('Top pages') }}</h2>
        <p class="px-4 text-sm text-ink-gray-5">
          {{ __("Landing sessions per page. The storefront doesn't record a separate page-view count.") }}
        </p>
        <div class="px-2 pb-2">
          <List :columns="['minmax(0,1fr)', '8rem', '8rem']" :row-height="Math.max(ia.density, 44)">
            <ListHeader>
              <ListHeaderCell>{{ __('Page') }}</ListHeaderCell>
              <ListHeaderCell>{{ __('Landing sessions') }}</ListHeaderCell>
              <ListHeaderCell>{{ __('Conversion') }}</ListHeaderCell>
            </ListHeader>
            <ListSkeleton v-if="reportRequest.loading && !topPages.length" :columns="3" />
            <ListRows v-else :items="topPages" row-key="page" v-slot="{ item }">
              <ListRow :value="item.page">
                <ListCell><span class="truncate text-base text-ink-gray-8">{{ item.page }}</span></ListCell>
                <ListCell><span class="text-base text-ink-gray-6 tabular-nums">{{ count(item.views) }}</span></ListCell>
                <ListCell><span class="text-base text-ink-gray-6 tabular-nums">{{ item.conversion }}%</span></ListCell>
              </ListRow>
            </ListRows>
          </List>
          <EmptyState
            v-if="!reportRequest.loading && !topPages.length"
            compact
            icon="lucide-file-text"
            :title="__('No page views yet')"
            :description="__('Sessions appear once shoppers browse the storefront.')"
          />
        </div>
      </section>
    </template>
  </PageBody>
</template>
