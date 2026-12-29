<script setup>
import { computed, ref, watch } from 'vue'
import FormDialog from '../FormDialog.vue'
import MenuEntryFields from './MenuEntryFields.vue'
import { emptyEntryForm, linkTarget } from './menuEntryForm'
import { __ } from '../../data/translation'

const open = defineModel('open', { type: Boolean, default: false })
const props = defineProps({
  title: { type: String, required: true },
  saving: { type: Boolean, default: false },
})
const emit = defineEmits(['add'])

const form = ref(emptyEntryForm())
const interacted = ref(false)
const touchedTarget = ref(false)

watch(open, (isOpen) => {
  if (isOpen) {
    form.value = emptyEntryForm()
    interacted.value = false
    touchedTarget.value = false
  }
})

function hasValue(val) {
  return Array.isArray(val) ? val.length > 0 : Boolean(String(val ?? '').trim())
}

watch(
  () => [form.value.label, form.value.link_type, linkTarget(form.value)],
  (next, prev) => {
    if (form.value.label || form.value.link_type) interacted.value = true
    if (!prev) return
    if (next[1] !== prev[1]) touchedTarget.value = false
    else if (hasValue(prev[2]) && !hasValue(next[2])) touchedTarget.value = true
  },
)

const dirty = computed(
  () =>
    Boolean(form.value.label.trim()) ||
    Boolean(form.value.link_type) ||
    Boolean(form.value.url.trim()),
)

const missingTarget = computed(() => {
  if (!form.value.link_type) return false
  const target = linkTarget(form.value)
  if (Array.isArray(target)) return target.length === 0
  return !String(target ?? '').trim()
})

const targetError = computed(() => {
  if (!touchedTarget.value || !missingTarget.value) return ''
  return form.value.link_type === 'URL' ? __('Enter a URL for this link.') : __('Pick a destination for this link.')
})

const primaryDisabled = computed(() => !form.value.label.trim() || missingTarget.value)
const reason = computed(() => {
  if (!interacted.value) return ''
  if (!form.value.label.trim()) return __('Enter a label to add this entry.')
  if (missingTarget.value) {
    return form.value.link_type === 'URL'
      ? __('Enter a URL for this link.')
      : __('Pick a destination for this link.')
  }
  return ''
})

// A browser drops Enter while Add is disabled, so ask here and show the reason.
function submitWhileDisabled(event) {
  if (primaryDisabled.value && event.target.matches('input:not([role="combobox"])')) submit()
}

function submit() {
  interacted.value = true
  touchedTarget.value = true
  if (primaryDisabled.value || props.saving) return
  emit('add', {
    display_name: form.value.label.trim(),
    link_type: form.value.link_type,
    link_target: linkTarget(form.value),
  })
}
</script>

<template>
  <FormDialog
    v-model:open="open"
    :title="title"
    size="md"
    as-form
    :dirty="dirty"
    :primary-label="__('Add')"
    :primary-disabled="primaryDisabled"
    :reason="reason"
    :loading="saving"
    @submit="submit"
  >
    <div @keydown.enter="submitWhileDisabled">
      <MenuEntryFields v-model="form" :target-error="targetError" />
    </div>
  </FormDialog>
</template>
