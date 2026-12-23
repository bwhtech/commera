<script setup>
import { Badge, Button, Icon, Skeleton } from 'frappe-ui'
import EmptyState from '../../EmptyState.vue'
import { errorMessage } from '../../../data/errors'
import { __ } from '../../../data/translation'
import { appIcon } from '../../../ia/plugins'

defineProps({
  request: { type: Object, required: true },
  plugins: { type: Array, required: true },
})

const emit = defineEmits(['open'])

function pluginCount(app) {
  const count = app.entries.length
  return count === 1 ? __('1 addition to the dashboard') : __('{0} additions to the dashboard', [count])
}
</script>

<template>
  <!-- The refusal itself is already toasted by useAdminRead. This says why the panel is empty:
       only a permission refusal is about the role, anything else is worth another try. -->
  <EmptyState
    v-if="request.error?.type === 'PermissionError'"
    compact
    icon="lucide-lock"
    :title="__('Hidden from your role')"
    :description="__('Installed plugins are only listed for a System Manager.')"
  />
  <EmptyState
    v-else-if="request.error"
    compact
    icon="lucide-triangle-alert"
    :title="__('Plugins could not be loaded')"
    :description="errorMessage(request.error)"
  >
    <Button :label="__('Try again')" :loading="request.loading" @click="request.reload()" />
  </EmptyState>

  <div v-else-if="!request.data" class="divide-y divide-outline-gray-1" aria-hidden="true">
    <div v-for="row in 3" :key="row" class="flex items-center gap-3 py-3">
      <Skeleton class="size-4 shrink-0 rounded-4" />
      <div class="min-w-0 flex-1">
        <Skeleton class="h-4 w-32 rounded-4" />
        <Skeleton class="mt-2 h-3.5 w-48 rounded-4" />
      </div>
      <Skeleton class="h-7 w-16 rounded-4" />
    </div>
  </div>

  <EmptyState
    v-else-if="!plugins.length"
    compact
    icon="lucide-blocks"
    :title="__('No app plugins installed')"
    :description="__('Plugins built for Commera show up here once they are installed on this site.')"
  />

  <div v-else class="divide-y divide-outline-gray-1">
    <div v-for="app in plugins" :key="app.app" class="flex items-center gap-3 py-3">
      <Icon :name="appIcon(app.app, app.icon_url)" class="size-4 shrink-0 text-ink-gray-6" />
      <div class="min-w-0 flex-1">
        <div class="flex items-center gap-2">
          <p class="truncate text-base text-ink-gray-8">{{ app.title }}</p>
          <span v-if="app.version" class="shrink-0 text-sm text-ink-gray-5">{{ app.version }}</span>
        </div>
        <p class="mt-1 text-sm text-ink-gray-5">
          {{ pluginCount(app) }}
          <template v-if="app.problems.length"> · {{ __('{0} not loaded', [app.problems.length]) }}</template>
        </p>
      </div>
      <Badge
        v-if="app.failed_deliveries"
        class="shrink-0"
        theme="red"
        variant="subtle"
        :label="__('{0} failed', [app.failed_deliveries])"
      />
      <Button class="shrink-0" :label="__('Open')" @click="emit('open', app)" />
    </div>
  </div>
</template>
