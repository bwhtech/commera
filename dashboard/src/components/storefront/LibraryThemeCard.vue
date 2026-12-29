<script setup>
import { computed } from 'vue'
import { Badge, Button, Dropdown } from 'frappe-ui'
import ThemeCard from './ThemeCard.vue'
import { __ } from '../../data/translation'
import { useThemeSummary } from '../../utils/useThemeSummary'

const props = defineProps({
  theme: { type: Object, required: true },
  activating: { type: Boolean, default: false },
  disabled: { type: Boolean, default: false },
  highlighted: { type: Boolean, default: false },
})

const emit = defineEmits(['activate', 'delete'])

const { isClassic, summary, editorRoute, builderUrl, thumbnail } = useThemeSummary(() => props.theme)

const actions = computed(() =>
  [
    editorRoute.value && { label: __('Customize'), icon: 'lucide-pencil', route: editorRoute.value },
    builderUrl.value && {
      label: __('Edit in Builder'),
      icon: 'lucide-external-link',
      onClick: () => window.open(builderUrl.value, '_blank', 'noopener'),
    },
    props.theme.can_delete && {
      label: __('Delete'),
      icon: 'lucide-trash-2',
      theme: 'red',
      onClick: () => emit('delete', props.theme),
    },
  ].filter(Boolean),
)
</script>

<template>
  <ThemeCard
    :name="theme.theme_name"
    :image="thumbnail"
    :description="summary"
    :muted="isClassic"
    :highlighted="highlighted"
    :to="editorRoute"
    :href="builderUrl"
  >
    <template v-if="isClassic" #badge>
      <Badge :label="__('Classic')" theme="gray" variant="subtle" />
    </template>
    <template #actions>
      <Dropdown v-if="actions.length" :options="actions" align="end">
        <Button
          class="relative after:absolute after:-inset-1.5"
          size="md"
          variant="ghost"
          icon="lucide-ellipsis"
          :label="__('{0} actions', [theme.theme_name])"
          :disabled="disabled"
        />
      </Dropdown>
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
