<script setup>
import { FormControl } from 'frappe-ui'
import PriceFields from '../PriceFields.vue'
import ProductSection from './ProductSection.vue'
import { __ } from '../../data/translation'

const props = defineProps({
  draft: { type: Object, required: true },
  draftVersion: { type: Number, default: 0 },
  varies: { type: Array, default: () => [] },
  showsPrice: { type: Boolean, default: true },
  priceError: { type: String, default: '' },
  originalPriceError: { type: String, default: '' },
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
    id="product-all-variants"
    :title="showsPrice ? __('All variants') : __('Weight and size')"
    :hint="showsPrice ? __('A value set here applies to every variant.') : ''"
  >
    <div class="space-y-4">
      <PriceFields
        v-if="showsPrice"
        :key="draftVersion"
        v-model:price="draft.sharedPrice"
        v-model:original-price="draft.sharedOriginalPrice"
        :price-varies="varies.includes('price')"
        :original-price-varies="varies.includes('originalPrice')"
        :price-error="priceError"
        :original-price-error="originalPriceError"
      />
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
    </div>
  </ProductSection>
</template>
