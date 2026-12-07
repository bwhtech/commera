<script setup>
import { FormControl } from 'frappe-ui'
import ProductSection from './ProductSection.vue'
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
</script>

<template>
  <ProductSection
    id="product-shipping"
    :title="__('Shipping')"
    :hint="
      hasVariants
        ? __('Weight and box size, used to work out delivery charges. Applies to every variant.')
        : __('Weight and box size, used to work out delivery charges.')
    "
  >
    <div class="grid grid-cols-3 items-start gap-4 sm:grid-cols-4">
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
  </ProductSection>
</template>
