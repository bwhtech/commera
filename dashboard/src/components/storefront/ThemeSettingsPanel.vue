<script setup>
import { computed, ref, watch } from 'vue'
import { Button, FormLabel, ScrollArea } from 'frappe-ui'
import SettingsFieldControl from '../settings/SettingsFieldControl.vue'
import { isStorefrontPublished } from '../../data/storefront'
import { normalize } from '../../data/useSettingsAutosave'

const props = defineProps({
  editor: { type: Object, required: true },
})

const emit = defineEmits(['close', 'dirty'])

const { state, saveThemeSettings } = props.editor

const values = ref({})
const saving = ref(false)

const fields = computed(() => (state.settings.groups ?? []).flatMap((group) => group.fields))

watch(
  () => state.settings,
  () => {
    values.value = Object.fromEntries(fields.value.map((field) => [field.fieldname, field.value ?? '']))
  },
  { immediate: true },
)

const changes = computed(() =>
  Object.fromEntries(
    fields.value
      .filter((field) => normalize(values.value[field.fieldname]) !== normalize(field.value))
      .map((field) => [field.fieldname, values.value[field.fieldname]]),
  ),
)

const isDirty = computed(() => Object.keys(changes.value).length > 0)
watch(isDirty, (dirty) => emit('dirty', dirty), { immediate: true })

async function save() {
  saving.value = true
  try {
    return await saveThemeSettings(changes.value)
  } finally {
    saving.value = false
  }
}

defineExpose({ save })

function plainText(html) {
  if (!html) return ''
  const element = document.createElement('div')
  element.innerHTML = html
  return element.textContent.replace(/\s+/g, ' ').trim()
}
</script>

<template>
  <div class="flex h-full flex-col" data-theme-settings-panel>
    <div class="touch-bar shrink-0 border-b border-outline-gray-2 px-4 py-3">
      <div class="flex items-center gap-1">
        <h2 tabindex="-1" class="min-w-0 flex-1 truncate outline-none text-lg-semibold text-ink-gray-9">{{ __('Theme settings') }}</h2>
        <Button variant="ghost" icon="lucide-x" :aria-label="__('Close theme settings')" @click="emit('close')" />
      </div>
    </div>

    <ScrollArea class="min-h-0 flex-1" viewport-class="p-4">
      <p v-if="!state.live" class="mb-6 text-p-sm text-ink-gray-5">
        {{ __('Switch to {0} to edit its theme settings.', [state.theme]) }}
      </p>
      <p v-if="!state.settings.groups?.length" class="text-p-sm text-ink-gray-5">
        {{ __('This theme ships no settings of its own.') }}
      </p>
      <div class="flex flex-col gap-8">
        <section v-for="group in state.settings.groups" :key="group.label" class="flex flex-col gap-3">
          <h3 class="text-base font-semibold text-ink-gray-9">{{ group.label }}</h3>
          <div
            v-for="field in group.fields"
            :key="field.fieldname"
            class="flex gap-1.5"
            data-editor-field
            :class="field.fieldtype === 'Check' ? 'flex-wrap items-center justify-between' : 'flex-col'"
          >
            <FormLabel :id="`theme-${field.fieldname}`" :label="field.label" />
            <SettingsFieldControl
              :id="`theme-${field.fieldname}`"
              v-model="values[field.fieldname]"
              :class="field.fieldtype === 'Check' ? undefined : '!w-full'"
              :field="field"
              :disabled="!state.live || saving"
            />
            <p v-if="plainText(field.description)" class="w-full text-p-sm text-ink-gray-5">
              {{ plainText(field.description) }}
            </p>
          </div>
        </section>
      </div>
    </ScrollArea>

    <div class="touch-bar shrink-0 border-t border-outline-gray-2 p-4">
      <p v-if="state.live && isStorefrontPublished" class="mb-2 text-p-sm text-ink-gray-5">
        {{ __('Applies to your live store immediately. Layout drafts are not published.') }}
      </p>
      <Button class="w-full" variant="solid" :label="__('Save theme settings')" :disabled="!isDirty || saving" :loading="saving" @click="save" />
    </div>
  </div>
</template>
