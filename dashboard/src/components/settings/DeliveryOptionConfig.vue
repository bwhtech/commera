<script setup>
import { computed, reactive, ref, useId } from 'vue'
import { Button, FormControl, SettingsBody, Switch, toast } from 'frappe-ui'
import { symbolFor } from '../../data/format'
import { __ } from '../../data/translation'
import SettingsConfigHeader from './SettingsConfigHeader.vue'
import StackedSettingsRow from './StackedSettingsRow.vue'

const props = defineProps({
  // Null while creating; the row being edited otherwise.
  option: { type: Object, default: null },
  // Who delivers a new service: the group it was added from.
  provider: { type: String, default: '' },
  providers: { type: Array, default: () => [] },
  offlineProvider: { type: String, default: '' },
  currency: { type: String, default: '' },
  submit: { type: Function, required: true },
})

const emit = defineEmits(['back', 'saved'])

// The submit button sits outside the form, so `form` is what runs each field's `required`.
const formId = useId()

const isEdit = computed(() => Boolean(props.option))
const moneyUnit = symbolFor(props.currency || undefined)

const COURIER_CHOICES = [
  { label: __('Cheapest'), value: 'Cheapest' },
  { label: __('Fastest'), value: 'Fastest' },
  { label: __('One courier'), value: 'One courier' },
]

const providerChoices = computed(() =>
  props.providers.map((provider) => ({ label: provider, value: provider })),
)

const title = ref(props.option?.title ?? '')
const saving = ref(false)

const values = reactive({
  provider: props.option?.provider || props.provider || props.offlineProvider,
  enabled: props.option ? Boolean(props.option.enabled) : true,
  carrier: props.option?.carrier ?? '',
  delivery_time: props.option?.delivery_time ?? '',
  description: props.option?.description ?? '',
  courier_choice: props.option?.courier_choice || 'Cheapest',
  service_code: props.option?.service_code ?? '',
  markup_percent: props.option?.markup_percent ?? 0,
  handling_fee: props.option?.handling_fee ?? 0,
  backup_charge: props.option?.backup_charge ?? 0,
})

const isLive = computed(() => values.provider !== props.offlineProvider)

function getPayload() {
  const { courier_choice, service_code, markup_percent, handling_fee, backup_charge, ...shared } = values
  const payload = { ...shared, enabled: values.enabled ? 1 : 0 }
  if (isLive.value) {
    Object.assign(payload, { courier_choice, service_code, markup_percent, handling_fee, backup_charge })
  }
  // The server refuses a title on an edit: it is read-only once an order can carry it.
  if (!isEdit.value) payload.title = title.value.trim()
  return payload
}

async function save() {
  saving.value = true
  try {
    const saved = await props.submit(getPayload())
    if (!saved) return

    toast.success(isEdit.value ? __('Service saved') : __('Service added'))
    emit('saved', isEdit.value ? props.option.name : title.value.trim())
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <SettingsConfigHeader
    :title="isEdit ? option.title : __('Add a service')"
    :description="
      isLive
        ? __('A way you ship. Checkout shows its live price unless a rule row prices it.')
        : __('A way you ship. Checkout shows it only where a rule row prices it.')
    "
    @back="emit('back')"
  >
    <template #actions>
      <Button
        type="submit"
        :form="formId"
        variant="solid"
        theme="gray"
        :loading="saving"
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

        <div v-if="!isEdit" class="py-3.5">
          <FormControl
            v-model="values.provider"
            type="select"
            :label="__('Provider')"
            :options="providerChoices"
            :description="__('Offline is you or a local courier. A carrier quotes a live price.')"
          />
        </div>

        <div class="flex items-center justify-between gap-3 py-3.5">
          <div class="min-w-0">
            <p class="text-base font-medium text-ink-gray-8">{{ __('Enabled') }}</p>
            <p class="mt-1 text-p-sm text-ink-gray-5">{{ __('Shoppers can pick it at checkout.') }}</p>
          </div>
          <Switch v-model="values.enabled" size="sm" :aria-label="__('Enabled')" />
        </div>

        <div class="grid grid-cols-1 gap-x-3 gap-y-4 py-3.5 sm:grid-cols-2">
          <FormControl
            v-model="values.carrier"
            :label="__('Delivered by')"
            :placeholder="__('Your own van, or a local courier')"
            :description="__('Shown on the order, not at checkout.')"
          />
          <FormControl
            v-model="values.delivery_time"
            :label="__('Delivery time')"
            :placeholder="__('1–2 days')"
            :description="__('Shown beside the price at checkout.')"
          />
        </div>

        <div class="py-3.5">
          <FormControl
            v-model="values.description"
            type="textarea"
            :label="__('Description')"
            :rows="2"
            :placeholder="__('Delivered by our own team within the city.')"
          />
        </div>

        <div v-if="isLive" class="grid grid-cols-1 gap-x-3 gap-y-4 py-3.5 sm:grid-cols-2">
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
            :description="__('Charged when the provider has no quote. 0 hides the service then.')"
          >
            <template #prefix><span class="text-sm text-ink-gray-5">{{ moneyUnit }}</span></template>
          </FormControl>
        </div>
      </div>
    </form>
  </SettingsBody>
</template>
