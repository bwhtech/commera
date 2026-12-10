<script setup>
import { computed, ref } from 'vue'
import { Button, FormControl } from 'frappe-ui'
import ProductSection from './ProductSection.vue'
import { hasShippingSpecs, shippingSummary } from './productDetail'
import { __ } from '../../data/translation'

const props = defineProps({
  draft: { type: Object, required: true },
  varies: { type: Array, default: () => [] },
  hasVariants: { type: Boolean, default: false },
})

const specLabels = {
  weight: __('Weight (kg)'),
  length: __('Length (cm)'),
  width: __('Width (cm)'),
  height: __('Height (cm)'),
}

const placeholder = (field) => (props.varies.includes(field) ? __('Varies') : '0')

// Folded to its one-line summary: most products ship on the store's defaults and are rarely edited here.
const isOpen = ref(false)
const summary = computed(() => shippingSummary(props.draft, props.varies))
const isSet = computed(() => hasShippingSpecs(props.draft, props.varies))
const hint = computed(() => {
  if (!isOpen.value) return summary.value
  return props.hasVariants
    ? __('Weight and box size, used to work out delivery charges. Applies to every variant when you save.')
    : __('Weight and box size, used to work out delivery charges.')
})
const toggleLabel = computed(() => {
  if (isOpen.value) return __('Hide')
  return isSet.value ? __('Edit') : __('Add weight and size')
})
</script>

<template>
  <ProductSection id="product-shipping" :title="__('Shipping')" :hint="hint">
    <template #actions>
      <Button :label="toggleLabel" :aria-expanded="isOpen" aria-controls="product-shipping-fields" @click="isOpen = !isOpen" />
    </template>
    <!-- Passed only while open: ProductSection draws its bordered body whenever it has a default slot. -->
    <template v-if="isOpen" #default>
      <div id="product-shipping-fields" class="grid grid-cols-3 items-start gap-4 sm:grid-cols-4">
        <FormControl
          v-for="(label, field) in specLabels"
          :key="field"
          v-model.number="draft[field]"
          :class="{ 'col-span-3 sm:col-span-1': field === 'weight' }"
          type="number"
          inputmode="decimal"
          :label="label"
          :placeholder="placeholder(field)"
        />
      </div>
    </template>
  </ProductSection>
</template>
