<script setup>
import { ref, watch } from 'vue'
import { Button, Switch, toast } from 'frappe-ui'
import MenuEntryFields from './MenuEntryFields.vue'
import { emptyEntryForm, linkTarget } from './menuEntryForm'
import { useNavMenu } from '../../data/navMenu'
import { __ } from '../../data/translation'

const { selected, selectedName, mutate } = useNavMenu()

const emit = defineEmits(['remove'])

const form = ref(emptyEntryForm())
const visible = ref(true)
const saving = ref(false)

watch(
  () => selected.value?.name,
  () => {
    if (selected.value) form.value = emptyEntryForm(selected.value)
  },
  { immediate: true },
)

watch(
  () => [selected.value?.name, selected.value?.visible],
  () => {
    if (selected.value) visible.value = Boolean(selected.value.visible)
  },
  { immediate: true },
)

async function save() {
  const node = selected.value
  if (!node) return

  saving.value = true
  try {
    const saved = await mutate('update_node', {
      name: node.name,
      display_name: form.value.label,
      link_type: form.value.link_type,
      link_target: linkTarget(form.value),
      visible: visible.value ? 1 : 0,
    })
    if (saved) toast.success(__('Menu entry saved'))
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <div v-if="selected" class="flex min-h-0 flex-1 flex-col">
    <div class="flex min-h-12 items-center justify-between border-b border-outline-gray-1 px-5">
      <span class="truncate text-base font-medium text-ink-gray-8" dir="auto">{{ form.label.trim() || selected.label }}</span>
      <div class="flex shrink-0 items-center gap-1">
        <Button
          variant="ghost"
          theme="red"
          icon-left="lucide-trash-2"
          :label="__('Delete')"
          @click="emit('remove', selected)"
        />
        <Button variant="ghost" icon="lucide-x" :aria-label="__('Close')" @click="selectedName = null" />
      </div>
    </div>

    <div v-scroll-fade class="min-h-0 flex-1 overflow-y-auto px-5 pb-8 pt-5">
      <MenuEntryFields v-model="form" :entry="selected" />
      <Switch v-model="visible" class="mt-4" :label="__('Show in menu')" />
    </div>

    <div class="flex justify-end border-t border-outline-gray-1 px-5 py-3">
      <Button variant="solid" theme="gray" :label="__('Save')" :loading="saving" @click="save" />
    </div>
  </div>
</template>
