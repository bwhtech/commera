<script setup>
import { computed, ref } from 'vue'
import { MultiSelect } from 'frappe-ui'
import FormSection from '../FormSection.vue'
import NumberField from './NumberField.vue'
import OptionalFieldButton from './OptionalFieldButton.vue'
import Reveal from './Reveal.vue'
import { symbolFor } from '../../data/format'

const discount = defineModel('discount', { type: Object, required: true })
defineProps({
  deliveryOptions: { type: Array, default: () => [] },
  errors: { type: Object, default: () => ({}) },
})

const symbol = computed(() => symbolFor(discount.value.currency || undefined))
const showsRate = ref(Boolean(Number(discount.value.maximum_shipping_rate)))

// Stored one title per line, the way Desk shows it; the picker edits it as a list.
const chosenOptions = computed({
  get: () => (discount.value.delivery_options || '').split('\n').filter(Boolean),
  set: (titles) => (discount.value.delivery_options = titles.join('\n')),
})
</script>

<template>
  <FormSection :title="__('Delivery')">
    <template #actions>
      <OptionalFieldButton
        v-model:open="showsRate"
        :add-label="__('Limit delivery price')"
        :remove-label="__('Remove limit')"
        @remove="discount.maximum_shipping_rate = 0"
      />
    </template>
    <div class="space-y-4">
      <div class="grid gap-4 sm:grid-cols-2">
        <NumberField
          v-model="discount.shipping_percentage"
          :label="__('Off the delivery charge')"
          suffix="%"
          :description="errors.shipping_percentage ? undefined : __('100% makes delivery free.')"
          :error="errors.shipping_percentage"
        />
        <MultiSelect v-model="chosenOptions" :options="deliveryOptions" :label="__('Delivery options')" :placeholder="__('Every delivery option')" />
      </div>
      <Reveal :open="showsRate" focus>
        <NumberField
          v-model="discount.maximum_shipping_rate"
          class="sm:w-[calc(50%-0.5rem)]"
          :label="__('Only when delivery costs up to')"
          :prefix="symbol"
          :placeholder="__('Any price')"
        />
      </Reveal>
    </div>
  </FormSection>
</template>
