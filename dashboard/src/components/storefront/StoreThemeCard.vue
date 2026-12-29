<script setup>
import { Button } from 'frappe-ui'
import ThemeCard from './ThemeCard.vue'
import { __ } from '../../data/translation'

defineProps({
  theme: { type: Object, required: true },
  installing: { type: Boolean, default: false },
  disabled: { type: Boolean, default: false },
})

defineEmits(['install'])
</script>

<template>
  <ThemeCard
    :name="theme.theme_name"
    :image="theme.thumbnail"
    :description="theme.description"
    :to="{ name: 'StorefrontStoreTheme', params: { name: theme.name } }"
  >
    <template #actions>
      <Button
        class="relative after:absolute after:-inset-1.5"
        size="md"
        :label="__('Install')"
        :aria-label="__('Install {0}', [theme.theme_name])"
        :loading="installing"
        :disabled="disabled"
        @click="$emit('install', theme)"
      />
    </template>
  </ThemeCard>
</template>
