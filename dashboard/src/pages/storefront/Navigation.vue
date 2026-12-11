<script setup>
import { computed, watch } from 'vue'
import { Button, ScrollArea, dialog, toast } from 'frappe-ui'
import { List, ListCell, ListHeader, ListHeaderCell, ListRow, ListRows } from 'frappe-ui/list'
import { useRouter } from 'vue-router'
import AppPageHeader from '../../components/AppPageHeader.vue'
import PageBody from '../../components/PageBody.vue'
import ListTabs from '../../components/ListTabs.vue'
import ListPagination from '../../components/ListPagination.vue'
import ListSkeleton from '../../components/ListSkeleton.vue'
import EmptyState from '../../components/EmptyState.vue'
import SearchInput from '../../components/SearchInput.vue'
import ListToolbar from '../../components/list/ListToolbar.vue'
import { labelTabs } from '../../components/order/orderView'
import { useAdminAction, useAdminRead, trySubmit } from '../../data/api'
import { __ } from '../../data/translation'
import { ia } from '../../ia/store'
import { useListQuery, useListScroll } from '../../utils/useListQuery'
import { useCreateQuery } from '../../utils/useCreateQuery'

const router = useRouter()

const MENU_TYPES = [
  { label: __('Header'), value: 'Header' },
  { label: __('Footer', null, 'Storefront navigation'), value: 'Footer' },
]
const TABS = [{ label: __('All'), value: 'all' }, ...MENU_TYPES.map((type) => ({ ...type, counted: true }))]

const { tab, search, page, pageSize } = useListQuery({ tab: 'all', search: '', page: 1, pageSize: 20 })

const menusRequest = useAdminRead('menus.list_menus', {
  params: () => ({
    tab: tab.value,
    search: search.value || undefined,
    start: (page.value - 1) * pageSize.value,
    page_length: pageSize.value,
  }),
  refetch: true,
})
const createAction = useAdminAction('menus.create_menu')

watch([search, tab], () => (page.value = 1))

const total = computed(() => menusRequest.data?.total ?? 0)
const rows = computed(() => menusRequest.data?.menus ?? [])
useListScroll(rows)
const tabs = computed(() => labelTabs(TABS, menusRequest.data?.tab_counts, Boolean(search.value)))
const isFiltered = computed(() => Boolean(search.value) || tab.value !== 'all')
const filteredTitle = computed(() =>
  search.value ? __('No menus match "{0}"', [search.value]) : __('No menus of this type'),
)

function typeLabel(menuType) {
  return MENU_TYPES.find((option) => option.value === menuType)?.label ?? menuType
}

function createMenu() {
  dialog.prompt({
    title: __('New menu'),
    message: __('Pick it in the theme settings to show it on your storefront.'),
    fields: [
      { name: 'title', label: __('Name'), placeholder: __('Main menu'), required: true },
      { name: 'menu_type', label: __('Type'), type: 'select', options: MENU_TYPES, defaultValue: 'Header', required: true },
    ],
    confirmLabel: __('Create menu'),
    onConfirm: async ({ values }) => {
      const created = await trySubmit(createAction, { title: values.title, menu_type: values.menu_type })
      if (!created) return
      toast.success(__('"{0}" created', [createAction.data.title]))
      router.push({ name: 'StorefrontNavigationMenu', params: { menu: createAction.data.name } })
    },
  })
}

useCreateQuery(createMenu)

function clearSearch() {
  search.value = ''
  tab.value = 'all'
}
</script>

<template>
  <AppPageHeader :title="__('Menus')">
    <template #actions>
      <Button :label="__('Create menu')" icon-left="lucide-plus" variant="solid" theme="gray" @click="createMenu" />
    </template>
  </AppPageHeader>

  <PageBody>
    <ListToolbar>
      <template #tabs><ListTabs v-model="tab" :options="tabs" /></template>
      <template #search>
        <SearchInput v-model="search" class="w-full" :placeholder="__('Search menus')" />
      </template>
    </ListToolbar>

    <ScrollArea v-if="menusRequest.loading || rows.length" v-scroll-fade orientation="horizontal" class="mt-3">
      <List
        :row-height="Math.max(ia.density, 44)"
        :columns="{ base: ['minmax(0,1fr)', 'auto'], sm: ['minmax(12rem,1fr)', '8rem'] }"
      >
        <ListHeader class="text-ink-gray-6">
          <ListHeaderCell>{{ __('Menu') }}</ListHeaderCell>
          <ListHeaderCell>{{ __('Type') }}</ListHeaderCell>
        </ListHeader>
        <ListSkeleton v-if="menusRequest.loading && !rows.length" :columns="2" />
        <ListRows v-else :items="rows" row-key="name" v-slot="{ item }">
          <ListRow :route="{ name: 'StorefrontNavigationMenu', params: { menu: item.name } }" :value="item.name">
            <ListCell>
              <span class="truncate text-base text-ink-gray-8" dir="auto" :title="item.title">{{ item.title }}</span>
            </ListCell>
            <ListCell>
              <span class="text-base text-ink-gray-7">{{ typeLabel(item.menu_type) }}</span>
            </ListCell>
          </ListRow>
        </ListRows>
      </List>
    </ScrollArea>

    <ListPagination v-if="total" v-model:page="page" v-model:page-size="pageSize" :total="total" />

    <EmptyState
      v-if="!menusRequest.loading && !rows.length"
      icon="lucide-list-tree"
      :title="__('No menus yet')"
      :description="__('Create one for your header or footer.')"
      :filtered="isFiltered"
      filtered-icon="lucide-search-x"
      :filtered-title="filteredTitle"
      :filtered-description="search ? __('Try another search.') : __('Create one, or pick another tab.')"
      clearable
      :clear-label="__('Show all menus')"
      @clear="clearSearch"
    >
      <Button variant="subtle" theme="gray" :label="__('Create menu')" @click="createMenu" />
    </EmptyState>
  </PageBody>
</template>
