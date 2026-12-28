<script setup>
import { computed } from 'vue'
import { useDebounceFn } from '@vueuse/core'
import { Button, FormLabel, ScrollArea } from 'frappe-ui'
import SettingsFieldControl from '../settings/SettingsFieldControl.vue'
import { isSettingUsed, sectionSettingToField } from '../../utils/sectionSettingToField'
import { blockLabel, isTranslatable, maxProducts } from '../../data/themeLayout'
import { language, languageDirection } from '../../data/boot'
import { __ } from '../../data/translation'

const props = defineProps({
  editor: { type: Object, required: true },
})

const { state, selected, select, settingValue, settingPlaceholder, setSetting, commit, toggleHidden } =
  props.editor
const { removeSection, removeBlock } = props.editor

const fields = computed(() => {
  const current = selected.value
  if (!current?.schema) return []
  const settings = current.schema.settings ?? []
  const sourceSetting = settings.find((setting) => setting.id === 'source')
  const source = sourceSetting && settingValue(current.owner, sourceSetting)
  return settings.filter((setting) => isSettingUsed(setting, source)).map((setting) => {
    const field = sectionSettingToField(setting)
    if (setting.type === 'products') {
      field.max_products = maxProducts(current.sectionSchema)
      field.description = __('Pick up to {0}.', [field.max_products])
    }
    field.placeholder = settingPlaceholder(current.owner, setting)
    if (setting.type === 'image') field.image_url = state.imageUrls[settingValue(current.owner, setting)]
    return { setting, field }
  })
})

// The browser's own list grammar, so "a, b or c" reads right in the admin's language.
const BLOCK_LIST = new Intl.ListFormat([language, 'en'], { type: 'disjunction' })

const blockNames = computed(() =>
  BLOCK_LIST.format(Object.entries(selected.value?.schema?.blocks ?? {}).map(([type, blockSchema]) => blockSchema.name ?? type)),
)

const title = computed(() => {
  const { kind, section, block, sectionSchema, schema } = selected.value
  return kind === 'block' ? blockLabel(section, block, sectionSchema) : schema.name
})

function back() {
  const current = selected.value
  if (current?.kind === 'block') select({ kind: 'section', group: current.group, section: current.section.id })
  else select(null)
}

function remove() {
  const current = selected.value
  if (current.kind === 'block') removeBlock(current.group, current.section.id, current.block.id)
  else removeSection(current.group, current.section.id)
}

const TYPING_PAUSE_MS = 400
const renderAfterTyping = useDebounceFn(commit, TYPING_PAUSE_MS)

function update(setting, value) {
  setSetting(selected.value.owner, setting, value)
  if (isTranslatable(setting)) renderAfterTyping()
}

function settle(setting, value) {
  setSetting(selected.value.owner, setting, value)
  commit()
}
</script>

<template>
  <div v-if="selected" class="flex h-full flex-col" data-settings-panel>
    <div class="touch-bar shrink-0 border-b border-outline-gray-2 px-4 py-3">
      <div class="flex items-center gap-1">
        <Button
          v-if="selected.kind === 'block'"
          variant="ghost"
          icon="lucide-arrow-left rtl:-scale-x-100"
          :aria-label="__('Back to {0}', [selected.sectionSchema.name])"
          @click="back"
        />
        <h2 tabindex="-1" class="min-w-0 flex-1 truncate outline-none text-lg-semibold text-ink-gray-9">{{ title }}</h2>
        <Button
          v-if="selected.kind === 'section' && !selected.locked"
          variant="ghost"
          :icon="selected.section.hidden ? 'lucide-eye-off' : 'lucide-eye'"
          :aria-label="selected.section.hidden ? __('Show section') : __('Hide section')"
          @click="toggleHidden(selected.group, selected.section.id)"
        />
        <Button
          v-if="selected.kind === 'block' || !selected.locked"
          variant="ghost"
          icon="lucide-trash-2"
          :aria-label="selected.kind === 'block' ? __('Remove block') : __('Remove section')"
          @click="remove"
        />
        <Button v-if="selected.kind === 'section'" variant="ghost" icon="lucide-x" :aria-label="__('Close')" @click="back" />
      </div>
      <p v-if="selected.kind === 'block'" class="mt-1 ps-8 text-sm text-ink-gray-5 [@media(pointer:coarse)]:ps-11">
        {{ __('In {0}', [selected.sectionSchema.name]) }}
      </p>
      <p v-else-if="selected.section.hidden" class="mt-1 text-sm text-ink-gray-5">
        {{ __('Hidden. It stays in the layout but the store does not show it.') }}
      </p>
    </div>

    <ScrollArea class="min-h-0 flex-1" viewport-class="p-4">
      <p v-if="!fields.length && blockNames" class="text-p-sm text-ink-gray-5">
        {{ __('This section has no settings of its own. Add a {0} to it in the list.', [blockNames]) }}
      </p>
      <p v-else-if="!fields.length" class="text-p-sm text-ink-gray-5">
        {{ selected.kind === 'block' ? __('This block has no settings.') : __('This section has no settings.') }}
      </p>
      <div class="flex flex-col gap-4">
        <div
          v-for="{ setting, field } in fields"
          :key="`${state.language}:${field.fieldname}`"
          class="flex gap-1.5"
          data-editor-field
          :class="field.fieldtype === 'Check' ? 'flex-wrap items-center justify-between' : 'flex-col'"
        >
          <FormLabel :id="`setting-${field.fieldname}`" :label="field.label" />
          <SettingsFieldControl
            :id="`setting-${field.fieldname}`"
            :model-value="settingValue(selected.owner, setting)"
            :class="field.fieldtype === 'Check' ? undefined : '!w-full'"
            :field="field"
            :dir="isTranslatable(setting) ? languageDirection(state.language) : undefined"
            @update:model-value="update(setting, $event)"
            @change="settle(setting, $event)"
          />
          <p v-if="field.description" class="w-full text-p-sm text-ink-gray-5">{{ field.description }}</p>
        </div>
      </div>
    </ScrollArea>
  </div>

  <div v-else class="flex h-full flex-col items-center justify-center gap-2 px-6 text-center">
    <span class="lucide-mouse-pointer-click size-6 text-ink-gray-4" aria-hidden="true" />
    <p class="text-base text-ink-gray-7">{{ __('Select a section') }}</p>
    <p class="text-p-sm text-ink-gray-5">{{ __('Click it in the preview or in the list to change its settings.') }}</p>
  </div>
</template>
