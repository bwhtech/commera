<script setup>
import { computed, reactive, ref, useId } from 'vue'
import { Button, Checkbox, FormControl, SettingsBody, TabButtons, TextInput, toast } from 'frappe-ui'
import { money, symbolFor } from '../../data/format'
import { priceSummary, stepPrice } from '../../data/deliveryOptions'
import { __ } from '../../data/translation'
import SettingsConfigHeader from './SettingsConfigHeader.vue'
import StackedSettingsRow from './StackedSettingsRow.vue'

const props = defineProps({
  // Null while creating; the row being edited otherwise.
  option: { type: Object, default: null },
  providers: { type: Array, default: () => [] },
  currency: { type: String, default: '' },
  submit: { type: Function, required: true },
})

const emit = defineEmits(['back'])

// The submit button sits outside the form, so `form` is what runs each field's `required`.
const formId = useId()

const isEdit = computed(() => Boolean(props.option))
const moneyUnit = symbolFor(props.currency || undefined)
const canPriceLive = computed(() => props.providers.length > 0)

const PRICE_TYPES = computed(() => [
  { label: __('Flat'), value: 'Flat' },
  { label: __('Order value'), value: 'Order value' },
  { label: __('Live'), value: 'Live', disabled: !canPriceLive.value && values.price_type !== 'Live' },
])

const COURIER_CHOICES = [
  { label: __('Cheapest'), value: 'Cheapest' },
  { label: __('Fastest'), value: 'Fastest' },
  { label: __('One courier'), value: 'One courier' },
]

const providerChoices = computed(() => props.providers.map((provider) => ({ label: provider, value: provider })))

const title = ref(props.option?.title ?? '')
const saving = ref(false)

const values = reactive({
  price_type: props.option?.price_type || 'Flat',
  courier_choice: props.option?.courier_choice || 'Cheapest',
  provider: props.option?.provider || props.providers[0] || '',
  service_code: props.option?.service_code ?? '',
  markup_percent: props.option?.markup_percent ?? 0,
  handling_fee: props.option?.handling_fee ?? 0,
  backup_charge: props.option?.backup_charge ?? 0,
  carrier: props.option?.carrier ?? '',
  delivery_time: props.option?.delivery_time ?? '',
})

let nextKey = 0
const toStep = (step = {}) => ({
  key: nextKey++,
  from_value: String(Number(step.from_value) || 0),
  shipping_amount: step.free_shipping ? '' : String(Number(step.shipping_amount) || ''),
  free_shipping: Boolean(step.free_shipping),
})

const steps = ref((props.option?.price_steps?.length ? props.option.price_steps : [{}]).map(toStep))

const isLive = computed(() => values.price_type === 'Live')
const isFlat = computed(() => values.price_type === 'Flat')
const flatStep = computed(() => steps.value[0])

function addStep() {
  const highest = Math.max(0, ...steps.value.map((step) => Number(step.from_value) || 0))
  steps.value.push(toStep({ from_value: highest + 500 }))
}

function removeStep(key) {
  steps.value = steps.value.filter((step) => step.key !== key)
}

const parsedSteps = computed(() =>
  (isFlat.value ? [flatStep.value] : steps.value)
    .map((step) => ({
      from_value: isFlat.value ? 0 : Number(step.from_value) || 0,
      shipping_amount: step.free_shipping ? 0 : Number(step.shipping_amount) || 0,
      free_shipping: step.free_shipping || !(Number(step.shipping_amount) > 0) ? 1 : 0,
    }))
    .sort((first, second) => first.from_value - second.from_value),
)

const stepError = computed(() => {
  if (isLive.value) return ''
  const fromValues = parsedSteps.value.map((step) => step.from_value)
  if (new Set(fromValues).size !== fromValues.length) return __('Two price steps start at the same order total.')
  return ''
})

// What a shopper reads at checkout, for a cart in the middle of the steps' range.
const preview = computed(() => {
  const name = (isEdit.value ? props.option.title : title.value.trim()) || __('This option')
  const time = values.delivery_time.trim()
  if (isLive.value) return __('Checkout: {0}', [[name, priceSummary(values), time].filter(Boolean).join(' · ')])

  const ordered = parsedSteps.value
  const cart = ordered.length > 1 ? ordered[1].from_value + 150 : 0
  const covering = [...ordered].reverse().find((step) => step.from_value <= cart)
  if (!covering) return ''

  const line = [name, stepPrice(covering), time].filter(Boolean).join(' · ')
  return ordered.length > 1 ? __('Checkout: {0} for a {1} cart.', [line, money(cart)]) : __('Checkout: {0}', [line])
})

async function save() {
  if (stepError.value) return
  saving.value = true
  try {
    // The server refuses a title on an edit: it is read-only once an order can carry it.
    const payload = isEdit.value ? { ...values } : { ...values, title: title.value.trim() }
    const saved = await props.submit(payload, isLive.value ? [] : parsedSteps.value)
    if (!saved) return

    toast.success(isEdit.value ? __('Delivery option saved') : __('Delivery option added'))
    emit('back')
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <SettingsConfigHeader
    :title="isEdit ? option.title : __('Add a delivery option')"
    :description="__('What shoppers pick at checkout, and what it costs them.')"
    @back="emit('back')"
  >
    <template #actions>
      <Button
        type="submit"
        :form="formId"
        variant="solid"
        theme="gray"
        :loading="saving"
        :disabled="Boolean(stepError)"
        :label="isEdit ? __('Save') : __('Add')"
      />
    </template>
  </SettingsConfigHeader>

  <SettingsBody v-scroll-fade>
    <form :id="formId" @submit.prevent="save">
      <div class="divide-y divide-outline-gray-1">
        <StackedSettingsRow
          v-if="isEdit"
          :title="__('Name at checkout')"
          :description="__('Orders are stored against this name, so it cannot be changed.')"
        >
          <p class="text-base text-ink-gray-7">{{ option.title }}</p>
        </StackedSettingsRow>

        <div v-else class="py-3.5">
          <FormControl
            v-model="title"
            :label="__('Name at checkout')"
            required
            :placeholder="__('Standard delivery')"
            :description="__('What shoppers read beside the price. It cannot be changed later.')"
          />
        </div>

        <StackedSettingsRow
          :title="__('Price')"
          :description="canPriceLive ? undefined : __('Live needs a provider. Connect one above.')"
        >
          <TabButtons v-model="values.price_type" size="sm" :options="PRICE_TYPES" :aria-label="__('Price')" />
        </StackedSettingsRow>

        <div v-if="isFlat" class="py-3.5">
          <FormControl
            v-model="flatStep.shipping_amount"
            type="text"
            inputmode="decimal"
            :label="__('Shopper pays')"
            :placeholder="__('0 for free delivery')"
          >
            <template #prefix><span class="text-sm text-ink-gray-5">{{ moneyUnit }}</span></template>
          </FormControl>
        </div>

        <div v-else-if="!isLive" class="flex flex-col gap-2 py-3.5">
          <p class="text-base font-medium text-ink-gray-8">{{ __('Price steps') }}</p>

          <div class="grid grid-cols-[1fr_1fr_auto_auto] items-center gap-x-3 gap-y-2">
            <span class="text-p-sm text-ink-gray-5">{{ __('Order total from') }}</span>
            <span class="text-p-sm text-ink-gray-5">{{ __('Shopper pays') }}</span>
            <span class="text-p-sm text-ink-gray-5">{{ __('Free') }}</span>
            <span />

            <template v-for="step in steps" :key="step.key">
              <TextInput
                v-model="step.from_value"
                type="text"
                inputmode="decimal"
                :aria-label="__('Order total from')"
              >
                <template #prefix><span class="text-sm text-ink-gray-5">{{ moneyUnit }}</span></template>
              </TextInput>
              <TextInput
                v-model="step.shipping_amount"
                type="text"
                inputmode="decimal"
                :disabled="step.free_shipping"
                :placeholder="step.free_shipping ? __('Free') : '0'"
                :aria-label="__('Shopper pays')"
              >
                <template #prefix><span class="text-sm text-ink-gray-5">{{ moneyUnit }}</span></template>
              </TextInput>
              <Checkbox v-model="step.free_shipping" :aria-label="__('Free')" />
              <Button
                icon="lucide-x"
                variant="ghost"
                :disabled="steps.length === 1"
                :aria-label="__('Remove price step')"
                @click="removeStep(step.key)"
              />
            </template>
          </div>

          <p v-if="stepError" class="flex items-start gap-1.5 text-p-sm text-ink-red-6" role="alert">
            <span class="lucide-circle-alert mt-0.5 size-4 shrink-0" aria-hidden="true" />
            {{ stepError }}
          </p>

          <div>
            <Button
              :label="__('Add a price step')"
              icon-left="lucide-plus"
              variant="subtle"
              theme="gray"
              @click="addStep"
            />
          </div>
        </div>

        <div v-else class="grid grid-cols-1 gap-x-3 gap-y-4 py-3.5 sm:grid-cols-2">
          <FormControl v-model="values.provider" type="select" :label="__('Provider')" :options="providerChoices" />
          <FormControl
            v-model="values.courier_choice"
            type="select"
            :label="__('Courier')"
            :options="COURIER_CHOICES"
            :description="__('Which quote the shopper pays, and which courier is booked.')"
          />
          <FormControl
            v-if="values.courier_choice === 'One courier'"
            v-model="values.service_code"
            :label="__('Courier ID')"
            required
            :description="__('The courier id the provider quotes and books.')"
          />
          <FormControl v-model="values.markup_percent" type="number" :label="__('Markup')">
            <template #suffix><span class="text-sm text-ink-gray-5">%</span></template>
          </FormControl>
          <FormControl v-model="values.handling_fee" type="number" :label="__('Handling')">
            <template #prefix><span class="text-sm text-ink-gray-5">{{ moneyUnit }}</span></template>
          </FormControl>
          <FormControl
            v-model="values.backup_charge"
            type="number"
            :label="__('If no live price')"
            :description="__('Charged when the provider has no quote. 0 hides the option then.')"
          >
            <template #prefix><span class="text-sm text-ink-gray-5">{{ moneyUnit }}</span></template>
          </FormControl>
        </div>

        <div v-if="!isLive" class="py-3.5">
          <FormControl
            v-model="values.carrier"
            :label="__('Delivered by')"
            :placeholder="__('Your own van, or a local courier')"
            :description="__('Who takes it to the shopper. Shown on the order, not at checkout.')"
          />
        </div>

        <div class="py-3.5">
          <FormControl
            v-model="values.delivery_time"
            :label="__('Delivery time')"
            :placeholder="__('1–2 days')"
            :description="__('Shown beside the price at checkout.')"
          />
        </div>

        <p v-if="preview" class="py-3.5 text-p-sm text-ink-gray-6">{{ preview }}</p>
      </div>
    </form>
  </SettingsBody>
</template>
