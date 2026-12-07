<script setup>
import { computed, ref } from 'vue'
import { Combobox } from 'frappe-ui'
import { useCategorySearch } from '../../data/categorySearch'
import { __ } from '../../data/translation'

defineProps({
  label: { type: String, default: '' },
})

const category = defineModel({ type: String, default: '' })

const open = ref(false)
const query = ref('')

const categoryName = (path) => path.split(' > ').at(-1)

const searchText = computed(() => (category.value && query.value === categoryName(category.value) ? '' : query.value))
const categorySearch = useCategorySearch(searchText, open)

const options = computed(() => {
  const paths = categorySearch.results.value.map((result) => result.path)
  if (category.value && !paths.includes(category.value)) paths.unshift(category.value)
  const found = paths.map((path) => ({ label: categoryName(path), value: path, description: path }))
  if (!category.value) return found
  const remove = {
    type: 'custom',
    key: 'remove-category',
    label: __('Remove category'),
    icon: 'lucide-x',
    onClick: () => (category.value = ''),
  }
  return [...found, remove]
})
</script>

<template>
  <Combobox
    v-model:open="open"
    v-model:query="query"
    class="w-full"
    :model-value="category"
    :label="label"
    :options="options"
    :filterable="false"
    :placeholder="__('Search categories')"
    :empty-text="__('Type a product type, like shirts or candles.')"
    @update:model-value="category = $event ?? ''"
  />
</template>
