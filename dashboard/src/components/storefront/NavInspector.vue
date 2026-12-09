<script setup>
import { computed, reactive, ref, watch } from 'vue'
import { Button, Combobox, FormControl, MultiSelect, Switch, toast } from 'frappe-ui'
import { useNavMenu } from '../../data/navMenu'
import { useLinkSearch } from '../../data/linkSearch'
import { __ } from '../../data/translation'

const { selected, mutate } = useNavMenu()

const emit = defineEmits(['remove'])

const LINK_TYPES = [
  { label: __('Heading only, no link'), value: '' },
  { label: __('Collection'), value: 'Collection' },
  { label: __('Product'), value: 'Product' },
  { label: __('Page'), value: 'Page' },
  { label: __('Custom URL'), value: 'URL' },
  { label: __('Brand'), value: 'Brand' },
]

// Older entries can link several item groups at once; the option stays only for them.
const linkTypes = computed(() =>
  selected.value?.link_type === 'Item Group'
    ? [...LINK_TYPES, { label: __('Item groups'), value: 'Item Group' }]
    : LINK_TYPES,
)

const form = reactive({
  label: '',
  route_slug: '',
  link_type: '',
  item_groups: [],
  brand: '',
  url: '',
  collection: '',
  product: '',
  page: '',
  icon: '',
  description: '',
  meta_title: '',
  meta_description: '',
  noindex: false,
})

const saving = ref(false)

const isRoot = computed(() => Boolean(selected.value && !selected.value.parent))

watch(
  () => selected.value?.name,
  () => {
    const node = selected.value
    if (!node) return
    form.label = node.label
    form.route_slug = node.route_slug
    form.link_type = node.link_type
    form.item_groups = [...node.item_groups]
    form.brand = node.brand
    form.url = node.url
    form.collection = node.collection
    form.product = node.product
    form.page = node.page
    form.icon = node.icon
    form.description = node.description
    form.meta_title = node.meta_title
    form.meta_description = node.meta_description
    form.noindex = Boolean(node.noindex)
  },
  { immediate: true },
)

const itemGroupSearch = useLinkSearch('navigation.get_link_options', () => ({ doctype: 'Item Group' }))
const brandSearch = useLinkSearch(
  'navigation.get_link_options',
  () => ({ doctype: 'Brand' }),
  () => form.brand,
)

const collectionSearch = useLinkSearch(
  'navigation.get_link_options',
  () => ({ doctype: 'Ecommerce Category' }),
  () => optionLabel(collectionOptions.value, form.collection),
)
const productSearch = useLinkSearch(
  'navigation.get_link_options',
  () => ({ doctype: 'Style Attribute Configurator' }),
  () => optionLabel(productOptions.value, form.product),
)
const pageSearch = useLinkSearch(
  'navigation.get_link_options',
  () => ({ doctype: 'Shop Web Page' }),
  () => form.page,
)

// A search returns only what matches the query, so linked values are merged in or a
// saved group vanishes as soon as someone types.
function withSelected(options, chosen, labelOf = (value) => value) {
  const merged = new Map(options.map((option) => [option.value, option]))
  for (const value of chosen) {
    if (value && !merged.has(value)) merged.set(value, { label: labelOf(value), value })
  }
  return [...merged.values()]
}

// Collections and products are stored by id, so the saved entry's own label stands in until a search returns it.
function savedLabel(field) {
  return (value) => (value === selected.value?.[field] && selected.value.link_label) || value
}

function optionLabel(options, value) {
  return options.find((option) => option.value === value)?.label ?? value
}

const collectionOptions = computed(() =>
  withSelected(collectionSearch.results.data ?? [], [form.collection], savedLabel('collection')),
)
const productOptions = computed(() =>
  withSelected(productSearch.results.data ?? [], [form.product], savedLabel('product')),
)
const pageOptions = computed(() => withSelected(pageSearch.results.data ?? [], [form.page]))

const unpublishedNotice = computed(() => {
  const node = selected.value
  if (!node || node.link_resolved || node.link_type !== form.link_type) return ''
  if (form.link_type === 'Product' && form.product === node.product)
    return __('No colour of this product is published yet, so shoppers do not see this entry.')
  if (form.link_type === 'Page' && form.page === node.page)
    return __('This page is not published yet, so shoppers do not see this entry.')
  return ''
})

const itemGroupOptions = computed(() =>
  withSelected(itemGroupSearch.results.data ?? [], form.item_groups),
)

const brandOptions = computed(() => withSelected(brandSearch.results.data ?? [], [form.brand]))

function linkTarget() {
  if (form.link_type === 'Item Group') return form.item_groups
  if (form.link_type === 'Brand') return form.brand
  if (form.link_type === 'URL') return form.url
  if (form.link_type === 'Collection') return form.collection
  if (form.link_type === 'Product') return form.product
  if (form.link_type === 'Page') return form.page
  return null
}

async function save() {
  const node = selected.value
  if (!node) return

  saving.value = true
  try {
    const saved = await mutate('update_node', {
      name: node.name,
      display_name: form.label,
      link_type: form.link_type,
      link_target: linkTarget(),
      // The server rejects a blank slug outright, so an untouched optional slug is
      // left out of the payload.
      route_slug: form.route_slug || undefined,
      icon: form.icon,
      description: form.description,
      meta_title: form.meta_title,
      meta_description: form.meta_description,
      noindex: form.noindex ? 1 : 0,
    })
    if (saved) toast.success(__('Menu entry saved'))
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <div v-if="!selected" class="grid h-full place-items-center px-5 py-10 text-center">
    <div>
      <p class="text-base text-ink-gray-6">{{ __('Pick an entry to edit it') }}</p>
      <p class="mt-1 text-p-sm text-ink-gray-5">
        {{ __('Drag entries to reorder them, or drop one onto another to nest it.') }}
      </p>
    </div>
  </div>

  <div v-else class="flex h-full flex-col">
    <div class="flex min-h-12 items-center justify-between border-b border-outline-gray-1 px-5">
      <span class="truncate text-base font-medium text-ink-gray-8">{{ selected.label }}</span>
      <Button
        variant="ghost"
        theme="red"
        icon-left="lucide-trash-2"
        :label="__('Delete')"
        @click="emit('remove', selected)"
      />
    </div>

    <div v-scroll-fade class="min-h-0 flex-1 overflow-y-auto px-5 pb-8 pt-5">
      <div class="space-y-4">
        <FormControl v-model="form.label" :label="__('Menu label')" required />

        <FormControl
          v-model="form.route_slug"
          :label="__('URL slug')"
          :required="isRoot"
          :description="
            isRoot
              ? __('Used in the storefront address for this section.')
              : __('Optional. Top-level sections need one; entries below them do not.')
          "
        />

        <FormControl
          v-model="form.link_type"
          type="select"
          :label="__('Links to')"
          :options="linkTypes"
          :description="__('Leave as a heading to show a label that is not clickable.')"
        />

        <MultiSelect
          v-if="form.link_type === 'Item Group'"
          v-model="form.item_groups"
          v-model:open="itemGroupSearch.open.value"
          v-model:query="itemGroupSearch.query.value"
          :options="itemGroupOptions"
          :filterable="false"
          :loading="itemGroupSearch.results.loading"
          :label="__('Item groups')"
          :description="__('Products from every group listed here appear together under this entry.')"
          :placeholder="__('Search item groups')"
        />

        <Combobox
          v-else-if="form.link_type === 'Collection'"
          v-model="form.collection"
          v-model:open="collectionSearch.open.value"
          v-model:query="collectionSearch.query.value"
          :options="collectionOptions"
          :filterable="false"
          :loading="collectionSearch.results.loading"
          :label="__('Collection')"
          :description="__('Opens the collection with every product in it and in its sub-collections.')"
          :placeholder="__('Search collections')"
        />

        <Combobox
          v-else-if="form.link_type === 'Product'"
          v-model="form.product"
          v-model:open="productSearch.open.value"
          v-model:query="productSearch.query.value"
          :options="productOptions"
          :filterable="false"
          :loading="productSearch.results.loading"
          :label="__('Product')"
          :description="unpublishedNotice || __('Opens the first published colour of this product.')"
          :placeholder="__('Search products')"
        />

        <Combobox
          v-else-if="form.link_type === 'Page'"
          v-model="form.page"
          v-model:open="pageSearch.open.value"
          v-model:query="pageSearch.query.value"
          :options="pageOptions"
          :filterable="false"
          :loading="pageSearch.results.loading"
          :label="__('Page')"
          :description="unpublishedNotice"
          :placeholder="__('Search pages')"
        />

        <Combobox
          v-else-if="form.link_type === 'Brand'"
          v-model="form.brand"
          v-model:open="brandSearch.open.value"
          v-model:query="brandSearch.query.value"
          :options="brandOptions"
          :filterable="false"
          :loading="brandSearch.results.loading"
          :label="__('Brand')"
          :placeholder="__('Search brands')"
        />

        <FormControl
          v-else-if="form.link_type === 'URL'"
          v-model="form.url"
          :label="__('URL')"
          :description="__('Where this entry sends shoppers.')"
        />

        <FormControl v-model="form.icon" :label="__('Icon')" :description="__('Optional icon name or CSS class.')" />

        <FormControl
          v-if="isRoot"
          v-model="form.description"
          type="textarea"
          :label="__('Description')"
          :description="__('Shown under the title on the collection page.')"
        />
      </div>

      <div class="mt-8 space-y-4">
        <h3 class="text-base font-medium text-ink-gray-8">{{ __('Search engine listing') }}</h3>

        <FormControl
          v-model="form.meta_title"
          :label="__('Page title')"
          :description="__('Defaults to the menu label and your store name.')"
        />
        <FormControl
          v-model="form.meta_description"
          type="textarea"
          :label="__('Description')"
          :description="__('Shown under the title in search results.')"
        />
        <Switch
          v-model="form.noindex"
          :label="__('Hide from search engines')"
          :description="__('Asks crawlers not to list this page.')"
        />
      </div>
    </div>

    <div class="flex justify-end border-t border-outline-gray-1 px-5 py-3">
      <Button variant="solid" theme="gray" :label="__('Save')" :loading="saving" @click="save" />
    </div>
  </div>
</template>
