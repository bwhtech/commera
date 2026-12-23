<script setup>
import { Badge, Button, Icon, Skeleton } from 'frappe-ui'
import EmptyState from '../../EmptyState.vue'
import { pluginSummary, stateBadge } from '../../../data/customPluginState'
import { errorMessage } from '../../../data/errors'
import { __ } from '../../../data/translation'
import { lucideIcon } from '../../../ia/plugins'

defineProps({
  request: { type: Object, required: true },
  plugins: { type: Array, required: true },
})

const emit = defineEmits(['open'])
</script>

<template>
  <EmptyState
    v-if="request.error && !request.data"
    compact
    icon="lucide-triangle-alert"
    :title="__('Custom plugins could not be loaded')"
    :description="errorMessage(request.error)"
  >
    <Button :label="__('Try again')" :loading="request.loading" @click="request.reload()" />
  </EmptyState>

  <div v-else-if="!request.data" class="divide-y divide-outline-gray-1" aria-hidden="true">
    <div v-for="row in 2" :key="row" class="flex items-center gap-3 py-3">
      <Skeleton class="size-4 shrink-0 rounded-4" />
      <div class="min-w-0 flex-1">
        <Skeleton class="h-4 w-32 rounded-4" />
        <Skeleton class="mt-2 h-3.5 w-48 max-w-full rounded-4" />
      </div>
      <Skeleton class="h-7 w-12 rounded-4" />
    </div>
  </div>

  <EmptyState
    v-else-if="!plugins.length"
    compact
    icon="lucide-blocks"
    :title="__('No custom plugins yet')"
    :description="__('Build a small tool in Studio, such as a returns tracker, and use it in the dashboard.')"
  />

  <ul v-else class="divide-y divide-outline-gray-1">
    <li v-for="plugin in plugins" :key="plugin.name" class="flex items-center gap-3 py-3">
      <Icon :name="lucideIcon(plugin.icon)" class="size-4 shrink-0 text-ink-gray-6" />
      <div class="min-w-0 flex-1">
        <p class="truncate text-base text-ink-gray-8">{{ plugin.title }}</p>
        <p class="mt-1 truncate text-sm text-ink-gray-5">{{ pluginSummary(plugin) }}</p>
      </div>
      <Badge class="shrink-0" variant="subtle" v-bind="stateBadge(plugin)" />
      <Button
        class="shrink-0"
        :label="__('Edit')"
        :aria-label="__('Edit {0}', [plugin.title])"
        @click="emit('open', plugin.name)"
      />
    </li>
  </ul>
</template>
