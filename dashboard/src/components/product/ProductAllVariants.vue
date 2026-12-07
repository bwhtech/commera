<script setup>
import PriceFields from '../PriceFields.vue'
import ProductSection from './ProductSection.vue'

defineProps({
  draft: { type: Object, required: true },
  draftVersion: { type: Number, default: 0 },
  varies: { type: Array, default: () => [] },
  priceError: { type: String, default: '' },
  originalPriceError: { type: String, default: '' },
})
</script>

<template>
  <ProductSection
    id="product-all-variants"
    :title="__('All variants')"
    :hint="__('A value set here applies to every variant.')"
  >
    <PriceFields
      :key="draftVersion"
      v-model:price="draft.sharedPrice"
      v-model:original-price="draft.sharedOriginalPrice"
      :price-varies="varies.includes('price')"
      :original-price-varies="varies.includes('originalPrice')"
      :price-error="priceError"
      :original-price-error="originalPriceError"
    />
  </ProductSection>
</template>
