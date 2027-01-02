<script setup>
import { computed, ref, useId, watch } from 'vue'
import { useFileUpload } from 'frappe-ui'
import { Editor, EditorContent, EditorFixedMenu, RichTextKit, articleToolbar, commentToolbar } from 'frappe-ui/editor'
import { PUBLIC_MEDIA } from '../data/publicUploads'
import { __ } from '../data/translation'

const TOOLBARS = {
  comment: commentToolbar,
  article: articleToolbar,
}

const props = defineProps({
  disabled: { type: Boolean, default: false },
  label: { type: String, default: '' },
  description: { type: String, default: '' },
  error: { type: String, default: '' },
  required: { type: Boolean, default: false },
  placeholder: { type: String, default: '' },
  minHeight: { type: String, default: 'min-h-24' },
  toolbar: {
    type: String,
    default: 'comment',
    validator: (value) => ['comment', 'article'].includes(value),
  },
})

const emit = defineEmits(['uploading'])
const model = defineModel({ type: String, default: '' })

const labelId = useId()
const errorId = useId()
const descriptionId = useId()
const editorRef = ref(null)
const { upload } = useFileUpload()

const toolbarItems = computed(() => {
  const preset = TOOLBARS[props.toolbar] ?? commentToolbar
  return preset.map((item) =>
    item && typeof item === 'object' && item.type === 'group' && item.label === 'Heading'
      ? { ...item, label: __('Heading') }
      : item,
  )
})

function syncEditableAttributes() {
  const dom = editorRef.value?.editor?.view?.dom
  if (!dom) return
  dom.setAttribute('role', 'textbox')
  dom.setAttribute('aria-multiline', 'true')
  dom.setAttribute('dir', 'auto')
  if (props.label) dom.setAttribute('aria-labelledby', labelId)
  else dom.removeAttribute('aria-labelledby')

  const describedBy = props.error ? errorId : props.description ? descriptionId : ''
  if (describedBy) dom.setAttribute('aria-describedby', describedBy)
  else dom.removeAttribute('aria-describedby')

  if (props.error) dom.setAttribute('aria-invalid', 'true')
  else dom.removeAttribute('aria-invalid')

  if (props.required) dom.setAttribute('aria-required', 'true')
  else dom.removeAttribute('aria-required')
}

watch(
  [() => editorRef.value?.editor, () => props.label, () => props.error, () => props.description, () => props.required],
  syncEditableAttributes,
  { immediate: true, flush: 'post' },
)

async function uploadMedia(file) {
  emit('uploading', true)
  try {
    // Public: embedded page images render on the storefront without a login.
    const result = await upload(file, PUBLIC_MEDIA)
    return { file_url: result.file_url }
  } finally {
    emit('uploading', false)
  }
}

function focus() {
  editorRef.value?.editor?.commands?.focus()
}

defineExpose({ focus })
</script>

<template>
  <!-- Label, gap, error and description mirror FormControl's own (frappe-ui's InputLabel and
       InputDescription, which it does not export), so this field reads as one of the form's fields. -->
  <div class="space-y-1.5">
    <label
      v-if="label"
      :id="labelId"
      data-slot="label"
      class="inline-block cursor-pointer text-sm leading-tighter text-ink-gray-6"
      @click="focus"
    >
      {{ label }}
      <span v-if="required" class="text-ink-red-7" aria-hidden="true">*</span>
    </label>
    <div
      class="overflow-hidden rounded-4 border transition-colors duration-150 focus-within:ring-2"
      :class="
        error
          ? 'border-outline-red-4 focus-within:border-outline-red-5 focus-within:ring-outline-red-2'
          : 'border-outline-gray-2 focus-within:border-outline-gray-4 focus-within:ring-outline-gray-2'
      "
    >
      <Editor
        ref="editorRef"
        v-model="model"
        :extensions="[RichTextKit]"
        :placeholder="placeholder"
        :editable="!disabled"
        :upload-function="toolbar === 'article' ? uploadMedia : undefined"
      >
        <!-- Keep the toolbar mounted during saves so the writing canvas never shifts up by a row. -->
        <EditorFixedMenu
          v-scroll-fade
          :items="toolbarItems"
          :inert="disabled || undefined"
          class="border-b border-outline-gray-1 bg-surface-gray-1 max-sm:flex-nowrap max-sm:overflow-x-auto max-sm:[&_button]:min-h-10 max-sm:[&_button]:min-w-10"
          :class="{ 'pointer-events-none opacity-60': disabled }"
        />
        <!-- EditorContent itself carries .ProseMirror, so paragraph/heading spacing targets direct tags. -->
        <EditorContent
          :class="[
            'px-3 py-2.5 [&_blockquote]:mt-3 [&_h2:first-child]:mt-0 [&_h2]:mt-4 [&_h3:first-child]:mt-0 [&_h3]:mt-3.5 [&_ol]:mt-2 [&_p+p]:mt-2.5 [&_ul]:mt-2',
            minHeight,
          ]"
        />
      </Editor>
    </div>
    <p v-if="error" :id="errorId" data-slot="error" role="alert" class="text-p-sm text-ink-red-7">
      {{ error }}
    </p>
    <p v-else-if="description" :id="descriptionId" class="text-p-sm text-ink-gray-6">{{ description }}</p>
  </div>
</template>
