<script setup>
import { computed, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { Badge, Button, Skeleton, Spinner, toast } from 'frappe-ui'
import DialogShell from '../DialogShell.vue'
import EmptyState from '../EmptyState.vue'
import ListTabs from '../ListTabs.vue'
import {
  automationActions,
  automationMetaLine,
  filterTemplates,
  templateCategoryLabel,
  templateCategoryOptions,
  templateDescription,
  templateIcon,
  templateTitle,
} from '../../data/automations'
import { useAdminRead } from '../../data/api'
import { __ } from '../../data/translation'

const open = defineModel('open', { type: Boolean, default: false })
const router = useRouter()

const shell = ref(null)
const category = ref('all')
const creatingId = ref('')

const templatesRequest = useAdminRead('automations.get_automation_templates', {
  immediate: false,
  quiet: true,
})

const allTemplates = computed(() => templatesRequest.data?.templates ?? [])
const categoryOptions = computed(() => templateCategoryOptions(allTemplates.value))
const templates = computed(() => filterTemplates(allTemplates.value, category.value))
const showTabs = computed(() => allTemplates.value.length > 0)

watch(
  open,
  (isOpen) => {
    if (!isOpen) return
    category.value = 'all'
    if (!allTemplates.value.length && !templatesRequest.loading) {
      templatesRequest.reload()
    }
  },
  { immediate: true },
)

watch(category, () => {
  shell.value?.scrollToTop()
})

function startBlank() {
  if (creatingId.value) return
  open.value = false
  router.push({ name: 'AutomationEditor', params: { id: 'new' } })
}

async function useTemplate(template) {
  if (creatingId.value) return
  creatingId.value = template.id
  try {
    const created = await automationActions.call('create_automation_from_template', {
      template_id: template.id,
    })
    if (!created?.name) return
    toast.success(__('Draft "{0}" created', [created.title]))
    await router.push({ name: 'AutomationEditor', params: { id: created.name } })
    open.value = false
  } finally {
    creatingId.value = ''
  }
}
</script>

<template>
  <DialogShell
    ref="shell"
    v-model:open="open"
    :title="__('New automation')"
    size="3xl"
    position="top"
    close-button="always"
    :dismissible="!creatingId"
    :close-disabled="Boolean(creatingId)"
  >
    <template #header>
      <p class="mt-1 text-p-sm text-ink-gray-6">
        {{ __('Pick a starter template or start from scratch. Templates open as disabled drafts.') }}
      </p>
      <div
        class="mt-3 sm:h-7"
        :class="[
          creatingId ? 'opacity-60' : '',
          !showTabs && !templatesRequest.loading ? 'hidden sm:block' : '',
        ]"
        :inert="Boolean(creatingId)"
      >
        <ListTabs v-if="showTabs" v-model="category" :options="categoryOptions" />
        <Skeleton
          v-else-if="templatesRequest.loading"
          class="h-7 w-[22rem] max-w-full rounded-4"
          aria-hidden="true"
        />
      </div>
    </template>

    <span class="sr-only" role="status" aria-live="polite">
      {{ creatingId ? __('Creating draft…') : '' }}
    </span>

    <!-- Fixed desktop stage keeps the top-pinned dialog stationary across every state. -->
    <div class="sm:min-h-[27.75rem]">
      <div
        v-if="templatesRequest.loading && !allTemplates.length"
        class="grid grid-cols-1 gap-3 sm:grid-cols-2"
        :aria-label="__('Loading starter templates')"
        role="status"
      >
        <div
          v-for="slot in 6"
          :key="slot"
          class="flex min-h-[8.25rem] flex-col justify-between gap-3 rounded-6 border border-outline-gray-1 bg-surface-elevation-2 p-4 sm:min-h-[8.75rem]"
        >
          <div class="flex items-start gap-3">
            <Skeleton class="size-8 shrink-0 rounded-4" />
            <div class="min-w-0 flex-1 space-y-2 pt-0.5">
              <Skeleton class="h-4 w-3/4 rounded-3" />
              <Skeleton class="h-3.5 w-full rounded-3" />
              <Skeleton class="h-3.5 w-4/5 rounded-3" />
            </div>
          </div>
          <div class="flex items-center justify-between gap-2">
            <Skeleton class="h-3.5 w-28 rounded-3" />
            <Skeleton class="h-5 w-16 rounded-full" />
          </div>
        </div>
      </div>

      <div
        v-else-if="templatesRequest.error && !allTemplates.length"
        class="flex min-h-[16rem] items-center justify-center sm:min-h-[27.75rem]"
      >
        <EmptyState
          class="sm:-mt-4"
          compact
          icon="lucide-triangle-alert"
          :title="__('Could not load starter templates')"
          :description="__('You can still start from scratch below or try loading templates again.')"
        >
          <template #actions>
            <Button
              class="mt-2"
              variant="subtle"
              theme="gray"
              :label="__('Try again')"
              :loading="templatesRequest.loading"
              @click="templatesRequest.reload()"
            />
          </template>
        </EmptyState>
      </div>

      <div
        v-else-if="!allTemplates.length"
        class="flex min-h-[16rem] items-center justify-center sm:min-h-[27.75rem]"
      >
        <EmptyState
          class="sm:-mt-4"
          compact
          icon="lucide-workflow"
          :title="__('No starter templates available')"
          :description="__('Start from scratch below to build your own automation.')"
        />
      </div>

      <div
        v-else-if="!templates.length"
        class="flex min-h-[16rem] items-center justify-center sm:min-h-[27.75rem]"
      >
        <EmptyState
          class="sm:-mt-4"
          compact
          icon="lucide-search-x"
          :title="__('No templates in this category')"
          :description="__('Switch back to all templates or start from scratch below.')"
        >
          <template #actions>
            <Button
              class="mt-2"
              variant="subtle"
              theme="gray"
              :label="__('Show all templates')"
              @click="category = 'all'"
            />
          </template>
        </EmptyState>
      </div>

      <Transition
        v-else
        appear
        mode="out-in"
        enter-active-class="transition-opacity duration-150 ease-out-strong motion-reduce:transition-none"
        enter-from-class="opacity-0"
        leave-active-class="transition-opacity duration-100 ease-out-strong motion-reduce:transition-none"
        leave-to-class="opacity-0"
      >
        <div :key="category" class="grid grid-cols-1 content-start gap-3 sm:grid-cols-2">
          <button
            v-for="template in templates"
            :key="template.id"
            type="button"
            class="flex min-h-[8.25rem] flex-col justify-between gap-3 rounded-6 border p-4 text-start transition-[background-color,border-color,transform,opacity] duration-150 ease-out-strong focus-visible:outline focus-visible:outline-2 focus-visible:outline-ink-gray-8 motion-reduce:transition-none motion-reduce:active:scale-100 sm:min-h-[8.75rem]"
            :class="
              creatingId === template.id
                ? 'border-outline-gray-4 bg-surface-gray-2'
                : creatingId
                  ? 'cursor-not-allowed border-outline-gray-2 bg-surface-elevation-2 opacity-50'
                  : 'border-outline-gray-2 bg-surface-elevation-2 can-hover:hover:border-outline-gray-3 can-hover:hover:bg-surface-gray-2 active:scale-[0.985] active:bg-surface-gray-3'
            "
            :disabled="Boolean(creatingId)"
            :aria-busy="creatingId === template.id ? 'true' : undefined"
            @click="useTemplate(template)"
          >
            <div class="flex items-start gap-3">
              <span
                class="flex size-8 shrink-0 items-center justify-center rounded-4 text-ink-gray-7 ring-1 ring-inset"
                :class="
                  creatingId === template.id
                    ? 'bg-surface-elevation-2 ring-outline-gray-2'
                    : 'bg-surface-gray-2 ring-outline-gray-1'
                "
              >
                <Spinner v-if="creatingId === template.id" class="size-4" />
                <span v-else :class="[templateIcon(template), 'block size-4']" aria-hidden="true" />
              </span>
              <div class="min-w-0 flex-1">
                <span class="block text-base-medium text-ink-gray-8">
                  {{ templateTitle(template) }}
                </span>
                <p class="mt-1 text-p-sm text-ink-gray-6">
                  {{ templateDescription(template) }}
                </p>
              </div>
            </div>

            <div class="flex min-h-5 items-center justify-between gap-2 text-xs tabular-nums text-ink-gray-6">
              <span class="truncate">
                {{ creatingId === template.id ? __('Creating draft…') : automationMetaLine(template) }}
              </span>
              <Badge
                v-if="category === 'all' && creatingId !== template.id"
                class="shrink-0"
                :label="templateCategoryLabel(template.category)"
                theme="gray"
                variant="subtle"
                size="sm"
              />
            </div>
          </button>
        </div>
      </Transition>
    </div>

    <template #footer="{ buttonSize }">
      <div class="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
        <span class="hidden text-sm text-ink-gray-6 sm:inline">
          {{ __('Need a custom automation?') }}
        </span>
        <Button
          class="w-full sm:w-auto"
          variant="subtle"
          theme="gray"
          :size="buttonSize"
          icon-left="lucide-plus"
          :label="__('Start from scratch')"
          :disabled="Boolean(creatingId)"
          @click="startBlank"
        />
      </div>
    </template>
  </DialogShell>
</template>
