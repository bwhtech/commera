<script setup>
import { computed, nextTick, onMounted, ref } from 'vue'
import { Button, ErrorMessage, Password, SettingsBody, toast } from 'frappe-ui'
import SettingsConfigHeader from '../SettingsConfigHeader.vue'
import { useAdminAction } from '../../../data/api'
import { errorMessage } from '../../../data/errors'
import { __ } from '../../../data/translation'

const props = defineProps({
  email: { type: String, default: '' },
  isFirst: { type: Boolean, default: false },
})

const emit = defineEmits(['back', 'changed'])

const FIELD_CLASS = 'max-sm:[&_input]:h-10'

const currentPassword = ref('')
const newPassword = ref('')
const refusal = ref('')
const form = ref(null)

const changePassword = useAdminAction('settings.change_password', { quiet: true })
const title = computed(() => (props.isFirst ? __('Set password') : __('Change password')))
const canSubmit = computed(() => Boolean(newPassword.value && (props.isFirst || currentPassword.value)))

onMounted(async () => {
  await nextTick()
  form.value?.querySelector('input[type="password"]')?.focus()
})

async function submit() {
  if (!canSubmit.value || changePassword.loading) return
  refusal.value = ''
  try {
    await changePassword.submit({
      new_password: newPassword.value,
      current_password: props.isFirst ? undefined : currentPassword.value,
    })
  } catch (error) {
    refusal.value = errorMessage(error)
    return
  }
  toast.success(props.isFirst ? __('Password set') : __('Password changed'))
  emit('changed')
}
</script>

<template>
  <SettingsConfigHeader
    :title="title"
    :description="__('You stay logged in here. Your other devices are logged out.')"
    @back="emit('back')"
  >
    <template #actions>
      <Button
        variant="solid"
        theme="gray"
        :label="title"
        :loading="changePassword.loading"
        :disabled="!canSubmit"
        @click="submit"
      />
    </template>
  </SettingsConfigHeader>

  <SettingsBody v-scroll-fade>
    <form ref="form" class="max-w-sm space-y-4" @submit.prevent="submit">
      <input type="text" autocomplete="username" class="hidden" readonly :value="email" />
      <Password
        v-if="!isFirst"
        v-model="currentPassword"
        :class="FIELD_CLASS"
        :label="__('Current password')"
        autocomplete="current-password"
      />
      <Password
        v-model="newPassword"
        :class="FIELD_CLASS"
        :label="__('New password')"
        autocomplete="new-password"
      />
      <ErrorMessage :message="refusal" />
      <button type="submit" class="hidden" tabindex="-1" aria-hidden="true" />
    </form>
  </SettingsBody>
</template>
