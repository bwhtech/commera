<script setup>
import { computed } from 'vue'
import { ScrollArea } from 'frappe-ui'
import { List, ListCell, ListHeader, ListHeaderCell, ListRow, ListRows } from 'frappe-ui/list'
import AppPageHeader from '../components/AppPageHeader.vue'
import PageBody from '../components/PageBody.vue'
import EmptyState from '../components/EmptyState.vue'
import ListSkeleton from '../components/ListSkeleton.vue'
import { useAdminRead } from '../data/api'
import { shortDate } from '../data/format'
import { ia } from '../ia/store'
import { useIsMobile } from '../utils/useIsMobile'

// commera keeps no adjustment-with-reason ledger of its own — the only stock write anywhere in
// the app is Style Attribute Variant.receive_stock (additive-only, see Inventory.vue). Rather
// than fake a ledger, this reads the real one ERPNext already keeps for every stock-affecting
// document (Stock Ledger Entry) against the shop's own warehouse. In this dataset every row so
// far is a receipt, because nothing else has posted against the warehouse yet — the endpoint's
// reason mapping also covers sales/issues/counts once those exist, it isn't Received-only by design.
const movementsRequest = useAdminRead('inventory.get_stock_movements', {
  params: () => ({ page_length: 200 }),
})

const rows = computed(() => movementsRequest.data?.rows ?? [])

const isMobile = useIsMobile()
</script>

<template>
  <AppPageHeader :title="__('Adjustments')" back-to="/inventory" />

  <PageBody>
    <ScrollArea orientation="horizontal">
      <List
        class="sm:min-w-[52rem]"
        :row-height="isMobile ? Math.max(ia.density, 44) : ia.density"
        :columns="{ base: ['minmax(0,1fr)', 'auto'], sm: ['7rem', '1fr', '11rem', '6rem', '9rem', '7rem'] }"
      >
      <ListHeader>
        <ListHeaderCell class="max-sm:hidden">{{ __('Date') }}</ListHeaderCell>
        <ListHeaderCell>{{ __('Product') }}</ListHeaderCell>
        <ListHeaderCell class="max-sm:hidden">{{ __('SKU') }}</ListHeaderCell>
        <ListHeaderCell>{{ __('Change') }}</ListHeaderCell>
        <ListHeaderCell class="max-sm:hidden">{{ __('Reason') }}</ListHeaderCell>
        <ListHeaderCell class="max-sm:hidden">{{ __('By') }}</ListHeaderCell>
      </ListHeader>
      <!-- `loading` flips on every reload and the request keeps the previous `data`,
           so guarding on it alone would blank a loaded table on a refetch. The
           skeleton means first load only. -->
      <ListSkeleton
        v-if="movementsRequest.loading && !rows.length"
        :columns="isMobile ? 2 : 6"
        :lines="isMobile ? 2 : 1"
      />
      <ListRows v-else :items="rows" row-key="name" v-slot="{ item }">
        <ListRow :value="item.name">
          <ListCell class="max-sm:hidden"><span class="text-base text-ink-gray-5">{{ shortDate(item.date) }}</span></ListCell>
          <ListCell>
            <div class="min-w-0">
              <p class="truncate text-base text-ink-gray-8">{{ item.product }}</p>
              <p class="truncate text-sm text-ink-gray-5 sm:hidden">
                {{ shortDate(item.date) }} · {{ item.reason }} · {{ item.sku }}
              </p>
            </div>
          </ListCell>
          <ListCell class="max-sm:hidden"><span class="truncate text-base text-ink-gray-5">{{ item.sku }}</span></ListCell>
          <ListCell>
            <span class="text-base tabular-nums" :class="item.delta > 0 ? 'text-ink-green-6' : 'text-ink-red-6'">
              {{ item.delta > 0 ? '+' : '' }}{{ item.delta }}
            </span>
          </ListCell>
          <ListCell class="max-sm:hidden"><span class="text-base text-ink-gray-7">{{ item.reason }}</span></ListCell>
          <ListCell class="max-sm:hidden"><span class="text-base text-ink-gray-5">{{ item.by }}</span></ListCell>
        </ListRow>
      </ListRows>
    </List>
    </ScrollArea>

    <EmptyState v-if="!movementsRequest.loading && !rows.length" icon="lucide-history" :title="__('No movements yet')" />
  </PageBody>
</template>
