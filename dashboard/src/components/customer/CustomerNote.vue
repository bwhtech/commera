<script setup>
/**
 * The team's pinned note on a customer. It saves itself a second after typing stops, on blur, and
 * before the page is left, so a draft is never lost to a click elsewhere.
 */
import { computed, ref, watch } from 'vue'
import { onBeforeRouteLeave, onBeforeRouteUpdate } from 'vue-router'
import { useEventListener, watchDebounced } from '@vueuse/core'
import { Textarea } from 'frappe-ui'
import { useAdminAction, trySubmit } from '../../data/api'
import { __ } from '../../data/translation'
import { confirmLeave } from '../../utils/confirmLeave'

const props = defineProps({
  customer: { type: String, required: true },
  note: { type: String, default: '' },
})
const emit = defineEmits(['saved'])

const draft = ref(props.note)
const saved = ref(props.note)
const status = ref('idle')
watch(
  () => props.note,
  (note) => {
    if (draft.value === saved.value) draft.value = note
    saved.value = note
  },
)

const noteAction = useAdminAction('customers.save_customer_note', { quiet: true })
const isDirty = computed(() => draft.value !== saved.value)

// One save at a time: a blur, the debounce and a route leave can all ask at once, and each waits
// for the same run, which keeps going until what is saved matches what is typed.
let running = null
function save() {
  running ??= persist().finally(() => (running = null))
  return running
}

async function persist() {
  while (isDirty.value) {
    const text = draft.value
    status.value = 'saving'
    if (!(await trySubmit(noteAction, { customer: props.customer, note: text }))) {
      status.value = 'failed'
      return
    }
    saved.value = text
    status.value = 'saved'
    emit('saved', text)
  }
}

watchDebounced(draft, save, { debounce: 1000 })

async function saveBeforeLeaving() {
  await save()
  if (!isDirty.value) return true
  return confirmLeave(__('Discard unsaved note?'), __('The note could not be saved.'), __('Discard'))
}

onBeforeRouteLeave(saveBeforeLeaving)
onBeforeRouteUpdate(saveBeforeLeaving)
useEventListener(window, 'beforeunload', (event) => {
  if (isDirty.value) event.preventDefault()
})

const STATUS_TEXT = {
  saving: () => __('Saving…'),
  saved: () => __('Saved'),
  failed: () => __('Could not save'),
}
</script>

<template>
  <section>
    <div class="flex items-baseline justify-between gap-2">
      <label class="text-sm text-ink-gray-6" for="customer-note">{{ __('Note') }}</label>
      <span
        v-if="STATUS_TEXT[status]"
        class="text-sm"
        :class="status === 'failed' ? 'text-ink-red-7' : 'text-ink-gray-6'"
        role="status"
      >
        {{ STATUS_TEXT[status]() }}
      </span>
    </div>
    <!-- Sized to its text (or its placeholder), two lines at least; rows is the fallback where
         field-sizing is not supported. -->
    <Textarea
      id="customer-note"
      v-model="draft"
      class="mt-1.5 max-h-72 min-h-[calc(2lh+0.75rem)] w-full resize-none [field-sizing:content]"
      :rows="2"
      :placeholder="__('Only your team sees this. Sizes, delivery wishes, anything worth remembering.')"
      @blur="save"
    />
    <button
      v-if="status === 'failed'"
      type="button"
      class="mt-1.5 rounded text-sm text-ink-gray-7 underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-outline-gray-3"
      @click="save"
    >
      {{ __('Try again') }}
    </button>
  </section>
</template>
