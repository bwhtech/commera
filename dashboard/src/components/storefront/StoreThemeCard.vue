<script setup>
import { Button } from 'frappe-ui'
import ThemeCard from './ThemeCard.vue'
import { __ } from '../../data/translation'
import { useThemeSummary } from '../../utils/useThemeSummary'

const props = defineProps({
  theme: { type: Object, required: true },
  installing: { type: Boolean, default: false },
  disabled: { type: Boolean, default: false },
})

defineEmits(['install'])

const { thumbnail } = useThemeSummary(() => props.theme)
</script>

<template>
  <ThemeCard
    :name="theme.theme_name"
    :image="thumbnail"
    :description="theme.description"
    :to="{ name: 'StorefrontStoreTheme', params: { name: theme.name } }"
  >
    <template #actions>
      <Button
        class="relative after:absolute after:-inset-1.5"
        size="md"
        :label="__('Install theme')"
        :aria-label="__('Install {0}', [theme.theme_name])"
        :loading="installing"
        :disabled="disabled"
        @click="$emit('install', theme)"
      />
    </template>
  </ThemeCard>
</template>
