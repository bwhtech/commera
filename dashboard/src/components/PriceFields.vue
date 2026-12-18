<script setup>
import { computed, nextTick, ref } from 'vue'
import { Button, FormControl } from 'frappe-ui'
import { symbolFor } from '../data/format'
import { hasPrice } from '../data/product'
import { __ } from '../data/translation'

const props = defineProps({
  priceError: { type: String, default: '' },
  originalPriceError: { type: String, default: '' },
  // A line under Price, such as "Same price for every size of Black."
  priceDescription: { type: String, default: '' },
  priceVaries: { type: Boolean, default: false },
  originalPriceVaries: { type: Boolean, default: false },
  showDiscountHint: { type: Boolean, default: true },
})

const price = defineModel('price', { default: null })
const originalPrice = defineModel('originalPrice', { default: null })

const currencySymbol = symbolFor()
const revealed = ref(false)
const showDiscount = computed(() => revealed.value || props.originalPriceVaries || hasPrice(originalPrice.value))

const listPrice = computed({
  get: () => (showDiscount.value ? originalPrice.value : price.value),
  set: (value) => {
    if (showDiscount.value) originalPrice.value = value
    else price.value = value
  },
})
const listPriceVaries = computed(() => (showDiscount.value ? props.originalPriceVaries : props.priceVaries))

const discountField = ref(null)
const addButton = ref(null)

async function removeDiscount() {
  price.value = originalPrice.value
  originalPrice.value = null
  revealed.value = false
  await nextTick()
  addButton.value?.$el?.focus()
}

async function addDiscount() {
  originalPrice.value = price.value
  price.value = null
  revealed.value = true
  await nextTick()
  discountField.value?.querySelector('input')?.focus()
}
</script>

<template>
  <div>
    <div
      class="grid grid-cols-1 items-start gap-4"
      :class="{ 'sm:grid-cols-2': showDiscount }"
      @focusin="revealed = revealed || showDiscount"
    >
      <FormControl
        v-model.number="listPrice"
        type="number"
        inputmode="decimal"
        :label="__('Price')"
        :placeholder="listPriceVaries ? __('Varies') : '0'"
        :error="showDiscount ? '' : props.priceError"
        :description="props.priceDescription || undefined"
        :required="!listPriceVaries"
      >
        <template #prefix>
          <span class="text-base text-ink-gray-6">{{ currencySymbol }}</span>
        </template>
      </FormControl>

      <!-- The × sits in the field's own suffix, which frappe-ui centres on the input, so it lines up
           whatever the label, description or error around the input measure. -->
      <div v-if="showDiscount" ref="discountField">
        <FormControl
          v-model.number="price"
          type="number"
          inputmode="decimal"
          :label="__('Discounted price')"
          :description="props.showDiscountHint ? __('Shown with the regular price struck through.') : undefined"
          :error="props.priceError || props.originalPriceError"
          :placeholder="props.priceVaries ? __('Varies') : '0'"
        >
          <template #prefix>
            <span class="text-base text-ink-gray-6">{{ currencySymbol }}</span>
          </template>
          <template v-if="!props.originalPriceVaries" #suffix>
            <Button
              size="xs"
              variant="ghost"
              icon="lucide-x"
              :aria-label="__('Remove discounted price')"
              :tooltip="__('Remove discounted price')"
              @click="removeDiscount"
            />
          </template>
        </FormControl>
      </div>
    </div>
    <!-- -ms-2 lines the ghost button's text up with the field labels: its own px-2 would indent it. -->
    <Button
      v-if="!showDiscount"
      ref="addButton"
      class="mt-1.5 -ms-2"
      variant="ghost"
      icon-left="lucide-plus"
      :label="__('Add discounted price')"
      @click="addDiscount"
    />
  </div>
</template>
