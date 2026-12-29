<script setup>
import { ref, watch } from 'vue'
import AddUsers from './AddUsers.vue'
import UserList from './UserList.vue'
import { useInlineRead } from '../../../data/api'
import { onSettingsClose } from '../../../ia/settings'

const props = defineProps({
  active: { type: Boolean, default: false },
})

const request = useInlineRead('users.get_users')

const isAdding = ref(false)
onSettingsClose(() => (isAdding.value = false))

watch(
  () => props.active,
  (isActive) => isActive && request.reload(),
  { immediate: true },
)

function onAdded() {
  isAdding.value = false
  request.reload()
}
</script>

<template>
  <AddUsers
    v-if="isAdding"
    :can-send-email="Boolean(request.data?.can_send_email)"
    @back="isAdding = false"
    @added="onAdded"
  />
  <UserList v-else :request="request" @add="isAdding = true" />
</template>
