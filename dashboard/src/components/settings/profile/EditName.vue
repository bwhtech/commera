<script setup>
import { computed, nextTick, onMounted, ref } from 'vue'
import { Button, TextInput, toast } from 'frappe-ui'
import { useAdminAction } from '../../../data/api'
import { __ } from '../../../data/translation'

const props = defineProps({
  profile: { type: Object, required: true },
})

const emit = defineEmits(['cancel', 'saved'])

const FIELD_CLASS = 'min-w-0 flex-1 max-sm:flex-none max-sm:w-full max-sm:[&_input]:h-10'

const firstName = ref(props.profile.first_name ?? '')
const lastName = ref(props.profile.last_name ?? '')
const form = ref(null)

const save = useAdminAction('settings.save_profile')
const canSave = computed(
  () =>
    Boolean(firstName.value.trim()) &&
    (firstName.value !== (props.profile.first_name ?? '') || lastName.value !== (props.profile.last_name ?? '')),
)

onMounted(async () => {
  await nextTick()
  form.value?.querySelector('input')?.focus()
})

async function submit() {
  if (!canSave.value || save.loading) return
  try {
    await save.submit({ first_name: firstName.value, last_name: lastName.value })
  } catch {
    return
  }
  toast.success(__('Name saved'))
  emit('saved')
}
</script>

<template>
  <form
    ref="form"
    class="flex min-w-0 flex-1 flex-wrap items-center gap-2"
    @submit.prevent="submit"
    @keydown.esc.stop.prevent="emit('cancel')"
  >
    <TextInput
      v-model="firstName"
      :class="FIELD_CLASS"
      :placeholder="__('First name')"
      :aria-label="__('First name')"
      autocomplete="given-name"
    />
    <TextInput
      v-model="lastName"
      :class="FIELD_CLASS"
      :placeholder="__('Last name')"
      :aria-label="__('Last name')"
      autocomplete="family-name"
    />
    <Button type="submit" variant="solid" theme="gray" :label="__('Save')" :loading="save.loading" :disabled="!canSave" />
    <Button variant="ghost" :label="__('Cancel')" @click="emit('cancel')" />
  </form>
</template>
