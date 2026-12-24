<script setup>
import { computed, ref, watch } from 'vue'
import { Button, Dropdown, Select } from 'frappe-ui'
import AppPageHeader from '../components/AppPageHeader.vue'
import BulkGiftCardDialog from '../components/BulkGiftCardDialog.vue'
import CreateGiftCardProductDialog from '../components/CreateGiftCardProductDialog.vue'
import IssueGiftCardDialog from '../components/IssueGiftCardDialog.vue'
import PageBody from '../components/PageBody.vue'
import RecognizeBreakageDialog from '../components/RecognizeBreakageDialog.vue'
import ReportStats from '../components/ReportStats.vue'
import StatusBadge from '../components/StatusBadge.vue'
import ResourceList from '../components/list/ResourceList.vue'
import { useAdminRead } from '../data/api'
import { count, moneyIn, shortDate } from '../data/format'
import {
  GIFT_CARD_SORT_CHOICES,
  GIFT_CARD_SOURCES,
  GIFT_CARD_TABS,
  compactMaskedCode,
  getCurrencyOptions,
  giftCardMobileSubline,
  giftCardOwnerHeading,
  giftCardStatusKey,
  sourceLabel,
} from '../data/giftCards'
import { __ } from '../data/translation'
import { useResourceList } from '../data/useResourceList'
import { giftCardRoute } from '../ia/routes'
import { openSettings } from '../ia/settings'
import { ia } from '../ia/store'
import { useCreateQuery } from '../utils/useCreateQuery'
import { useIsMobile } from '../utils/useIsMobile'

const EMPTY_TABS = {
  active: {
    title: __('No active gift cards'),
    description: __('Issued or purchased cards with an available balance appear here.'),
  },
  scheduled: {
    title: __('No scheduled gift cards'),
    description: __('Gift cards scheduled for future recipient delivery appear here.'),
  },
  frozen: {
    title: __('No frozen gift cards'),
    description: __('Cards placed on temporary hold appear here.'),
  },
  exhausted: {
    title: __('No exhausted gift cards'),
    description: __('Fully redeemed gift cards appear here.'),
  },
  expired: {
    title: __('No expired gift cards'),
    description: __('Gift cards past their expiration date appear here.'),
  },
  disabled: {
    title: __('No disabled gift cards'),
    description: __('Permanently disabled gift cards appear here.'),
  },
}

const columns = [
  {
    key: 'code',
    label: __('Gift card'),
    width: { base: 'minmax(0,1fr)', sm: 'minmax(12rem,1fr)' },
  },
  {
    key: 'customer',
    label: __('Customer or recipient'),
    width: { sm: 'minmax(10rem,1fr)', lg: 'minmax(12rem,1fr)' },
    hideBelow: 'sm',
    headerClass: 'pe-3',
    cellClass: 'pe-3',
  },
  { key: 'source', label: __('Source'), width: '7.5rem', hideBelow: 'lg' },
  {
    key: 'balance',
    label: __('Balance'),
    width: { base: 'auto', sm: '9.5rem' },
    align: 'end',
    sortKey: 'balance',
  },
  {
    key: 'expires_on',
    label: __('Expires'),
    width: '7rem',
    hideBelow: 'md',
    headerClass: 'md:ps-4',
    cellClass: 'md:ps-4',
    sortKey: 'expires_on',
  },
  {
    key: 'status',
    label: __('Status'),
    width: '6.5rem',
    hideBelow: 'sm',
    headerClass: 'sm:ps-4',
    cellClass: 'sm:ps-4',
    sortKey: 'status',
  },
]

const isMobile = useIsMobile()
const issuing = ref(false)
const creatingProduct = ref(false)
const bulkOpen = ref(false)
const breakageOpen = ref(false)
useCreateQuery(() => (issuing.value = true))

const settingsRequest = useAdminRead('gift_cards.get_gift_card_settings', { quiet: true })
const recipientEmailEnabled = computed(() =>
  Boolean(settingsRequest.data?.recipient_email_enabled ?? true),
)
const issuedEmailEnabled = computed(() =>
  Boolean(settingsRequest.data?.issued_email_enabled ?? true),
)

watch(issuing, (isOpen) => {
  if (isOpen && settingsRequest.isFinished) settingsRequest.reload()
})

const list = useResourceList({
  endpoint: 'gift_cards.get_gift_cards',
  rowsKey: 'gift_cards',
  rowKey: 'name',
  tabs: GIFT_CARD_TABS,
  emptyTabs: EMPTY_TABS,
  emptyMessages: {
    filters: __('No gift cards match'),
    searchAll: (q) => __('No gift cards match "{0}"', [q]),
  },
  defaultSort: { key: 'created', direction: 'desc' },
  ascSortKeys: ['expires_on', 'status'],
  extraQuery: { source: '', currency: '' },
  quiet: true,
  params: ({ tab, search, sort, page, pageSize, source, currency }) => ({
    tab,
    search: search || undefined,
    sort_by: sort.key,
    sort_order: sort.direction,
    source: source || undefined,
    currency: currency || undefined,
    start: (page - 1) * pageSize,
    page_length: pageSize,
  }),
})

const currencyOptions = computed(() => {
  const rowCurrencies = list.rows.value.map((row) => row.currency).filter(Boolean)
  const summaryCurrency = list.request.data?.summary?.currency
  return [
    { label: __('All currencies'), value: '' },
    ...getCurrencyOptions([summaryCurrency, ...rowCurrencies]),
  ]
})

const hasExtraFilters = computed(() => Boolean(list.source.value || list.currency.value))

function clearExtraFilters() {
  list.source.value = ''
  list.currency.value = ''
}

const summary = computed(() => list.request.data?.summary ?? {})
const stats = computed(() => [
  {
    key: 'liability',
    label: __('Outstanding liability'),
    value: moneyIn(summary.value.outstanding_liability ?? 0, summary.value.currency),
    note: __('Unredeemed balances'),
  },
  {
    key: 'active',
    label: __('Active cards'),
    value: count(summary.value.active_count ?? 0),
    note: __('Ready to redeem'),
  },
  {
    key: 'sold',
    label: __('Sold'),
    value: moneyIn(summary.value.sold_30d ?? 0, summary.value.currency),
    note: __('In last 30 days'),
  },
  {
    key: 'redeemed',
    label: __('Redeemed'),
    value: moneyIn(summary.value.redeemed_30d ?? 0, summary.value.currency),
    note: __('In last 30 days'),
  },
])

const overflowOptions = computed(() => [
  {
    group: __('Gift cards'),
    options: [
      ...(isMobile.value
        ? [
            {
              label: __('Create gift card product'),
              icon: 'lucide-package-plus',
              onClick: () => (creatingProduct.value = true),
            },
          ]
        : []),
      {
        label: __('Bulk issue or import CSV'),
        icon: 'lucide-layers',
        onClick: () => (bulkOpen.value = true),
      },
      {
        label: __('Recognize breakage'),
        icon: 'lucide-scale',
        onClick: () => (breakageOpen.value = true),
      },
      {
        label: __('Settings'),
        icon: 'lucide-sliders-horizontal',
        onClick: () => openSettings('gift-cards'),
      },
    ],
  },
])

const ownerHeading = giftCardOwnerHeading

function ownerSubline(item) {
  if (item.recipient_email && item.recipient_name) return item.recipient_email
  if (item.sales_order) return item.sales_order
  return ''
}

function mobileSubline(item) {
  return giftCardMobileSubline(item, shortDate)
}
</script>

<template>
  <AppPageHeader :title="__('Gift cards')">
    <template #actions>
      <Button
        v-if="!isMobile"
        :label="__('Create gift card product')"
        icon-left="lucide-package-plus"
        variant="subtle"
        theme="gray"
        @click="creatingProduct = true"
      />
      <Button
        :label="__('Issue gift card')"
        variant="solid"
        theme="gray"
        icon-left="lucide-plus"
        @click="issuing = true"
      />
      <Dropdown :options="overflowOptions" align="end">
        <Button icon="lucide-ellipsis" :label="__('More actions')" />
      </Dropdown>
    </template>
  </AppPageHeader>

  <PageBody>
    <div class="space-y-4">
      <div
        v-if="settingsRequest.data && !settingsRequest.data.enabled"
        class="flex flex-wrap items-center justify-between gap-3 rounded-5 border border-outline-gray-2 bg-surface-gray-1 px-4 py-3"
      >
        <div class="min-w-0">
          <p class="text-base-medium text-ink-gray-8">{{ __('Gift cards are turned off') }}</p>
          <p class="text-sm text-ink-gray-6">
            {{ __('Enable gift cards in settings so shoppers can buy and redeem them at checkout.') }}
          </p>
        </div>
        <Button
          :label="__('Open settings')"
          variant="subtle"
          theme="gray"
          @click="openSettings('gift-cards')"
        />
      </div>

      <ReportStats :stats="stats" :loading="list.isInitialLoading.value" wide-from="lg" />

      <!-- Min widths keep the 1fr gift card track from collapsing under fixed columns. -->
      <ResourceList
        :list="list"
        :columns="columns"
        :row-route="(item) => giftCardRoute(item.name)"
        :row-height="Math.max(ia.density, 56)"
        list-class="sm:min-w-[44rem] lg:min-w-[54rem]"
        :search-placeholder="__('Search gift cards')"
        :sort-choices="GIFT_CARD_SORT_CHOICES"
        empty-icon="lucide-gift"
        :empty-title="__('No gift cards yet')"
        :empty-description="__('Issue a gift card manually, or create a gift card product to sell on your storefront.')"
        :search-all-label="__('View all gift cards')"
        :error-title="__('Gift cards could not be loaded')"
      >
        <template #toolbar-actions>
          <Select
            v-model="list.source.value"
            class="w-36"
            :options="GIFT_CARD_SOURCES"
            :aria-label="__('Filter by source')"
          />
          <Select
            v-if="currencyOptions.length > 2"
            v-model="list.currency.value"
            class="w-32"
            :options="currencyOptions"
            :aria-label="__('Filter by currency')"
          />
          <Button
            v-if="hasExtraFilters"
            variant="ghost"
            theme="gray"
            size="sm"
            :label="__('Reset')"
            @click="clearExtraFilters"
          />
        </template>

        <template #cell-code="{ item }">
          <div class="min-w-0">
            <div class="flex items-center gap-2">
              <p class="truncate text-base-medium tabular-nums text-ink-gray-9" dir="ltr">
                {{ compactMaskedCode(item) }}
              </p>
              <StatusBadge class="shrink-0 sm:hidden" :status="giftCardStatusKey(item.status)" />
            </div>
            <p class="truncate text-sm tabular-nums text-ink-gray-5 sm:hidden" dir="auto">
              {{ mobileSubline(item) }}
            </p>
            <p class="hidden truncate text-sm tabular-nums text-ink-gray-5 sm:block">
              {{ item.name }} · {{ shortDate(item.creation) }}
            </p>
          </div>
        </template>

        <template #cell-customer="{ item }">
          <div class="min-w-0">
            <p class="truncate text-base text-ink-gray-8" dir="auto" :title="ownerHeading(item)">
              {{ ownerHeading(item) }}
            </p>
            <p v-if="ownerSubline(item)" class="truncate text-sm text-ink-gray-5">
              {{ ownerSubline(item) }}
            </p>
          </div>
        </template>

        <template #cell-source="{ item }">
          <span class="truncate text-base text-ink-gray-7">{{ sourceLabel(item.source) }}</span>
        </template>

        <template #cell-balance="{ item }">
          <div class="w-full text-end">
            <p class="text-base-medium tabular-nums text-ink-gray-9">
              {{ moneyIn(item.balance, item.currency) }}
            </p>
            <p
              v-if="Number(item.balance) !== Number(item.initial_value)"
              class="text-sm tabular-nums text-ink-gray-5"
            >
              {{ __('of {0}', [moneyIn(item.initial_value, item.currency)]) }}
            </p>
          </div>
        </template>

        <template #cell-expires_on="{ item }">
          <span class="text-base tabular-nums text-ink-gray-7">
            {{ item.expires_on ? shortDate(item.expires_on) : __('Never') }}
          </span>
        </template>

        <template #cell-status="{ item }">
          <StatusBadge :status="giftCardStatusKey(item.status)" />
        </template>

        <template #empty-actions>
          <Button
            variant="subtle"
            theme="gray"
            :label="__('Issue gift card')"
            @click="issuing = true"
          />
        </template>
      </ResourceList>
    </div>
  </PageBody>

  <IssueGiftCardDialog
    v-model:open="issuing"
    :recipient-email-enabled="recipientEmailEnabled"
    :issued-email-enabled="issuedEmailEnabled"
    @issued="list.reload()"
  />
  <CreateGiftCardProductDialog v-model:open="creatingProduct" />
  <BulkGiftCardDialog v-model:open="bulkOpen" @completed="list.reload()" />
  <RecognizeBreakageDialog v-model:open="breakageOpen" @recognized="list.reload()" />
</template>
