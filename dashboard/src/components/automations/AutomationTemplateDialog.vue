<script setup>
import { computed, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { Badge, Button, Dialog, Skeleton, Spinner, toast } from 'frappe-ui'
import EmptyState from '../EmptyState.vue'
import {
  TEMPLATE_CATEGORIES,
  automationActions,
  filterTemplates,
  stepCountLabel,
  templateCategoryLabel,
  templateDescription,
  templateIcon,
  templateTitle,
  triggerSummary,
} from '../../data/automations'
import { useAdminRead } from '../../data/api'
import { __ } from '../../data/translation'

const open = defineModel('open', { type: Boolean, default: false })
const router = useRouter()

const category = ref('all')
const creatingId = ref('')

const templatesRequest = useAdminRead('automations.get_automation_templates', {
  immediate: false,
  quiet: true,
})

watch(
  open,
  (isOpen) => {
    if (!isOpen) return
    category.value = 'all'
    if (!templatesRequest.data && !templatesRequest.loading) {
      templatesRequest.reload()
    }
  },
  { immediate: true },
)

const templates = computed(() => filterTemplates(templatesRequest.data?.templates ?? [], category.value))

function startBlank() {
  if (creatingId.value) return
  open.value = false
  router.push({ name: 'AutomationEditor', params: { id: 'new' } })
}

async function useTemplate(template) {
  if (creatingId.value) return
  creatingId.value = template.id
  const created = await automationActions.call('create_automation_from_template', {
    template_id: template.id,
  })
  creatingId.value = ''
  if (!created?.name) return
  open.value = false
  toast.success(__('Draft "{0}" created', [created.title]))
  router.push({ name: 'AutomationEditor', params: { id: created.name } })
}
</script>

<template>
  <Dialog v-model:open="open" :title="__('New automation')" size="3xl">
    <div class="flex flex-col gap-4">
      <button
        type="button"
        class="flex w-full items-center gap-3 rounded-5 border border-outline-gray-2 bg-surface-gray-1 px-3.5 py-3 text-start transition-colors hover:border-outline-gray-3 hover:bg-surface-gray-2 disabled:opacity-60"
        :disabled="Boolean(creatingId)"
        @click="startBlank"
      >
        <span class="flex size-8 shrink-0 items-center justify-center rounded-4 bg-surface-white text-ink-gray-7 ring-1 ring-outline-gray-1">
          <span class="lucide-plus block size-4" aria-hidden="true" />
        </span>
        <span class="min-w-0 flex-1">
          <span class="block text-base-medium text-ink-gray-8">{{ __('Start from scratch') }}</span>
          <span class="mt-0.5 block text-sm text-ink-gray-5">
            {{ __('Build a custom workflow with any store trigger, delay, branch, and action.') }}
          </span>
        </span>
        <span class="lucide-chevron-right size-4 shrink-0 text-ink-gray-4 rtl:-scale-x-100" aria-hidden="true" />
      </button>

      <div class="flex flex-col gap-3">
        <div class="flex flex-wrap items-center justify-between gap-2">
          <h3 class="text-sm-medium text-ink-gray-7">{{ __('Starter templates') }}</h3>
          <div class="flex flex-wrap items-center gap-1" role="tablist" :aria-label="__('Template categories')">
            <button
              v-for="tab in TEMPLATE_CATEGORIES"
              :key="tab.value"
              type="button"
              role="tab"
              :aria-selected="category === tab.value"
              class="rounded-4 px-2.5 py-1 text-xs-medium transition-colors"
              :class="
                category === tab.value
                  ? 'bg-surface-gray-3 text-ink-gray-9'
                  : 'text-ink-gray-6 hover:bg-surface-gray-2 hover:text-ink-gray-8'
              "
              @click="category = tab.value"
            >
              {{ tab.label }}
            </button>
          </div>
        </div>

        <EmptyState
          v-if="templatesRequest.error && !templates.length"
          compact
          icon="lucide-triangle-alert"
          :title="__('Could not load starter templates')"
          :description="__('You can still start from scratch or try loading templates again.')"
        >
          <Button variant="subtle" theme="gray" :label="__('Try again')" @click="templatesRequest.reload()" />
        </EmptyState>

        <div v-else-if="templatesRequest.loading && !templates.length" class="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
          <Skeleton v-for="slot in 4" :key="slot" class="h-28 w-full rounded-5" />
        </div>

        <div v-else class="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
          <button
            v-for="template in templates"
            :key="template.id"
            type="button"
            class="flex flex-col justify-between gap-3 rounded-5 border border-outline-gray-1 bg-surface-white p-3.5 text-start transition-colors hover:border-outline-gray-3 hover:bg-surface-gray-1 disabled:opacity-60"
            :disabled="Boolean(creatingId)"
            @click="useTemplate(template)"
          >
            <div class="flex items-start gap-2.5">
              <span class="mt-0.5 flex size-7 shrink-0 items-center justify-center rounded-4 bg-surface-gray-2 text-ink-gray-7">
                <Spinner v-if="creatingId === template.id" class="size-3.5" />
                <span v-else :class="[templateIcon(template), 'block size-4']" aria-hidden="true" />
              </span>
              <div class="min-w-0 flex-1">
                <span class="block text-sm-medium leading-snug text-ink-gray-8">
                  {{ templateTitle(template) }}
                </span>
                <p class="mt-1 text-xs leading-relaxed text-ink-gray-6">
                  {{ templateDescription(template) }}
                </p>
              </div>
            </div>

            <div class="flex items-center justify-between gap-2 text-xs text-ink-gray-5">
              <span class="truncate">{{ triggerSummary(template) }} · {{ stepCountLabel(template.step_count) }}</span>
              <Badge
                class="shrink-0"
                :label="templateCategoryLabel(template.category)"
                theme="gray"
                variant="subtle"
                size="sm"
              />
            </div>
          </button>
        </div>
      </div>
    </div>
  </Dialog>
</template>
