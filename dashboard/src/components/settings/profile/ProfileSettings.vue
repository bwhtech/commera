<script setup>
import { ref } from 'vue'
import ChangePassword from './ChangePassword.vue'
import ProfileOverview from './ProfileOverview.vue'
import { onSettingsClose } from '../../../ia/settings'

const props = defineProps({
  request: { type: Object, required: true },
})

const isChangingPassword = ref(false)
onSettingsClose(() => (isChangingPassword.value = false))

function onChanged() {
  isChangingPassword.value = false
  props.request.reload()
}
</script>

<template>
  <ChangePassword
    v-if="isChangingPassword"
    :email="request.data.email"
    :is-first="request.data.password_action === 'set'"
    @back="isChangingPassword = false"
    @changed="onChanged"
  />
  <ProfileOverview v-else :request="request" @change-password="isChangingPassword = true" />
</template>
