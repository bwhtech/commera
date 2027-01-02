<script setup>
import { computed, reactive, ref, useId } from 'vue'
import { Button, Combobox, FormControl, SettingsBody, dialog, toast } from 'frappe-ui'
import { symbolFor } from '../../data/format'
import { __ } from '../../data/translation'
import SettingsConfigHeader from './SettingsConfigHeader.vue'

const props = defineProps({
  row: { type: Object, default: null },
  draft: { type: Object, default: null },
  options: { type: Array, default: () => [] },
  offlineProvider: { type: String, default: '' },
  currency: { type: String, default: '' },
  submit: { type: Function, required: true },
  remove: { type: Function, required: true },
})

const emit = defineEmits(['back', 'new-service'])

const formId = useId()
const isEdit = computed(() => Boolean(props.row))
const moneyUnit = symbolFor(props.currency || undefined)
const saving = ref(false)

const source = props.draft ?? props.row ?? {}
const values = reactive({
  shipping_service: source.shipping_service ?? null,
  from_value: String(Number(source.from_value) || 0),
  shipping_amount: source.free_shipping ? '0' : String(Number(source.shipping_amount) || 0),
})
const errors = reactive({
  shipping_service: '',
  from_value: '',
  shipping_amount: '',
})

function parseNonNegativeAmount(raw) {
  const cleaned = String(raw ?? '').trim().replaceAll(',', '')
  if (!cleaned) return null
  const amount = Number(cleaned)
  if (!Number.isFinite(amount) || amount < 0) return null
  return amount
}

function validate() {
  errors.shipping_service = values.shipping_service ? '' : __('Pick the service this row prices.')
  const fromValue = parseNonNegativeAmount(values.from_value)
  errors.from_value = fromValue === null ? __('Enter a valid amount of 0 or more.') : ''
  const shippingAmount = parseNonNegativeAmount(values.shipping_amount)
  errors.shipping_amount = shippingAmount === null ? __('Enter a valid charge of 0 or more.') : ''
  if (errors.shipping_service || errors.from_value || errors.shipping_amount) return null
  return { fromValue, shippingAmount }
}

const serviceOptions = computed(() => {
  const groups = new Map()
  for (const option of props.options) {
    const group = option.provider || props.offlineProvider
    if (!groups.has(group)) groups.set(group, [])
    groups.get(group).push({ label: option.title, value: option.name })
  }
  const ordered = [...groups.entries()].sort(([first], [second]) =>
    first === props.offlineProvider ? -1 : second === props.offlineProvider ? 1 : first.localeCompare(second),
  )
  return [
    ...ordered.map(([group, options]) => ({ group, options })),
    {
      group: __('More'),
      hideLabel: true,
      options: [
        {
          label: __('New service…'),
          icon: 'lucide-plus',
          onClick: () => emit('new-service', { ...values }),
        },
      ],
    },
  ]
})

async function save() {
  const parsed = validate()
  if (!parsed) return
  saving.value = true
  try {
    const saved = await props.submit({
      shipping_service: values.shipping_service,
      from_value: parsed.fromValue,
      shipping_amount: parsed.shippingAmount,
    })
    if (!saved) return

    toast.success(isEdit.value ? __('Rule row saved') : __('Rule row added'))
    emit('back')
  } finally {
    saving.value = false
  }
}

function confirmDelete() {
  dialog.confirm({
    title: __('Delete this rule row?'),
    message: __(
      'If a lower price step exists for this service, it will cover these orders instead. Otherwise, shoppers will no longer see this service for these order totals.',
    ),
    theme: 'red',
    confirmLabel: __('Delete row'),
    onConfirm: async () => {
      const saved = await props.remove()
      if (!saved) return
      toast.success(__('Rule row deleted'))
      emit('back')
    },
  })
}
</script>

<template>
  <SettingsConfigHeader
    :title="isEdit ? __('Edit rule row') : __('Add a rule row')"
    :description="__('From this order total up to the next row of the same service, checkout charges this.')"
    @back="emit('back')"
  >
    <template #actions>
      <Button
        type="submit"
        :form="formId"
        variant="solid"
        theme="gray"
        :loading="saving"
        :label="isEdit ? __('Save row') : __('Add row')"
      />
    </template>
  </SettingsConfigHeader>

  <SettingsBody v-scroll-fade>
    <form :id="formId" class="divide-y divide-outline-gray-1" @submit.prevent="save">
      <div class="py-3.5">
        <Combobox
          v-model="values.shipping_service"
          class="w-full"
          trigger="button"
          :label="__('Service')"
          required
          :options="serviceOptions"
          :placeholder="__('Pick a service')"
          @update:model-value="errors.shipping_service = ''"
        />
        <p v-if="errors.shipping_service" class="mt-1 text-xs text-ink-red-7">{{ errors.shipping_service }}</p>
      </div>

      <div class="grid grid-cols-1 gap-x-3 gap-y-4 py-3.5 sm:grid-cols-2">
        <FormControl
          v-model="values.from_value"
          type="text"
          inputmode="decimal"
          :label="__('Order total from')"
          :description="__('Includes this amount.')"
          :error="errors.from_value"
          @update:model-value="errors.from_value = ''"
        >
          <template #prefix><span class="text-sm text-ink-gray-5">{{ moneyUnit }}</span></template>
        </FormControl>
        <FormControl
          v-model="values.shipping_amount"
          type="text"
          inputmode="decimal"
          :label="__('Charge')"
          :description="__('0 makes it free.')"
          :error="errors.shipping_amount"
          @update:model-value="errors.shipping_amount = ''"
        >
          <template #prefix><span class="text-sm text-ink-gray-5">{{ moneyUnit }}</span></template>
        </FormControl>
      </div>

      <div v-if="isEdit" class="py-3.5">
        <Button
          :label="__('Delete row')"
          icon-left="lucide-trash-2"
          variant="subtle"
          theme="red"
          @click="confirmDelete"
        />
      </div>
    </form>
  </SettingsBody>
</template>
