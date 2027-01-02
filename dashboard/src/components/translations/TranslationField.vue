<script setup>
import { computed, ref } from 'vue'
import { Button, FormControl, Progress, toast, useFileUpload } from 'frappe-ui'
import { Editor, EditorContent, RichTextKit } from 'frappe-ui/editor'
import RichTextField from '../RichTextField.vue'
import StatusBadge from '../StatusBadge.vue'
import Thumb from '../Thumb.vue'
import { uploadTranslationImage } from '../../data/translationImage.js'
import { uploadErrorMessage } from '../../data/errors'
import { __ } from '../../data/translation'

// One field of one record: its source and its translation, side by side. The editor holds
// unsaved values until Save, so this only reports changes.
const props = defineProps({
  identity: { type: String, required: true },
  disabled: { type: Boolean, default: false },
  // { field, label, kind, source, value, status, source_empty, previous_source }
  field: { type: Object, required: true },
  // { code, name, direction }
  language: { type: Object, required: true },
  sourceLanguage: { type: Object, required: true },
  recordTitle: { type: String, required: true },
  // The unsaved value, or undefined when there is none.
  pending: { type: String, default: undefined },
})
const emit = defineEmits(['change', 'uploading'])

const isUnsaved = computed(() => props.pending !== undefined)
const status = computed(() => (isUnsaved.value ? 'unsaved' : props.field.status))
const value = computed({
  get: () => props.pending ?? props.field.value,
  set: (newValue) => change(newValue),
})
const inputLabel = computed(() => __('{0} of {1} in {2}', [props.field.label, props.recordTitle, props.language.name]))

const { upload, progress } = useFileUpload()
const imageInput = ref(null)
const isUploading = ref(false)

function change(newValue, identity = props.identity, field = props.field) {
  if (!props.disabled) emit('change', newValue, identity, field)
}

async function swapImage(event) {
  const file = event.target.files?.[0]
  event.target.value = ''
  if (!file || props.disabled || isUploading.value) return
  isUploading.value = true
  emit('uploading', true)
  try {
    // Public: the storefront shows it to shoppers.
    await uploadTranslationImage(upload, file, props.identity, props.field, (key, field, result) => {
      // The editor disables controls during upload; its completion must still reach the captured field.
      emit('change', result, key, field)
    })
  } catch (error) {
    const description = uploadErrorMessage(error)
    if (description) toast.error(__('Could not upload {0}', [file.name]), { description })
  } finally {
    isUploading.value = false
    emit('uploading', false)
  }
}
</script>

<template>
  <div class="grid grid-cols-1 sm:grid-cols-[11rem_minmax(0,1fr)_minmax(0,1fr)]">
    <div class="px-4 pt-3 sm:py-3">
      <p class="text-base text-ink-gray-8">{{ field.label }}</p>
      <StatusBadge v-if="status !== 'current'" class="mt-1.5" :status="status" />
    </div>

    <div class="min-w-0 bg-surface-gray-1 px-4 py-3" :dir="sourceLanguage.direction">
      <p v-if="field.source_empty" class="text-p-sm text-ink-gray-5">{{ __('Source is empty') }}</p>
      <div v-else-if="field.kind === 'image'" class="flex items-center gap-2 text-sm text-ink-gray-7">
        <Thumb :image="field.source" />
        <span class="truncate">{{ field.source }}</span>
      </div>
      <!-- Read-only rich text, so the source's markup renders instead of showing as tags. -->
      <Editor v-else-if="field.kind === 'html'" :model-value="field.source" :extensions="[RichTextKit]" :editable="false">
        <EditorContent class="text-p-base text-ink-gray-7" />
      </Editor>
      <p v-else class="whitespace-pre-wrap break-words text-p-base text-ink-gray-7">{{ field.source }}</p>
      <!-- A translation saved before the store kept source text has no "Was:" to show. -->
      <p v-if="field.status === 'outdated' && !isUnsaved" class="mt-1.5 break-words text-p-sm text-ink-gray-5">
        <template v-if="field.previous_source">
          <span class="text-ink-amber-7">{{ __('Source changed.') }}</span>
          {{ __('Was: “{0}”', [field.previous_source]) }}
        </template>
        <span v-else class="text-ink-amber-7">{{ __('Source changed') }}</span>
      </p>
    </div>

    <div class="min-w-0 px-4 py-3">
      <div v-if="field.kind === 'image'" class="flex items-center gap-2">
        <Thumb v-if="value" :image="value" />
        <span v-if="value" class="min-w-0 flex-1 truncate text-sm text-ink-gray-8">{{ value }}</span>
        <span v-else class="min-w-0 flex-1 text-sm text-ink-gray-5">
          {{ __('Uses the {0} image', [sourceLanguage.name]) }}
        </span>
        <input ref="imageInput" :disabled="disabled" type="file" accept="image/*" class="hidden" @change="swapImage" />
        <Button :disabled="disabled" size="sm" :label="__('Change')" :loading="isUploading" @click="imageInput.click()" />
        <Button :disabled="disabled" v-if="value" size="sm" variant="ghost" :label="__('Reset')" @click="change('')" />
      </div>
      <div v-if="isUploading" class="mt-2" role="status">
        <p class="text-p-sm text-ink-gray-5">{{ __('Uploading image · {0}%', [progress]) }}</p>
        <Progress :value="progress" size="sm" />
      </div>
      <div v-if="field.kind !== 'image'" :dir="language.direction">
        <RichTextField v-if="field.kind === 'html'" v-model="value" :disabled="disabled" min-height="min-h-32" />
        <FormControl
          v-else
          v-model="value"
          :disabled="disabled"
          :type="field.kind === 'long' ? 'textarea' : 'text'"
          :rows="field.kind === 'long' ? 3 : undefined"
          :aria-label="inputLabel"
        />
      </div>
      <!-- Saving the same text stamps it with the source as it is now, which clears outdated. -->
      <Button
        v-if="field.status === 'outdated' && !isUnsaved"
        :disabled="disabled"
        class="mt-1.5"
        size="sm"
        variant="ghost"
        icon-left="lucide-check"
        :label="__('Still correct')"
        @click="change(field.value)"
      />
    </div>
  </div>
</template>
