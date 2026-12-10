<script setup>
import { computed } from 'vue'
import CategoryPicker from '../CategoryPicker.vue'
import TagMultiSelect from '../TagMultiSelect.vue'
import ProductSection from './ProductSection.vue'
import { useCollections } from '../../data/collections'
import { __ } from '../../data/translation'

const props = defineProps({
  draft: { type: Object, required: true },
  layout: { type: String, default: 'stacked' },
})

const { collectionOptions, load: loadCollections } = useCollections()
loadCollections()

// A product filed under a group the picker does not offer still shows it, rather than looking uncollected.
const options = computed(() => {
  const offered = new Set(collectionOptions.value.map((option) => option.value))
  const missing = props.draft.collections.filter((name) => !offered.has(name))
  return [...collectionOptions.value, ...missing.map((name) => ({ label: name, value: name }))]
})
</script>

<template>
  <ProductSection v-if="layout === 'stacked'" id="product-collections" :title="__('Collections')">
    <TagMultiSelect
      v-model="draft.collections"
      class="w-full"
      :placeholder="__('Add a collection')"
      :options="options"
    />
    <CategoryPicker
      v-model="draft.category"
      class="mt-4"
      :label="__('Category')"
    />
  </ProductSection>

  <section v-else class="space-y-4 border-b border-outline-gray-1 px-4 py-4">
    <TagMultiSelect
      v-model="draft.collections"
      class="w-full"
      :label="__('Collections')"
      :placeholder="__('Add a collection')"
      :options="options"
    />
    <CategoryPicker
      v-model="draft.category"
      :label="__('Category')"
    />
  </section>
</template>
