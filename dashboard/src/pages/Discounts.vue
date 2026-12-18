<script setup>
import { computed, ref, watch } from 'vue'
import { Button, ScrollArea } from 'frappe-ui'
import { List, ListCell, ListHeader, ListHeaderCell, ListRow, ListRows } from 'frappe-ui/list'
import AppPageHeader from '../components/AppPageHeader.vue'
import PageBody from '../components/PageBody.vue'
import ListTabs from '../components/ListTabs.vue'
import EmptyState from '../components/EmptyState.vue'
import ListPagination from '../components/ListPagination.vue'
import ListSkeleton from '../components/ListSkeleton.vue'
import SearchInput from '../components/SearchInput.vue'
import StatusBadge from '../components/StatusBadge.vue'
import DiscountTypeDialog from '../components/discounts/DiscountTypeDialog.vue'
import { discountHeading, discountTypeLabel, statusKey, summaryLines } from '../data/discounts'
import { useAdminRead } from '../data/api'
import { money } from '../data/format'
import { __ } from '../data/translation'
import { ia } from '../ia/store'
import { useIsMobile } from '../utils/useIsMobile'
import { useCreateQuery } from '../utils/useCreateQuery'

const TABS = [
  { label: __('All'), value: 'all' },
  { label: __('Active'), value: 'active' },
  { label: __('Scheduled'), value: 'scheduled' },
  { label: __('Used up'), value: 'used_up' },
  { label: __('Expired'), value: 'expired' },
]

const tab = ref('all')
const query = ref('')
const page = ref(1)
const pageSize = ref(20)
const creating = ref(false)
useCreateQuery(() => (creating.value = true))

const discountsRequest = useAdminRead('discounts.get_discounts', {
  params: () => ({
    tab: tab.value,
    search: query.value || undefined,
    start: (page.value - 1) * pageSize.value,
    page_length: pageSize.value,
  }),
  refetch: true,
})

watch([tab, query], () => (page.value = 1))

const rows = computed(() => discountsRequest.data?.discounts ?? [])
const total = computed(() => discountsRequest.data?.total ?? 0)
const isMobile = useIsMobile()

function usage(row) {
  return row.usage_limit ? `${row.times_used} / ${row.usage_limit}` : String(row.times_used)
}
</script>

<template>
  <AppPageHeader :title="__('Discounts')">
    <template #actions>
      <Button :label="__('Create discount')" variant="solid" theme="gray" icon-left="lucide-plus" @click="creating = true" />
    </template>
  </AppPageHeader>

  <PageBody>
    <div class="flex flex-wrap items-center gap-2">
      <ListTabs v-model="tab" :options="TABS" />
      <SearchInput v-model="query" class="min-w-0 flex-1 basis-40 sm:ms-auto sm:w-56 sm:flex-none sm:basis-auto" :placeholder="__('Search titles and codes')" :debounce="300" />
    </div>

    <ScrollArea orientation="horizontal" class="mt-3">
      <!-- 52rem fits the six columns; a phone keeps the discount and its status. Do not lower the
           min-w: below the columns' own sum the 1fr track collapses and the discount cell vanishes. -->
      <List
        class="sm:min-w-[52rem]"
        :row-height="Math.max(ia.density, 56)"
        :columns="{ base: ['minmax(0,1fr)', 'auto'], sm: ['1fr', '9rem', '7rem', '6rem', '8rem', '6rem'] }"
      >
        <ListHeader>
          <ListHeaderCell>{{ __('Discount') }}</ListHeaderCell>
          <ListHeaderCell class="max-sm:hidden">{{ __('Type') }}</ListHeaderCell>
          <ListHeaderCell class="max-sm:hidden">{{ __('Method') }}</ListHeaderCell>
          <ListHeaderCell class="max-sm:hidden">{{ __('Used') }}</ListHeaderCell>
          <ListHeaderCell class="max-sm:hidden">{{ __('Discount given') }}</ListHeaderCell>
          <ListHeaderCell>{{ __('Status') }}</ListHeaderCell>
        </ListHeader>
        <ListSkeleton v-if="discountsRequest.loading && !rows.length" :columns="isMobile ? 2 : 6" />
        <ListRows v-else :items="rows" row-key="name" v-slot="{ item }">
          <ListRow :route="{ name: 'DiscountDetail', params: { id: item.name } }" :value="item.name">
            <ListCell>
              <div class="min-w-0">
                <p class="truncate text-base-medium text-ink-gray-8">{{ discountHeading(item) }}</p>
                <p class="truncate text-sm text-ink-gray-5">{{ summaryLines(item).slice(0, 2).join(' · ') }}</p>
              </div>
            </ListCell>
            <ListCell class="max-sm:hidden">
              <span class="text-base text-ink-gray-7">{{ discountTypeLabel(item) }}</span>
            </ListCell>
            <ListCell class="max-sm:hidden"><span class="text-base text-ink-gray-7">{{ item.method }}</span></ListCell>
            <ListCell class="max-sm:hidden"><span class="text-base tabular-nums text-ink-gray-7">{{ usage(item) }}</span></ListCell>
            <ListCell class="max-sm:hidden">
              <span class="text-base tabular-nums text-ink-gray-7">{{ money(item.discount_given) }}</span>
            </ListCell>
            <ListCell><StatusBadge :status="statusKey(item.status)" /></ListCell>
          </ListRow>
        </ListRows>
      </List>
    </ScrollArea>

    <ListPagination v-if="total" v-model:page="page" v-model:page-size="pageSize" :total="total" />

    <EmptyState
      v-if="!discountsRequest.loading && !rows.length"
      icon="lucide-badge-percent"
      :title="__('No discounts yet')"
      :description="__('Create a code shoppers type at checkout, or a discount that applies on its own.')"
      :filtered="Boolean(query) || tab !== 'all'"
      :filtered-title="__('No discounts match')"
    />
  </PageBody>

  <DiscountTypeDialog v-model:open="creating" />
</template>
