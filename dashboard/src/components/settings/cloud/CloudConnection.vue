<script setup>
import { Button } from 'frappe-ui'
import CloudRow from './CloudRow.vue'
import { canDisconnect, confirmDisconnect } from '../../../data/commeraCloud'
import { __ } from '../../../data/translation'

defineProps({
  connection: { type: Object, required: true },
})

const emit = defineEmits(['disconnected'])
</script>

<template>
  <CloudRow
    icon="lucide-store"
    :title="connection.team"
    :description="connection.on_frappe_cloud ? __('Connected through Frappe Cloud') : connection.linked_site"
  >
    <template v-if="canDisconnect(connection)" #end>
      <Button class="touch-target" data-cloud-disconnect :label="__('Disconnect')" @click="confirmDisconnect(() => emit('disconnected'))" />
    </template>
  </CloudRow>
</template>
