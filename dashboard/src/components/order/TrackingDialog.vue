<script setup>
import { computed, reactive, watch } from 'vue'
import { Button, Checkbox, Dialog, Select, TextInput } from 'frappe-ui'
import { __ } from '../../data/translation'
import { firstNameOf } from '../customer/customerView'
import { COURIERS } from './fulfilmentView'

/** Add or edit the tracking ID of a fulfilled package; builds tracking URL from the courier. */
const open = defineModel('open', { type: Boolean, default: false })
const props = defineProps({
  order: { type: Object, required: true },
  pkg: { type: Object, default: null },
  loading: { type: Boolean, default: false },
})
const emit = defineEmits(['save'])

const first = computed(() => firstNameOf(props.order.customer) || __('the customer'))
const form = reactive({ courier: 'Delhivery', number: '', url: '', notify: true })

watch(open, (isOpen) => {
  if (!isOpen || !props.pkg) return
  const current = props.pkg.tracking
  if (current) {
    const known = COURIERS.some((option) => option.value === current.courier)
    Object.assign(form, {
      courier: known ? current.courier : 'Other',
      number: current.number || '',
      url: current.url || '',
      notify: false,
    })
  } else {
    Object.assign(form, { courier: 'Delhivery', number: '', url: '', notify: Boolean(props.order.email) })
  }
})

const courier = computed(() => COURIERS.find((option) => option.value === form.courier))
const isOther = computed(() => form.courier === 'Other')
const builtUrl = computed(() =>
  courier.value?.link && form.number.trim()
    ? courier.value.link + encodeURIComponent(form.number.trim().replace(/\s+/g, ''))
    : '',
)
const isEdit = computed(() => Boolean(props.pkg?.tracking))

function submit() {
  if (!form.number.trim() || props.loading) return
  emit('save', {
    deliveryNote: props.pkg.id,
    courier: isOther.value ? __('Courier') : form.courier,
    number: form.number.trim(),
    url: isOther.value ? form.url.trim() : builtUrl.value,
    notify: Boolean(props.order.email && form.notify),
  })
}
</script>

<template>
  <Dialog v-model:open="open" :title="isEdit ? __('Edit tracking') : __('Add tracking')" size="md">
    <form class="space-y-4" @submit.prevent="submit">
      <div class="grid gap-3 sm:grid-cols-[10rem_minmax(0,1fr)]">
        <Select v-model="form.courier" :label="__('Courier')" :options="COURIERS" />
        <TextInput
          v-model="form.number"
          :label="__('Tracking ID')"
          placeholder="e.g. 1490 2210 8834"
          autofocus
        />
      </div>
      <TextInput
        v-if="isOther"
        v-model="form.url"
        :label="__('Tracking link')"
        :description="__('Optional. Paste the courier\'s tracking page.')"
        placeholder="https://"
      />
      <p v-else class="flex min-w-0 items-center gap-1.5 text-p-sm text-ink-gray-5">
        <span class="lucide-link size-3.5 shrink-0" aria-hidden="true" />
        <span class="truncate">{{ builtUrl || __('The tracking link is built from the courier and ID.') }}</span>
      </p>
      <Checkbox
        v-if="order.email"
        v-model="form.notify"
        :label="__('Email {0} the tracking link', [first])"
      />
    </form>
    <template #actions>
      <div class="flex justify-end gap-2">
        <Button variant="ghost" :label="__('Cancel')" @click="open = false" />
        <Button
          variant="solid"
          theme="gray"
          :label="isEdit ? __('Save tracking') : __('Add tracking')"
          :loading="loading"
          :disabled="!form.number.trim()"
          @click="submit"
        />
      </div>
    </template>
  </Dialog>
</template>
