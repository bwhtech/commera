<script setup>
import { Badge, Button } from 'frappe-ui'
import ThemeCard from './ThemeCard.vue'
import { __ } from '../../data/translation'
import { useThemeSummary } from '../../utils/useThemeSummary'

const props = defineProps({
  theme: { type: Object, required: true },
  activating: { type: Boolean, default: false },
  disabled: { type: Boolean, default: false },
})

defineEmits(['activate'])

const { isBuilder, isClassic, summary, editorRoute, thumbnail } = useThemeSummary(() => props.theme)
</script>

<template>
  <ThemeCard
    :name="theme.theme_name"
    :image="thumbnail"
    :description="summary"
    :muted="isClassic"
  >
    <template v-if="isClassic" #badge>
      <Badge :label="__('Classic')" theme="gray" variant="subtle" />
    </template>
    <template #actions>
      <Button
        v-if="editorRoute"
        class="relative after:absolute after:-inset-1.5"
        size="md"
        variant="ghost"
        icon="lucide-pencil"
        :label="__('Customize {0}', [theme.theme_name])"
        :tooltip="__('Customize')"
        :route="editorRoute"
      />
      <Button
        v-else-if="isBuilder && theme.builder_editor_url"
        size="md"
        variant="ghost"
        icon="lucide-external-link"
        :label="__('Edit in Builder')"
        :tooltip="__('Edit in Builder')"
        :href="theme.builder_editor_url"
      />
      <Button
        class="relative after:absolute after:-inset-1.5"
        size="md"
        :label="__('Switch')"
        :aria-label="__('Switch theme to {0}', [theme.theme_name])"
        :loading="activating"
        :disabled="disabled"
        @click="$emit('activate', theme)"
      />
    </template>
  </ThemeCard>
</template>
