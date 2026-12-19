<script setup>
import { Button, dialog, toast } from 'frappe-ui'
import { useRouter } from 'vue-router'
import AppPageHeader from '../../components/AppPageHeader.vue'
import PageBody from '../../components/PageBody.vue'
import ResourceList from '../../components/list/ResourceList.vue'
import { useAdminAction, trySubmit } from '../../data/api'
import { useResourceList } from '../../data/useResourceList'
import { __ } from '../../data/translation'
import { useCreateQuery } from '../../utils/useCreateQuery'

const router = useRouter()

const MENU_TYPES = [
  { label: __('Header'), value: 'Header' },
  { label: __('Footer', null, 'Storefront navigation'), value: 'Footer' },
]
const TABS = [{ label: __('All'), value: 'all' }, ...MENU_TYPES.map((type) => ({ ...type, counted: true }))]

const EMPTY_TYPE = { title: __('No menus of this type'), description: __('Create one, or pick another tab.') }

const columns = [
  { key: 'title', label: __('Menu'), width: { base: 'minmax(0,1fr)', sm: 'minmax(12rem,1fr)' } },
  { key: 'menu_type', label: __('Type'), width: { base: 'auto', sm: '8rem' } },
]

const list = useResourceList({
  endpoint: 'menus.list_menus',
  rowsKey: 'menus',
  tabs: TABS,
  emptyTabs: { Header: EMPTY_TYPE, Footer: EMPTY_TYPE },
  emptyMessages: { searchAll: (q) => __('No menus match "{0}"', [q]) },
  quiet: true,
  params: ({ tab, search, page, pageSize }) => ({
    tab,
    search: search || undefined,
    start: (page - 1) * pageSize,
    page_length: pageSize,
  }),
})
const createAction = useAdminAction('menus.create_menu')

function menuRoute(name) {
  return { name: 'StorefrontNavigationMenu', params: { menu: name } }
}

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
      router.push(menuRoute(createAction.data.name))
    },
  })
}

useCreateQuery(createMenu)
</script>

<template>
  <AppPageHeader :title="__('Menus')">
    <template #actions>
      <Button :label="__('Create menu')" icon-left="lucide-plus" variant="solid" theme="gray" @click="createMenu" />
    </template>
  </AppPageHeader>

  <PageBody>
    <ResourceList
      :list="list"
      :columns="columns"
      :row-route="(item) => menuRoute(item.name)"
      :search-placeholder="__('Search menus')"
      empty-icon="lucide-list-tree"
      :empty-title="__('No menus yet')"
      :empty-description="__('Create one for your header or footer.')"
      :search-all-label="__('Search all menus')"
    >
      <template #cell-title="{ item }">
        <span class="truncate text-base-medium text-ink-gray-8" dir="auto" :title="item.title">{{ item.title }}</span>
      </template>

      <template #cell-menu_type="{ item }">
        <span class="text-base text-ink-gray-7">{{ typeLabel(item.menu_type) }}</span>
      </template>

      <template #empty-actions>
        <Button variant="subtle" theme="gray" :label="__('Create menu')" @click="createMenu" />
      </template>
    </ResourceList>
  </PageBody>
</template>
