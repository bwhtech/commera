<script setup>
import { FormControl } from 'frappe-ui'
import PriceFields from '../PriceFields.vue'
import ProductSection from './ProductSection.vue'
import { PACKAGE_FIELDS } from '../../data/product'
import { __ } from '../../data/translation'

defineProps({
  draft: { type: Object, required: true },
  draftVersion: { type: Number, default: 0 },
  // A product sold as one item has its price in Price and stock, so only the shipping half shows here.
  showsPrice: { type: Boolean, default: true },
  priceError: { type: String, default: '' },
  originalPriceError: { type: String, default: '' },
})

const packageLabels = {
  length: __('Length (cm)'),
  width: __('Width (cm)'),
  height: __('Height (cm)'),
}
</script>

<template>
  <ProductSection id="product-defaults" :title="__('Product defaults')" :hint="__('Every variant uses these unless it has its own.')">
    <div class="space-y-4">
      <PriceFields
        v-if="showsPrice"
        :key="draftVersion"
        v-model:price="draft.defaultPrice"
        v-model:original-price="draft.defaultOriginalPrice"
        :price-error="priceError"
        :original-price-error="originalPriceError"
        :price-required="false"
      />
      <div class="grid grid-cols-3 items-start gap-4 sm:grid-cols-4">
        <FormControl
          v-model.number="draft.weight"
          class="col-span-3 sm:col-span-1"
          type="number"
          inputmode="decimal"
          :label="__('Weight (kg)')"
          placeholder="0"
        />
        <FormControl
          v-for="axis in PACKAGE_FIELDS"
          :key="axis"
          v-model.number="draft[axis]"
          type="number"
          inputmode="decimal"
          :label="packageLabels[axis]"
          placeholder="0"
        />
      </div>
    </div>
  </ProductSection>
</template>
