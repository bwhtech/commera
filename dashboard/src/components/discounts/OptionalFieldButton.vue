<script setup>
import { Button } from 'frappe-ui'

// A section header's button for an optional field: one button that adds it, then takes it away again.
defineProps({
  addLabel: { type: String, required: true },
  removeLabel: { type: String, required: true },
})
const emit = defineEmits(['add', 'remove'])
const open = defineModel('open', { type: Boolean, required: true })

function toggle() {
  // Read once: the model still holds its old value until the parent renders again.
  const opens = !open.value
  open.value = opens
  emit(opens ? 'add' : 'remove')
}
</script>

<template>
  <Button
    class="touch-target -me-2"
    variant="ghost"
    size="sm"
    :icon-left="open ? 'lucide-x' : 'lucide-plus'"
    :label="open ? removeLabel : addLabel"
    @click="toggle"
  />
</template>
