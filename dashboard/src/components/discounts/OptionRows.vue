<script setup>
import { computed } from 'vue'
import { Checkbox, FormControl, MultiSelect, Radio, RadioGroup } from 'frappe-ui'
import NumberField from './NumberField.vue'
import OptionRow from './OptionRow.vue'
import Reveal from './Reveal.vue'
import SearchMultiSelect from './SearchMultiSelect.vue'
import { audienceLine, combinationLine, limitLines, minimumLine, paymentLine } from '../../data/discounts'
import { symbolFor } from '../../data/format'
import { __ } from '../../data/translation'

const discount = defineModel('discount', { type: Object, required: true })
// Which rows are open, held by the page: it opens the one a failed save or a notice points at.
const openRows = defineModel('openRows', { type: Object, required: true })
const props = defineProps({
  options: { type: Object, required: true },
  errors: { type: Object, default: () => ({}) },
})

const symbol = computed(() => symbolFor(discount.value.currency || undefined))
const hasMinimum = computed(() => discount.value.discount_type !== 'Buy X Get Y')
const isTiered = computed(() => discount.value.discount_type === 'Amount Off Order' && Boolean(discount.value.tiered))
const minimumSummary = computed(
  () => minimumLine(discount.value) ?? (discount.value.minimum_requirement === 'None' ? __('No minimum') : __('Not filled in yet')),
)
const hasAccounting = computed(
  () => props.options.campaigns.length > 0 || Boolean(discount.value.campaign || discount.value.discount_account),
)

const audienceSummary = computed(() =>
  [audienceLine(discount.value) ?? __('Everyone'), paymentLine(discount.value)].filter(Boolean).join(' · '),
)
const limitSummary = computed(() => limitLines(discount.value).join(' · ') || __('No limits'))
const accountingSummary = computed(
  () => [discount.value.campaign, discount.value.discount_account].filter(Boolean).join(' · ') || __('Store default'),
)

const customerGroups = computed({
  get: () => discount.value.customer_groups.map((row) => row.customer_group),
  set: (groups) => (discount.value.customer_groups = groups.map((customer_group) => ({ customer_group }))),
})

const customerNames = computed(() =>
  Object.fromEntries(discount.value.customers.map((row) => [row.customer, row.customer_name || row.customer])),
)
const customers = computed({
  get: () => discount.value.customers.map((row) => row.customer),
  set: (names) => (discount.value.customers = names.map((customer) => ({ customer, customer_name: customerNames.value[customer] }))),
})
</script>

<template>
  <div class="divide-y divide-outline-gray-1 overflow-hidden rounded-5 border border-outline-gray-1">
    <OptionRow v-if="hasMinimum" v-model:open="openRows.minimum" :title="__('Minimum purchase')" :summary="minimumSummary">
      <p v-if="isTiered" class="text-p-sm text-ink-gray-6">{{ __('Orders must meet this as well as a spend tier.') }}</p>
      <RadioGroup v-model="discount.minimum_requirement" :aria-label="__('Minimum purchase')">
        <Radio value="None" :label="__('No minimum')" />
        <Radio value="Subtotal" :label="__('Amount spent')" />
        <Radio value="Quantity" :label="__('Number of items')" />
      </RadioGroup>
      <Reveal :open="discount.minimum_requirement !== 'None'">
        <NumberField
          v-if="discount.minimum_requirement === 'Quantity'"
          v-model="discount.minimum_quantity"
          whole
          class="sm:w-48"
          :label="__('At least this many items')"
          :error="errors.minimum"
        />
        <NumberField v-else v-model="discount.minimum_subtotal" class="sm:w-48" :label="__('Spend at least')" :prefix="symbol" :error="errors.minimum" />
      </Reveal>
    </OptionRow>

    <OptionRow v-model:open="openRows.audience" :title="__('Who can use it')" :summary="audienceSummary">
      <RadioGroup v-model="discount.eligibility" :aria-label="__('Who can use it')">
        <Radio value="Everyone" :label="__('Everyone')" />
        <Radio value="First Order" :label="__('First order only')" />
        <Radio value="Customer Groups" :label="__('Customer groups')" :description="__('They must be signed in.')" />
        <Radio value="Specific Customers" :label="__('Specific customers')" :description="__('They must be signed in.')" />
      </RadioGroup>
      <Reveal :open="discount.eligibility === 'Customer Groups'">
        <MultiSelect
          v-model="customerGroups"
          :options="options.customer_groups"
          :label="__('Customer groups')"
          :placeholder="__('Choose customer groups')"
          :error="errors.customer_groups"
        />
      </Reveal>
      <Reveal :open="discount.eligibility === 'Specific Customers'">
        <SearchMultiSelect
          v-model="customers"
          target-type="Customer"
          :label="__('Customers')"
          :placeholder="__('Search customers')"
          :known-labels="customerNames"
          :error="errors.customers"
        />
      </Reveal>
      <FormControl
        v-model="discount.payment_condition"
        type="select"
        :label="__('Payment method')"
        class="sm:w-72"
        :options="[
          { label: __('Any payment method'), value: 'Any' },
          { label: __('Prepaid only'), value: 'Prepaid' },
          { label: __('Cash on delivery only'), value: 'Cash On Delivery' },
        ]"
      />
    </OptionRow>

    <OptionRow id="discount-limits" v-model:open="openRows.limits" :title="__('Limits')" :summary="limitSummary">
      <div class="grid gap-4 sm:grid-cols-2">
        <NumberField id="discount-uses" v-model="discount.usage_limit" whole :label="__('Total uses')" :placeholder="__('No limit')" :error="errors.usage_limit" />
        <NumberField
          id="discount-budget"
          v-model="discount.budget"
          :label="__('Budget')"
          :prefix="symbol"
          :placeholder="__('No limit')"
          :description="__('Stops once shoppers have saved this much.')"
        />
      </div>
      <Checkbox v-model="discount.once_per_customer" :label="__('Once per customer')" />
    </OptionRow>

    <OptionRow v-model:open="openRows.combinations" :title="__('Combinations')" :summary="combinationLine(discount)">
      <p class="text-p-sm text-ink-gray-6">{{ __('Works together with other discounts that also allow it.') }}</p>
      <div class="flex flex-col gap-3">
        <Checkbox v-model="discount.combines_with_product" :label="__('Product discounts')" />
        <Checkbox v-model="discount.combines_with_order" :label="__('Order discounts')" />
        <Checkbox v-model="discount.combines_with_shipping" :label="__('Shipping discounts')" />
      </div>
    </OptionRow>

    <OptionRow v-if="hasAccounting || options.discount_accounts.length" v-model:open="openRows.accounting" :title="__('Campaign and accounting')" :summary="accountingSummary">
      <div class="grid gap-4 sm:grid-cols-2">
        <FormControl v-if="hasAccounting" v-model="discount.campaign" type="select" :label="__('Campaign')" :placeholder="__('None')" :options="['', ...options.campaigns]" />
        <FormControl
          v-model="discount.discount_account"
          type="select"
          :label="__('Discount account')"
          :placeholder="__('Store default')"
          :options="['', ...options.discount_accounts]"
        />
      </div>
    </OptionRow>
  </div>
</template>
