<script setup>
/**
 * One docfield, as the control its fieldtype asks for. Settings screens that render fields they
 * did not hardcode reach this through SettingsFieldRows.
 */
import { computed, ref } from 'vue'
import { Button, Select, Switch, Textarea, TextInput, toast, useFileUpload } from 'frappe-ui'
import Thumb from '../Thumb.vue'
import SettingsCollectionControl from './SettingsCollectionControl.vue'
import SettingsLinkControl from './SettingsLinkControl.vue'
import SettingsProductsControl from './SettingsProductsControl.vue'
import { errorMessage } from '../../data/errors'
import { PUBLIC_FILE, PUBLIC_IMAGE } from '../../data/publicUploads'
import { __ } from '../../data/translation'

const NUMERIC_FIELDTYPES = ['Int', 'Float', 'Currency', 'Percent']
const MULTILINE_FIELDTYPES = ['Small Text', 'Text', 'Long Text', 'Text Editor', 'Code']
const ATTACH_FIELDTYPES = ['Attach', 'Attach Image']

const props = defineProps({
  field: { type: Object, required: true },
  modelValue: { type: [String, Number, Boolean, Array], default: null },
  // Only set where the server offers a picker for this doctype's Link fields. Without one a
  // Link stays a plain box rather than a combobox that can never fill itself.
  linkOptionsPath: { type: String, default: '' },
  disabled: { type: Boolean, default: false },
})

// `update:modelValue` is every edit, including each keystroke; `change` is the value settled. A
// screen that saves on its own listens to `change`, so a half-typed key is never written.
const emit = defineEmits(['update:modelValue', 'change'])

function commit(value) {
  emit('update:modelValue', value)
  emit('change', value)
}

const { upload, isUploading } = useFileUpload()
const fileInput = ref(null)

// Frappe answers with 1/0 and numbers where an input wants a string, and a field never touched
// arrives as null.
const text = computed({
  get: () => (props.modelValue === null || props.modelValue === undefined ? '' : String(props.modelValue)),
  set: (value) => emit('update:modelValue', value),
})

const checked = computed(() => Boolean(props.modelValue) && props.modelValue !== '0')

function commitText(value) {
  if (!NUMERIC_FIELDTYPES.includes(props.field.fieldtype)) return commit(value)
  commit(value === '' ? null : Number(value))
}

function inputType(field) {
  if (field.is_secret) return 'password'
  if (NUMERIC_FIELDTYPES.includes(field.fieldtype)) return 'number'
  return 'text'
}

function selectOptions(field) {
  return (field.options ?? '')
    .split('\n')
    .filter(Boolean)
    .map((value) => ({ label: field.option_labels?.[value] ?? value, value }))
}

// An image inside the theme is stored as its path there, so its screen passes the address it is served at.
const thumbnail = computed(() => props.field.image_url ?? (/^(\/|https?:)/.test(text.value) ? text.value : null))
const fileName = computed(() => text.value.split('/').pop())

// The server says which settings shoppers see: a key or a certificate in the others must stay private.
const uploadOptions = computed(() => {
  if (props.field.fieldtype === 'Attach Image') return PUBLIC_IMAGE
  return props.field.is_public_file ? PUBLIC_FILE : { private: true }
})

async function uploadFile(event) {
  const [file] = [...(event.target.files ?? [])]
  event.target.value = ''
  if (!file) return

  try {
    const uploaded = await upload(file, uploadOptions.value)
    commit(uploaded.file_url)
  } catch (error) {
    toast.error(__('Could not upload {0}', [file.name]), { description: errorMessage(error) })
  }
}
</script>

<template>
  <Switch
    v-if="field.fieldtype === 'Check'"
    :model-value="checked"
    size="sm"
    :disabled="disabled"
    @update:model-value="commit"
  />

  <div v-else-if="field.fieldtype === 'Color'" class="flex w-full items-center gap-2 sm:w-72">
    <label
      class="relative size-7 shrink-0 cursor-pointer rounded-full border border-outline-gray-3 bg-surface-base has-[:disabled]:cursor-not-allowed has-[:focus-visible]:ring-2 has-[:focus-visible]:ring-outline-gray-3"
      :style="{ backgroundColor: text }"
      data-colour-swatch
    >
      <input
        :value="text"
        type="color"
        class="sr-only"
        :disabled="disabled"
        :aria-label="field.label"
        @input="emit('update:modelValue', $event.target.value)"
        @change="commit($event.target.value)"
      />
    </label>
    <TextInput
      v-model="text"
      class="min-w-0 flex-1"
      :disabled="disabled"
      :aria-label="__('{0} hex', [field.label])"
      placeholder="#000000"
      @change="commit($event.target.value)"
    />
  </div>

  <Select
    v-else-if="field.fieldtype === 'Select'"
    :model-value="text"
    class="w-full sm:w-72"
    :options="selectOptions(field)"
    :disabled="disabled"
    @update:model-value="commit"
  />

  <SettingsCollectionControl
    v-else-if="field.fieldtype === 'Collection'"
    :model-value="text"
    :disabled="disabled"
    @update:model-value="commit"
  />

  <SettingsProductsControl
    v-else-if="field.fieldtype === 'Products'"
    :model-value="modelValue ?? []"
    :max="field.max_products"
    :disabled="disabled"
    @update:model-value="commit"
  />

  <SettingsLinkControl
    v-else-if="field.fieldtype === 'Link' && linkOptionsPath"
    :field="field"
    :model-value="text"
    :options-path="linkOptionsPath"
    :disabled="disabled"
    @update:model-value="commit"
  />

  <div v-else-if="ATTACH_FIELDTYPES.includes(field.fieldtype)" class="flex w-full items-center gap-2 sm:w-72">
    <input
      ref="fileInput"
      type="file"
      class="hidden"
      :accept="field.fieldtype === 'Attach Image' ? 'image/*' : undefined"
      @change="uploadFile"
    />
    <Thumb v-if="text && field.fieldtype === 'Attach Image'" :image="thumbnail" />
    <p v-if="text" class="min-w-0 flex-1 truncate text-base text-ink-gray-7" :title="text">{{ fileName }}</p>
    <p v-else class="min-w-0 flex-1 text-base text-ink-gray-5">{{ __('Nothing uploaded') }}</p>
    <Button :loading="isUploading" :disabled="disabled" :label="text ? __('Replace') : __('Upload')" @click="fileInput.click()" />
    <Button
      v-if="text"
      icon="lucide-x"
      variant="ghost"
      :disabled="disabled"
      :aria-label="__('Remove {0}', [field.label])"
      @click="commit('')"
    />
  </div>

  <Textarea
    v-else-if="MULTILINE_FIELDTYPES.includes(field.fieldtype)"
    v-model="text"
    class="w-full sm:w-72"
    :rows="field.fieldtype === 'Code' ? 8 : 3"
    :placeholder="field.placeholder"
    :disabled="disabled"
    @change="commit($event.target.value)"
  />

  <TextInput
    v-else
    v-model="text"
    class="w-full sm:w-72"
    :type="inputType(field)"
    :placeholder="field.is_secret && field.is_set ? '••••••••' : (field.placeholder ?? '')"
    :disabled="disabled"
    @change="commitText($event.target.value)"
  />
</template>
