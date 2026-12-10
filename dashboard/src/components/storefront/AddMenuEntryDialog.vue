<script setup>
import { ref, watch } from 'vue'
import { Button, Dialog } from 'frappe-ui'
import MenuEntryFields from './MenuEntryFields.vue'
import { emptyEntryForm, linkTarget } from './menuEntryForm'

const open = defineModel('open', { type: Boolean, default: false })
defineProps({
  title: { type: String, required: true },
  saving: { type: Boolean, default: false },
})
const emit = defineEmits(['add'])

const form = ref(emptyEntryForm())

watch(open, (isOpen) => {
  if (isOpen) form.value = emptyEntryForm()
})

function submit() {
  emit('add', {
    display_name: form.value.label.trim(),
    link_type: form.value.link_type,
    link_target: linkTarget(form.value),
  })
}
</script>

<template>
  <Dialog v-model:open="open" :title="title">
    <template #default>
      <MenuEntryFields v-model="form" />
    </template>
    <template #actions>
      <div class="flex justify-end gap-2">
        <Button :label="__('Cancel')" @click="open = false" />
        <Button
          variant="solid"
          theme="gray"
          :label="__('Add')"
          :disabled="!form.label.trim()"
          :loading="saving"
          @click="submit"
        />
      </div>
    </template>
  </Dialog>
</template>
