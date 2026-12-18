<script setup>
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import { onBeforeRouteLeave, useRoute } from 'vue-router'
import { createReusableTemplate, useEventListener, useLocalStorage } from '@vueuse/core'
import { usePageQuery } from '../../utils/pageWidth'
import { SplitterGroup, SplitterPanel, SplitterResizeHandle } from 'reka-ui'
import { Badge, Breadcrumbs, Button, Dropdown, Skeleton, TabButtons, dialog, toast } from 'frappe-ui'
import EmptyState from '../../components/EmptyState.vue'
import LayoutPreviewCanvas from '../../components/storefront/LayoutPreviewCanvas.vue'
import LayoutPreviewFrame from '../../components/storefront/LayoutPreviewFrame.vue'
import LayoutSectionPicker from '../../components/storefront/LayoutSectionPicker.vue'
import LayoutSectionTree from '../../components/storefront/LayoutSectionTree.vue'
import LayoutSettingsPanel from '../../components/storefront/LayoutSettingsPanel.vue'
import PreviewEntryPicker from '../../components/storefront/PreviewEntryPicker.vue'
import ThemeSettingsPanel from '../../components/storefront/ThemeSettingsPanel.vue'
import PreviewOptions from '../../components/storefront/PreviewOptions.vue'
import { SECTION_GROUPS, createLayoutEditor, pageLabel, saveThemeThumbnail } from '../../data/themeLayout'
import { errorMessage } from '../../data/errors'
import { isStorefrontPublished } from '../../data/storefront'
import { __ } from '../../data/translation'
import { rememberPreviewEntry } from '../../ia/previewEntry'
import { confirmLeave } from '../../utils/confirmLeave'

const PANELS = [
  { label: __('Sections'), value: 'tree' },
  { label: __('Preview'), value: 'preview' },
  { label: __('Settings'), value: 'settings' },
]

const route = useRoute()

const editor = createLayoutEditor(String(route.params.theme))
const { state, hasUnsavedChanges, hasUnpublishedChanges, busy, saveIfChanged, switchPage } = editor

const pickingGroup = ref(null)

const isWide = usePageQuery('(min-width: 1024px)')
const panel = ref('tree')

const [DefineTreePanel, TreePanel] = createReusableTemplate()

const treePanel = ref(null)
const treeWidth = useLocalStorage('commera-theme-editor-panels', 288)
const settingsOpen = ref(true)
const maximised = ref(null)
const pendingAction = ref(null)

const themeSettingsOpen = ref(false)
const themeSettingsDirty = ref(false)
const themeSettingsMounted = ref(false)
let selectionBeforeThemeSettings = null

const hasSettings = computed(() => Boolean(state.selection) || themeSettingsOpen.value)
const panels = computed(() => PANELS.filter((option) => option.value !== 'settings' || hasSettings.value))

watch(themeSettingsOpen, (open) => {
  if (!open) themeSettingsMounted.value = false
})

watch(hasSettings, (shown) => {
  if (!shown && panel.value === 'settings') panel.value = 'tree'
})


function showSettingsSlot() {
  if (!isWide.value) panel.value = 'settings'
  else if (!maximised.value) settingsOpen.value = true
}

function closeThemeSettings(then) {
  themeSettingsOpen.value = false
  if (then) then()
  else if (selectionBeforeThemeSettings) editor.select(selectionBeforeThemeSettings, { scroll: false })
  selectionBeforeThemeSettings = null
}

function leaveThemeSettings(then) {
  if (!themeSettingsDirty.value) return closeThemeSettings(then)
  dialog.confirm({
    title: __('Discard unsaved theme settings?'),
    message: __('The changes you have not saved are lost.'),
    theme: 'red',
    confirmLabel: __('Discard'),
    onConfirm: () => {
      themeSettingsDirty.value = false
      closeThemeSettings(then)
    },
  })
}

function toggleThemeSettings() {
  if (themeSettingsOpen.value) return leaveThemeSettings()
  selectionBeforeThemeSettings = state.selection
  editor.select(null)
  if (!isWide.value) panel.value = 'settings'
  else themeSettingsMounted.value = true
  themeSettingsOpen.value = true
}

const breadcrumbs = computed(() => [
  { label: __('Home'), route: '/' },
  { label: __('Themes'), route: { name: 'StorefrontTheme' } },
  { label: state.theme },
])

async function toggleMaximise() {
  const previous = maximised.value
  if (previous) {
    treePanel.value.expand()
    await nextTick()
    maximised.value = null
    settingsOpen.value = previous.settings
    await nextTick()
    treePanel.value.resize(previous.treeSize)
    return
  }
  maximised.value = { settings: settingsOpen.value, treeSize: treePanel.value.getSize() }
  await nextTick()
  treePanel.value.collapse()
  settingsOpen.value = false
}

watch(
  () => state.selection,
  (selection) => {
    if (!selection) return
    if (themeSettingsOpen.value && themeSettingsDirty.value) {
      editor.select(null)
      leaveThemeSettings(() => editor.select(selection))
      return
    }
    themeSettingsOpen.value = false
    showSettingsSlot()
  },
)

onMounted(() => {
  const { page = 'index', entry } = route.query
  if (entry) rememberPreviewEntry(state.theme, page, entry)
  editor.load(page)
})

const pageOptions = computed(() =>
  state.pages
    .filter((page) => !SECTION_GROUPS.includes(page))
    .map((page) => ({
      label: pageLabel(page),
      icon: page === state.page ? 'lucide-check' : 'lucide-file',
      onClick: () => switchPage(page),
    })),
)

function pickSection(type) {
  editor.addSection(pickingGroup.value, type)
  pickingGroup.value = null
}

async function track(label, work) {
  pendingAction.value = label
  try {
    return await work()
  } finally {
    pendingAction.value = null
  }
}

const hasChanges = computed(() => hasUnsavedChanges.value || hasUnpublishedChanges.value)

async function save() {
  if (!hasUnsavedChanges.value) return toast.info(__('Nothing to save'))
  if (await track('Save', () => editor.save())) toast.success(__('Draft saved'))
}

function publish() {
  if (!hasChanges.value) return toast.info(__('Already published'))
  dialog.confirm({
    title: __('Publish theme changes?'),
    message: !state.live
      ? __('This theme will stay inactive until you switch to it.')
      : isStorefrontPublished.value
        ? __('Shoppers will see the new layout immediately.')
        : __('The layout will update. Your store will stay private.'),
    confirmLabel: __('Publish theme'),
    onConfirm: publishConfirmed,
  })
}

async function publishConfirmed() {
  if (!(await track('Publish', () => editor.publish()))) return
  toast.success(
    state.live
      ? (isStorefrontPublished.value ? __('Published to your store') : __('Theme updated. Store still private.'))
      : __('Published. Activate {0} to show it in your store.', [state.theme]),
  )
  saveThemeThumbnail(state.theme).catch((error) => console.error('Theme thumbnail was not saved', error))
}

function discard() {
  dialog.confirm({
    title: __('Discard all unpublished changes?'),
    message: __('The layout goes back to what your store shows now.'),
    theme: 'red',
    confirmLabel: __('Discard'),
    onConfirm: async () => {
      if (await track('Discard', () => editor.discard())) toast.success(__('Changes discarded'))
    },
  })
}

const actions = computed(() => [
  ...(hasChanges.value ? [{ key: 'Discard', label: __('Discard'), variant: 'subtle', onClick: discard }] : []),
  { key: 'Save', label: __('Save draft'), variant: hasUnsavedChanges.value ? 'solid' : 'subtle', onClick: save },
  {
    key: 'Publish',
    label: __('Publish'),
    variant: !hasUnsavedChanges.value && hasUnpublishedChanges.value ? 'solid' : 'subtle',
    onClick: publish,
  },
])

// Layout drafts save themselves on the way out; theme settings have their own Save, so they are
// asked about. A failed save asks too: without the choice the only way out was Discard.
onBeforeRouteLeave(async () => {
  // Theme settings survive a failed page load, so they are asked about before the load-error exit.
  if (
    themeSettingsDirty.value &&
    !(await confirmLeave(
      __('Discard unsaved theme settings?'),
      __('The theme settings you have not saved are lost.'),
    ))
  ) {
    return false
  }
  if (state.loadError) return true
  if (await saveIfChanged()) return true
  return confirmLeave(
    __('Leave without saving?'),
    __('Your layout changes could not be saved. Leaving now loses them.'),
  )
})

useEventListener(window, 'beforeunload', (event) => {
  if (hasUnsavedChanges.value || themeSettingsDirty.value) event.preventDefault()
})

async function retryLoad() {
  if (busy.value) return
  await editor.load()
}
</script>

<template>
  <div class="relative flex h-screen flex-col bg-surface-base" data-theme-layout-editor>
    <header
      class="flex shrink-0 flex-wrap items-center gap-2 border-b border-outline-gray-2 px-3 py-2"
      :class="{ 'me-80': themeSettingsOpen && isWide }"
    >
      <!-- The status badge only lands with the theme, so the title must not size the row. Below lg it shares a
           row with Save and Publish: sized to its content it outgrew the row and wrapped the buttons onto a
           line of their own, dropping the editor 34px. From lg the page picker sits centred between title and
           actions: it slid 38px as the badge widened the title. Title and actions now split the space evenly
           on a zero basis, so the title truncates instead and the picker holds its place. -->
      <div class="flex min-w-0 flex-1 basis-0 items-center gap-2">
        <Breadcrumbs class="min-w-0" :items="breadcrumbs" />
        <template v-if="state.loaded && !state.loadError">
          <Badge v-if="hasUnsavedChanges" :label="__('Editing')" theme="orange" variant="subtle" />
          <Badge v-else-if="hasUnpublishedChanges" :label="__('Draft saved')" theme="orange" variant="subtle" />
          <Badge v-else :label="state.live && isStorefrontPublished ? __('Published') : __('Saved')" theme="gray" variant="subtle" />
          <Badge v-if="!isStorefrontPublished" :label="__('Store private')" theme="gray" variant="subtle" />
          <Badge v-if="!state.live" :label="__('Not live')" theme="gray" variant="subtle" />
        </template>
      </div>

      <div class="order-last flex w-full flex-wrap items-center gap-2 lg:order-none lg:mx-auto lg:w-auto">
        <!-- Shut while a load or save runs: a second pick would race the first one's save. -->
        <Dropdown :options="pageOptions" :disabled="busy">
          <Button
            icon-left="lucide-file"
            icon-right="lucide-chevron-down"
            :label="pageLabel(state.page)"
            :disabled="busy"
          />
        </Dropdown>
        <PreviewEntryPicker v-if="state.loaded && state.hasPreviewEntries" :editor="editor" />
      </div>

      <div class="ms-auto flex items-center gap-2 lg:ms-0 lg:flex-1 lg:basis-0 lg:justify-end">
        <Button
          v-for="action in actions"
          :key="action.key"
          :variant="action.variant"
          :label="action.label"
          :disabled="busy && pendingAction !== action.key"
          :loading="pendingAction === action.key"
          @click="action.onClick"
        />
      </div>
    </header>

    <EmptyState
      v-if="state.loadError"
      class="mt-16"
      icon="lucide-triangle-alert"
      :title="__('Could not open this theme')"
      :description="errorMessage(state.loadError)"
    >
      <Button :label="__('Try again')" :loading="busy" @click="retryLoad" />
    </EmptyState>

    <template v-else>
      <div v-if="!isWide" class="flex shrink-0 items-center gap-2 border-b border-outline-gray-2 px-3 py-2">
        <TabButtons v-model="panel" class="min-w-0 flex-1" :options="panels" :aria-label="__('Panel')" />
        <PreviewOptions :state="state" :devices="false" />
      </div>

      <DefineTreePanel>
        <div v-if="!state.loaded" class="flex flex-col gap-2 p-2" aria-hidden="true">
          <Skeleton v-for="row in 8" :key="row" class="h-6 w-full rounded-4" />
        </div>
        <LayoutSectionPicker
          v-else-if="pickingGroup"
          :schemas="state.schemas"
          :group="pickingGroup"
          @pick="pickSection"
          @back="pickingGroup = null"
        />
        <LayoutSectionTree v-else :editor="editor" @add-section="pickingGroup = $event" />
      </DefineTreePanel>

      <div v-if="isWide" class="flex min-h-0 flex-1">
        <SplitterGroup direction="horizontal" class="min-w-0 flex-1">
          <SplitterPanel
            id="theme-editor-tree"
            ref="treePanel"
            :order="1"
            size-unit="px"
            :default-size="treeWidth"
            :min-size="220"
            :max-size="440"
            :collapsible="Boolean(maximised)"
            :collapsed-size="0"
            class="flex flex-col"
            data-editor-panel="tree"
            @resize="treePanel && !maximised && (treeWidth = Math.round(treePanel.getSize()))"
          >
            <div class="min-h-0 flex-1 overflow-y-auto p-2">
              <TreePanel />
            </div>
            <div class="shrink-0 border-t border-outline-gray-2 p-2">
              <Button
                class="w-full !justify-start"
                :variant="themeSettingsOpen ? 'subtle' : 'ghost'"
                icon-left="lucide-settings"
                :label="__('Theme settings')"
                :aria-pressed="themeSettingsOpen"
                data-theme-settings-toggle
                @click="toggleThemeSettings"
              />
            </div>
          </SplitterPanel>
          <SplitterResizeHandle
            class="relative z-10 w-0 border-s border-outline-gray-2 transition-colors after:absolute after:inset-y-0 after:-start-1 after:-end-1 after:content-[''] data-[state=drag]:border-outline-gray-4 data-[state=hover]:border-outline-gray-4"
            data-editor-handle="tree"
          />
          <SplitterPanel id="theme-editor-preview" :order="2" class="min-w-0">
            <LayoutPreviewCanvas :editor="editor" :maximised="Boolean(maximised)" @toggle-maximise="toggleMaximise" />
          </SplitterPanel>
        </SplitterGroup>
        <aside
          v-show="settingsOpen && hasSettings"
          id="theme-editor-settings"
          class="w-80 shrink-0 border-s border-outline-gray-2"
          data-editor-panel="settings"
        >
          <LayoutSettingsPanel v-if="state.loaded && state.selection" :editor="editor" />
        </aside>
      </div>

      <div v-else class="flex min-h-0 flex-1">
        <aside v-show="panel === 'tree'" class="flex w-full min-w-0 flex-col">
          <div class="min-h-0 flex-1 overflow-y-auto p-2">
            <TreePanel />
          </div>
          <div class="shrink-0 border-t border-outline-gray-2 p-2">
            <Button
              class="w-full !justify-start"
              variant="ghost"
              icon-left="lucide-settings"
              :label="__('Theme settings')"
              data-theme-settings-toggle
              @click="toggleThemeSettings"
            />
          </div>
        </aside>

        <main v-show="panel === 'preview'" class="min-w-0 flex-1 bg-surface-gray-2 p-4">
          <div class="h-full overflow-hidden rounded-5 border border-outline-gray-2 bg-surface-base shadow-sm">
            <LayoutPreviewFrame :editor="editor" />
          </div>
        </main>

        <aside v-show="panel === 'settings'" class="w-full min-w-0">
          <template v-if="state.loaded">
            <ThemeSettingsPanel
              v-if="themeSettingsOpen"
              :editor="editor"
              @close="leaveThemeSettings()"
              @dirty="themeSettingsDirty = $event"
            />
            <LayoutSettingsPanel v-else :editor="editor" />
          </template>
        </aside>
      </div>
    </template>

    <aside
      v-if="isWide && state.loaded && themeSettingsMounted"
      class="absolute inset-y-0 end-0 z-20 overflow-hidden border-s border-outline-gray-2 bg-surface-base"
      :class="themeSettingsOpen ? 'panel-enter w-80' : 'w-0'"
    >
      <ThemeSettingsPanel
        class="absolute inset-y-0 end-0 w-80"
        :editor="editor"
        @close="leaveThemeSettings()"
        @dirty="themeSettingsDirty = $event"
      />
    </aside>
  </div>
</template>

<style scoped>
@media (prefers-reduced-motion: no-preference) {
  .panel-enter {
    animation: reveal-panel 180ms cubic-bezier(0.2, 0, 0, 1);
  }
  @keyframes reveal-panel {
    from { opacity: 0; transform: translateY(6px); }
  }
}
</style>
