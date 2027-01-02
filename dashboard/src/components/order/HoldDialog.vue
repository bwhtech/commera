<script setup>
import { computed, reactive, watch } from 'vue'
import { Button, Dialog, Select, Textarea } from 'frappe-ui'
import { __ } from '../../data/translation'
import { holdReasonsFor } from './fulfilmentView'

/** Put a Processing or Fulfilled package on hold with a team-visible reason. */
const open = defineModel('open', { type: Boolean, default: false })
const props = defineProps({
  order: { type: Object, default: null },
  pkg: { type: Object, default: null },
  loading: { type: Boolean, default: false },
})
const emit = defineEmits(['save'])

const reasonValues = computed(() => holdReasonsFor(props.order))
const form = reactive({ reason: reasonValues.value[0], note: '' })
const reasons = computed(() => reasonValues.value.map((reason) => ({ label: __(reason), value: reason })))

watch(open, (isOpen) => {
  if (isOpen) Object.assign(form, { reason: reasonValues.value[0], note: '' })
})

function submit() {
  if (!props.pkg || props.loading) return
  emit('save', { deliveryNote: props.pkg.id, reason: form.reason, note: form.note.trim() })
}
</script>

<template>
  <Dialog v-model:open="open" :title="__('Put on hold')" size="md">
    <div class="space-y-4">
      <p class="-mt-3 text-p-sm text-ink-gray-6">
        {{ __('The package keeps its place. Release it to carry on where you left off.') }}
      </p>
      <Select v-model="form.reason" :label="__('Reason')" :options="reasons" />
      <Textarea
        v-model="form.note"
        :label="__('Note')"
        :placeholder="__('Optional. Only your team sees this.')"
        :rows="3"
      />
    </div>
    <template #actions>
      <div class="flex justify-end gap-2">
        <Button variant="ghost" :label="__('Cancel')" @click="open = false" />
        <Button
          variant="solid"
          theme="red"
          icon-left="lucide-circle-pause"
          :label="__('Put on hold')"
          :loading="loading"
          @click="submit"
        />
      </div>
    </template>
  </Dialog>
</template>
