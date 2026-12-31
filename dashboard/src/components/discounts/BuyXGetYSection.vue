<script setup>
import { computed, ref } from 'vue'
import { TabButtons } from 'frappe-ui'
import FormSection from '../FormSection.vue'
import NumberField from './NumberField.vue'
import OptionalFieldButton from './OptionalFieldButton.vue'
import Reveal from './Reveal.vue'
import TargetPicker from './TargetPicker.vue'
import { symbolFor } from '../../data/format'
import { __ } from '../../data/translation'

const discount = defineModel('discount', { type: Object, required: true })
defineProps({ errors: { type: Object, default: () => ({}) } })

const REQUIREMENTS = [
  { label: __('Number of items'), value: 'Quantity' },
  { label: __('Amount spent'), value: 'Amount' },
]
const REWARDS = [
  { label: __('Free'), value: 'Free' },
  { label: __('Percentage off'), value: 'Percentage' },
  { label: __('Amount off'), value: 'Fixed Amount' },
]

const symbol = computed(() => symbolFor(discount.value.currency || undefined))

// 50% is not ₹50, so each type keeps its own number.
const valueByType = {}
const rewardType = computed({
  get: () => discount.value.get_value_type,
  set(type) {
    valueByType[discount.value.get_value_type] = discount.value.get_value
    Object.assign(discount.value, { get_value_type: type, get_value: valueByType[type] ?? 0 })
  },
})
const thresholdByType = {}
const buyRequirement = computed({
  get: () => discount.value.buy_requirement,
  set(type) {
    thresholdByType[discount.value.buy_requirement] = discount.value.buy_value
    Object.assign(discount.value, { buy_requirement: type, buy_value: thresholdByType[type] ?? 0 })
  },
})
const showsUses = ref(Boolean(Number(discount.value.uses_per_order)))
</script>

<template>
  <FormSection :title="__('Customer buys')">
    <div class="space-y-4">
      <TabButtons v-model="buyRequirement" size="sm" :options="REQUIREMENTS" :aria-label="__('Customer buys')" />
      <div class="grid gap-4 sm:grid-cols-[8rem_minmax(0,1fr)]">
        <NumberField
          v-model="discount.buy_value"
          :whole="discount.buy_requirement === 'Quantity'"
          :label="discount.buy_requirement === 'Quantity' ? __('Quantity') : __('Spend at least')"
          :prefix="discount.buy_requirement === 'Quantity' ? '' : symbol"
          :error="errors.buy_value"
        />
        <TargetPicker v-model="discount.targets" role="Buys" target-type="Item" :label="__('Any of these products')" :placeholder="__('Search products')" :error="errors.buys" />
      </div>
    </div>
  </FormSection>

  <FormSection :title="__('Customer gets')">
    <template v-if="discount.buy_requirement !== 'Amount'" #actions>
      <OptionalFieldButton
        v-model:open="showsUses"
        :add-label="__('Limit uses per order')"
        :remove-label="__('Remove limit')"
        @remove="discount.uses_per_order = 0"
      />
    </template>
    <div class="space-y-4">
      <div class="grid gap-4 sm:grid-cols-[8rem_minmax(0,1fr)]">
        <NumberField v-model="discount.get_quantity" whole :label="__('Quantity')" :error="errors.get_quantity" />
        <TargetPicker v-model="discount.targets" role="Gets" target-type="Item" :label="__('Any of these products')" :placeholder="__('Search products')" :error="errors.gets" />
      </div>
      <p class="!mt-2 text-p-sm text-ink-gray-6">{{ __('Shoppers add these to the cart themselves.') }}</p>
      <div class="space-y-1.5">
        <p class="text-sm leading-tighter text-ink-gray-6">{{ __('Discount on these') }}</p>
        <TabButtons v-model="rewardType" size="sm" :options="REWARDS" :aria-label="__('Discount on these')" />
      </div>
      <Reveal :open="discount.get_value_type !== 'Free'">
        <NumberField
          v-model="discount.get_value"
          class="sm:w-48"
          :label="discount.get_value_type === 'Percentage' ? __('Percentage off') : __('Amount off each')"
          :prefix="discount.get_value_type === 'Percentage' ? '' : symbol"
          :suffix="discount.get_value_type === 'Percentage' ? '%' : ''"
          :error="errors.get_value"
        />
      </Reveal>
      <p v-if="discount.buy_requirement === 'Amount'" class="text-p-sm text-ink-gray-6">
        {{ __('Applies once per order when using an amount spent requirement.') }}
      </p>
      <Reveal :open="discount.buy_requirement !== 'Amount' && showsUses" focus>
        <NumberField v-model="discount.uses_per_order" whole class="sm:w-48" :label="__('Uses per order')" :placeholder="__('No limit')" :error="errors.uses_per_order" />
      </Reveal>
    </div>
  </FormSection>
</template>
