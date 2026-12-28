<script setup>
import { Button, Popover, TabButtons } from 'frappe-ui'
import { storefrontLanguageOptions } from '../../data/boot'
import { __ } from '../../data/translation'

defineProps({
  state: { type: Object, required: true },
})
</script>

<template>
  <Popover v-if="storefrontLanguageOptions.length > 1" side="top" align="center" :offset="8">
    <template #trigger="{ open }">
      <Button
        :variant="open ? 'subtle' : 'ghost'"
        icon="lucide-ellipsis"
        :aria-label="__('More preview options')"
        :aria-expanded="open"
      />
    </template>
    <template #default>
      <div class="flex w-36 flex-col gap-1.5 p-1" data-preview-options>
        <TabButtons
          v-model="state.language"
          :options="storefrontLanguageOptions"
          fluid
          :aria-label="__('Preview language')"
        />
      </div>
    </template>
  </Popover>
</template>
