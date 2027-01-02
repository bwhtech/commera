<script setup>
import { nextTick, ref } from 'vue'
import { Button, Popover, TabButtons, toast, useFileUpload } from 'frappe-ui'
import ColorPicker from './ColorPicker.vue'
import SwatchDot from './SwatchDot.vue'
import Thumb from './Thumb.vue'
import { uploadErrorMessage } from '../data/errors'
import { __ } from '../data/translation'

const props = defineProps({
  color: { type: String, default: '' },
  image: { type: String, default: '' },
  label: { type: String, required: true },
  saving: { type: Boolean, default: false },
})

const emit = defineEmits(['save', 'clear'])

const TABS = [
  { label: __('Solid'), value: 'solid' },
  { label: __('Pattern'), value: 'pattern' },
]

const { upload, isUploading } = useFileUpload()
const tab = ref('solid')
const draftColor = ref('')
const fileInput = ref(null)
const colorPicker = ref(null)

async function adoptSwatch() {
  tab.value = props.image ? 'pattern' : 'solid'
  draftColor.value = props.color ?? ''
  await nextTick()
  colorPicker.value?.focus()
}

function saveDraftColor() {
  const color = draftColor.value
  if (!color || color === (props.color ?? '')) return
  emit('save', tab.value === 'solid' ? { color, image: '' } : { color })
}

function clearSwatch() {
  draftColor.value = ''
  emit('clear')
}

async function uploadPattern(event) {
  const file = event.target.files?.[0]
  event.target.value = ''
  if (!file) return
  try {
    const uploaded = await upload(file, { private: false })
    emit('save', { image: uploaded.file_url })
  } catch (error) {
    const description = uploadErrorMessage(error)
    if (description) toast.error(__('Could not upload {0}', [file.name]), { description })
  }
}
</script>

<template>
  <Popover align="end" :offset="4" :auto-focus="false" @open="adoptSwatch" @close="saveDraftColor">
    <template #trigger="{ open }">
      <button
        type="button"
        class="inline-flex shrink-0 items-center gap-1 rounded-full p-0.5 hover:bg-surface-gray-3 focus-visible:focus-ring"
        :class="{ 'bg-surface-gray-3': open }"
        :aria-label="__('{0} color', [props.label])"
        :aria-expanded="open"
        :disabled="props.saving || isUploading"
      >
        <SwatchDot :color="props.color" :image="props.image" :label="props.label" size="md" />
        <span class="lucide-chevron-down size-3.5 text-ink-gray-6" aria-hidden="true" />
      </button>
    </template>

    <template #default>
      <div class="w-56 space-y-3 p-3">
        <TabButtons v-model="tab" :options="TABS" fluid :aria-label="__('{0} swatch', [props.label])" />

        <ColorPicker v-if="tab === 'solid'" ref="colorPicker" v-model="draftColor" />

        <div v-else class="space-y-3">
          <Thumb :image="props.image" size="aspect-video w-full" />
          <input ref="fileInput" type="file" accept="image/*" class="hidden" @change="uploadPattern" />
          <div class="flex flex-wrap gap-2">
            <Button
              class="flex-1"
              icon-left="lucide-upload"
              :label="props.image ? __('Replace image') : __('Upload image')"
              :loading="isUploading"
              @click="fileInput?.click()"
            />
            <Button
              v-if="props.image && props.color"
              class="flex-1"
              icon-left="lucide-trash-2"
              :label="__('Remove image')"
              :loading="props.saving && !isUploading"
              @click="emit('save', { image: '' })"
            />
          </div>
        </div>

        <Button
          v-if="props.color || props.image"
          class="w-full"
          variant="outline"
          icon-left="lucide-x"
          :label="__('Clear {0} swatch', [props.label])"
          @click="clearSwatch"
        />
      </div>
    </template>
  </Popover>
</template>
