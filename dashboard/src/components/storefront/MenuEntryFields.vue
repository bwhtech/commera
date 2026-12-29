<script setup>
import { computed } from 'vue'
import { Combobox, FormControl, MultiSelect } from 'frappe-ui'
import { useLinkSearch } from '../../data/linkSearch'
import { __ } from '../../data/translation'

const form = defineModel({ type: Object, required: true })
const props = defineProps({
  entry: { type: Object, default: null },
  labelError: { type: String, default: '' },
  targetError: { type: String, default: '' },
  // Said before anything is typed, so it warns in the row's own colour instead of as an error.
  targetNotice: { type: String, default: '' },
})

const LINK_TYPES = [
  { label: __('No link (heading)'), value: '' },
  { label: __('Collection'), value: 'Collection' },
  { label: __('Product'), value: 'Product' },
  { label: __('Page'), value: 'Page' },
  { label: __('Custom URL'), value: 'URL' },
  { label: __('Brand'), value: 'Brand' },
]

const linkTypes = computed(() =>
  props.entry?.link_type === 'Item Group'
    ? [...LINK_TYPES, { label: __('Item groups'), value: 'Item Group' }]
    : LINK_TYPES,
)

const itemGroupSearch = useLinkSearch('navigation.get_link_options', () => ({ doctype: 'Item Group' }))
const brandSearch = useLinkSearch(
  'navigation.get_link_options',
  () => ({ doctype: 'Brand' }),
  () => form.value.brand,
)
const collectionSearch = useLinkSearch(
  'navigation.get_link_options',
  () => ({ doctype: 'Commera Collection' }),
  () => optionLabel(collectionOptions.value, form.value.collection),
)
const productSearch = useLinkSearch(
  'navigation.get_link_options',
  () => ({ doctype: 'Style Attribute Configurator' }),
  () => optionLabel(productOptions.value, form.value.product),
)
const pageSearch = useLinkSearch(
  'navigation.get_link_options',
  () => ({ doctype: 'Shop Web Page' }),
  () => form.value.page,
)

// Keeps saved targets in the list while search results narrow to the current query.
function withSelected(options, chosen, labelOf = (value) => value) {
  const merged = new Map(options.map((option) => [option.value, option]))
  for (const value of chosen) {
    if (value && !merged.has(value)) merged.set(value, { label: labelOf(value), value })
  }
  return [...merged.values()]
}

function savedLabel(field) {
  return (value) => (value === props.entry?.[field] && props.entry.link_label) || value
}

function optionLabel(options, value) {
  return options.find((option) => option.value === value)?.label ?? value
}

const collectionOptions = computed(() =>
  withSelected(collectionSearch.results.data ?? [], [form.value.collection], savedLabel('collection')),
)
const productOptions = computed(() =>
  withSelected(productSearch.results.data ?? [], [form.value.product], savedLabel('product')),
)
const pageOptions = computed(() => withSelected(pageSearch.results.data ?? [], [form.value.page]))
const itemGroupOptions = computed(() => withSelected(itemGroupSearch.results.data ?? [], form.value.item_groups))
const brandOptions = computed(() => withSelected(brandSearch.results.data ?? [], [form.value.brand]))

const notPublishedNotice = computed(() => {
  const entry = props.entry
  if (!entry || entry.link_resolved || entry.link_type !== form.value.link_type) return ''
  if (form.value.link_type === 'Collection' && form.value.collection && form.value.collection === entry.collection)
    return __('This collection is not published yet, so shoppers do not see this entry.')
  if (form.value.link_type === 'Product' && form.value.product && form.value.product === entry.product)
    return __('No colour of this product is published yet, so shoppers do not see this entry.')
  if (form.value.link_type === 'Page' && form.value.page && form.value.page === entry.page)
    return __('This page is not published yet, so shoppers do not see this entry.')
  return ''
})
</script>

<template>
  <div class="space-y-4">
    <FormControl
      v-model="form.label"
      :label="__('Label')"
      :placeholder="__('e.g. New arrivals')"
      :error="labelError"
      required
    />

    <FormControl
      v-model="form.link_type"
      type="select"
      :label="__('Links to')"
      :options="linkTypes"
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
      :placeholder="__('Search item groups')"
      :error="targetError"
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
      :error="targetError"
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
      :error="targetError"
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
      :error="targetError"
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
      :error="targetError"
      :placeholder="__('Search brands')"
    />

    <FormControl
      v-else-if="form.link_type === 'URL'"
      v-model="form.url"
      :label="__('URL')"
      :placeholder="__('https:// or /pages/about')"
      :error="targetError"
      dir="ltr"
      required
    />

    <p v-if="props.targetNotice || notPublishedNotice" class="!mt-1.5 text-p-sm text-ink-amber-8">
      {{ props.targetNotice || notPublishedNotice }}
    </p>
  </div>
</template>
