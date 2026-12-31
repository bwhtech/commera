<script setup>
import { computed } from 'vue'
import { Button, SettingsRow, dialog, toast } from 'frappe-ui'
import { cloudActions } from '../../../data/commeraCloud'
import { __ } from '../../../data/translation'

const props = defineProps({
  connection: { type: Object, required: true },
})

const emit = defineEmits(['disconnected'])

// A Frappe Cloud store connects again on its own, so there is nothing to disconnect.
const canDisconnect = computed(() => props.connection.can_manage && !props.connection.on_frappe_cloud)
const description = computed(() =>
  props.connection.on_frappe_cloud
    ? __('{0}, through Frappe Cloud', [props.connection.linked_site])
    : props.connection.linked_site,
)

function disconnect() {
  dialog.danger({
    title: __('Disconnect from Commera Cloud?'),
    message: __('Phones stop getting order notifications. You can connect again with the same email.'),
    confirmLabel: __('Disconnect'),
    onConfirm: async () => {
      const { error } = await cloudActions.attempt('disconnect_store')
      if (error) return
      toast.success(__('Store disconnected'))
      emit('disconnected')
    },
  })
}
</script>

<template>
  <section>
    <h3 class="text-base font-semibold text-ink-gray-9">{{ __('Connection') }}</h3>
    <SettingsRow :title="connection.team" :description="description">
      <Button v-if="canDisconnect" :label="__('Disconnect')" @click="disconnect" />
    </SettingsRow>
  </section>
</template>
