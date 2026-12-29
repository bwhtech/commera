<script setup>
import { computed, nextTick, ref } from 'vue'
import { Button, Checkbox, FormControl, TabButtons } from 'frappe-ui'
import FormSection from '../FormSection.vue'
import NumberField from './NumberField.vue'
import OptionalFieldButton from './OptionalFieldButton.vue'
import Reveal from './Reveal.vue'
import { symbolFor } from '../../data/format'
import { __ } from '../../data/translation'

const discount = defineModel('discount', { type: Object, required: true })
const props = defineProps({
  currencies: { type: Array, default: () => [] },
  companyCurrency: { type: String, default: '' },
  errors: { type: Object, default: () => ({}) },
})

const VALUE_TYPES = [
  { label: __('Percentage'), value: 'Percentage' },
  { label: __('Fixed amount'), value: 'Fixed Amount' },
]

const EXAMPLE_TIERS = {
  Percentage: [{ minimum_subtotal: 2000, value: 5 }, { minimum_subtotal: 5000, value: 10 }],
  'Fixed Amount': [{ minimum_subtotal: 2000, value: 100 }, { minimum_subtotal: 5000, value: 300 }],
}

const isFixed = computed(() => discount.value.value_type === 'Fixed Amount')
const isOrder = computed(() => discount.value.discount_type === 'Amount Off Order')
const currency = computed({
  get: () => discount.value.currency || props.companyCurrency,
  set: (value) => (discount.value.currency = value),
})
const symbol = computed(() => symbolFor(currency.value))
const valueLabel = computed(() => (isFixed.value ? __('Amount off') : __('Percentage off')))

const tierOption = ref(null)
const showsCap = ref(Boolean(Number(discount.value.maximum_discount)))
const needsTier = computed(() => props.errors.tiers?.length === 0)
const showsCurrency = ref(currency.value !== props.companyCurrency)
const canPickCurrency = computed(() => isFixed.value && props.currencies.length > 1)

// 10% is not ₹10, so each type keeps its own numbers: a switch brings back what that type last had.
const numbersByType = {}
const valueType = computed({
  get: () => discount.value.value_type,
  set(type) {
    const { value, tiers, tiered, value_type: previous } = discount.value
    if (type === previous) return
    numbersByType[previous] = { value, tiers }
    const { value: nextValue = 0, tiers: ownTiers = [] } = numbersByType[type] ?? {}
    const nextTiers = tiered && !ownTiers.length ? structuredClone(EXAMPLE_TIERS[type]) : ownTiers
    Object.assign(discount.value, { value_type: type, value: nextValue, tiers: nextTiers })
  },
})

// Turned on with nothing in it, the option starts from an example to change rather than an empty table.
function setTiered(tiered) {
  discount.value.tiered = tiered ? 1 : 0
  if (tiered && !discount.value.tiers.length) discount.value.tiers = structuredClone(EXAMPLE_TIERS[valueType.value])
}

function addTier() {
  const last = discount.value.tiers.at(-1)
  discount.value.tiers.push({
    minimum_subtotal: Number(last?.minimum_subtotal ?? 0) + 2000,
    value: Number(last?.value ?? 0) + (isFixed.value ? 100 : 5),
  })
}

// Without its last tier the option has nothing left to say, so it turns itself off.
async function removeTier(index) {
  discount.value.tiers.splice(index, 1)
  if (!discount.value.tiers.length) setTiered(false)
  await nextTick()
  // Its button is gone, so focus moves to the next tier's, or back to the option itself.
  const buttons = tierOption.value.querySelectorAll('[data-remove-tier]')
  const next = discount.value.tiered ? buttons[Math.min(index, buttons.length - 1)] : tierOption.value.querySelector('input, [role=checkbox]')
  next?.focus()
}
</script>

<template>
  <FormSection :title="__('Value')">
    <template v-if="!isFixed || canPickCurrency" #actions>
      <OptionalFieldButton
        v-if="!isFixed"
        v-model:open="showsCap"
        :add-label="__('Add maximum discount')"
        :remove-label="__('Remove maximum discount')"
        @remove="discount.maximum_discount = 0"
      />
      <OptionalFieldButton
        v-else
        v-model:open="showsCurrency"
        :add-label="__('Use another currency')"
        :remove-label="__('Use store currency')"
        @remove="currency = companyCurrency"
      />
    </template>

    <div class="space-y-4">
      <TabButtons v-model="valueType" size="sm" :options="VALUE_TYPES" :aria-label="__('Value type')" />

      <!-- Each field brings its own space above, so one leaves without a jump. -->
      <div class="!mt-0 grid gap-x-4 sm:grid-cols-2">
        <Reveal :open="!discount.tiered || !isOrder">
          <NumberField
            v-model="discount.value"
            :label="valueLabel"
            :prefix="isFixed ? symbol : ''"
            :suffix="isFixed ? '' : '%'"
            :error="errors.value"
          />
        </Reveal>
        <FormControl
          v-if="discount.discount_type === 'Amount Off Products' && isFixed"
          v-model="discount.fixed_applies_to"
          type="select"
          class="pt-4"
          :label="__('Taken off')"
          :options="[
            { label: __('Each product'), value: 'Each Item' },
            { label: __('Once per order'), value: 'Once Per Order' },
          ]"
        />
        <Reveal :open="!isFixed && showsCap" focus>
          <NumberField
            v-model="discount.maximum_discount"
            :label="__('Maximum discount')"
            :prefix="symbol"
            :placeholder="__('Such as {0}', ['500'])"
          />
        </Reveal>
      </div>

      <Reveal :open="canPickCurrency && showsCurrency" focus>
        <FormControl
          v-model="currency"
          type="select"
          class="sm:w-[calc(50%-0.5rem)]"
          :label="__('Currency')"
          :options="currencies"
          :description="__('Converted for carts in another currency.')"
        />
      </Reveal>

      <div v-if="isOrder" ref="tierOption" class="space-y-4">
        <!-- A checkbox is inline, so each takes a block of its own. -->
        <div>
          <Checkbox
            :model-value="discount.tiered"
            :label="__('Spend more, save more')"
            :description="__('Give a bigger discount on bigger orders.')"
            @update:model-value="setTiered"
          />
        </div>
        <Reveal :open="Boolean(discount.tiered)">
          <div class="space-y-2" role="group" :aria-label="__('Spend more, save more')">
            <div
              v-for="(tier, index) in discount.tiers"
              :key="index"
              class="grid grid-cols-[minmax(0,1fr)_minmax(0,1fr)_auto] items-start gap-2"
            >
              <NumberField
                v-model="tier.minimum_subtotal"
                :label="index ? undefined : __('Spend from')"
                :aria-label="__('Tier {0} spend from', [index + 1])"
                :prefix="symbol"
                :placeholder="__('Any amount')"
                :error="errors.tier_spends?.[index] || undefined"
              />
              <NumberField
                v-model="tier.value"
                :label="index ? undefined : valueLabel"
                :aria-label="__('Tier {0} {1}', [index + 1, valueLabel])"
                :prefix="isFixed ? symbol : ''"
                :suffix="isFixed ? '' : '%'"
                :error="errors.tiers?.[index] || undefined"
              />
              <!-- Level with the fields: the first row's sit under their labels. -->
              <Button
                class="touch-target"
                :class="{ 'mt-[1.375rem]': !index }"
                icon="lucide-x"
                variant="ghost"
                data-remove-tier
                :aria-label="__('Remove tier {0}', [index + 1])"
                @click="removeTier(index)"
              />
            </div>
            <Button class="touch-target" :label="__('Add tier')" icon-left="lucide-plus" :aria-invalid="needsTier || undefined" @click="addTier" />
            <p v-if="needsTier" role="alert" class="text-p-sm text-ink-red-7">{{ __('Add at least one tier.') }}</p>
          </div>
        </Reveal>
        <div><Checkbox v-model="discount.exclude_sale_items" :label="__('Skip items already on sale')" /></div>
      </div>
    </div>
  </FormSection>
</template>
