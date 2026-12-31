<script setup>
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { createReusableTemplate, useLocalStorage } from '@vueuse/core'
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
import { SECTION_GROUPS, createLayoutEditor, inPageOrder, pageLabel, saveThemeThumbnail } from '../../data/themeLayout'
import { errorMessage } from '../../data/errors'
import { isStorefrontPublished } from '../../data/storefront'
import { previewTheme, viewLiveTheme } from '../../data/themePreview'
import { __ } from '../../data/translation'
import { rememberPreviewEntry } from '../../ia/previewEntry'
import { confirmLeave } from '../../utils/confirmLeave'
import { useUnsavedGuard } from '../../utils/useUnsavedGuard'

const PANELS = [
  { label: __('Sections'), value: 'tree' },
  { label: __('Preview'), value: 'preview' },
  { label: __('Settings'), value: 'settings' },
]

const route = useRoute()

const editor = createLayoutEditor(String(route.params.theme))
const {
  state,
  hasUnsavedChanges,
  hasUnpublishedChanges,
  hasDraftToPublish,
  publishScope,
  discardScope,
  isSwitchingPage,
  busy,
  saveIfChanged,
  switchPage,
} = editor

const pickingGroup = ref(null)

const isWide = usePageQuery('(min-width: 1200px)')
// Three buttons leave no room for the theme's name on a phone, so Discard moves to the page picker's row.
const isPhone = usePageQuery('(max-width: 639px)')
const panel = ref('tree')

const [DefineTreePanel, TreePanel] = createReusableTemplate()
const [DefineSaveState, SaveState] = createReusableTemplate()
const [DefineStoreState, StoreState] = createReusableTemplate()

// Bar widths of a typical page: a group heading, then its sections.
const SKELETON_GROUPS = [
  ['w-20', 'w-32', 'w-16'],
  ['w-20', 'w-44', 'w-32', 'w-28', 'w-40'],
  ['w-20', 'w-24', 'w-16'],
]

const treePanel = ref(null)
const treeWidth = useLocalStorage('commera-theme-editor-panels', 288)
const settingsOpen = ref(true)
const maximised = ref(null)
const pendingAction = ref(null)

const themeSettingsOpen = ref(false)
const themeSettingsDirty = ref(false)
const themeSettingsPanel = ref(null)
let selectionBeforeThemeSettings = null

const hasSettings = computed(() => Boolean(state.selection) || themeSettingsOpen.value)
const panels = computed(() => PANELS.filter((option) => option.value !== 'settings' || hasSettings.value))

watch(hasSettings, (shown) => {
  if (!shown && panel.value === 'settings') panel.value = 'tree'
})

// Focuses the first shown match, trying the selectors in the order given.
const focusSoon = (...selectors) =>
  nextTick(() =>
    selectors
      .flatMap((selector) => [...document.querySelectorAll(selector)])
      .find((element) => element.checkVisibility())
      ?.focus(),
  )

const isFocusIn = (selector) => Boolean(document.activeElement?.closest(selector))

function showSettingsSlot() {
  if (isWide.value) {
    if (!maximised.value) settingsOpen.value = true
    return
  }
  panel.value = 'settings'
  focusSoon('[data-settings-panel] h2')
}

function closeThemeSettings(then) {
  const returnsFocus = !then && isFocusIn('[data-theme-settings-panel]')
  themeSettingsOpen.value = false
  // After the change above: nextTick waits only for an update that is already queued.
  if (returnsFocus) focusSoon('[data-theme-settings-toggle]')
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
  if (!isWide.value) {
    panel.value = 'settings'
    focusSoon('[data-theme-settings-panel] h2')
  }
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
  (selection, previous) => {
    if (!selection) {
      // Closing or removing a section takes the focused button with it: go back to the section's row.
      if (previous?.section && isFocusIn('[data-settings-panel]')) {
        focusSoon(
          `li:has(> [data-slot="row"] [data-tree-node="section:${previous.group}:${previous.section}"])`,
          '[data-section-tree] li[tabindex="0"]',
        )
      }
      return
    }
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
  inPageOrder(state.pages)
    .filter((page) => !SECTION_GROUPS.includes(page))
    .map((page) => ({
      label: pageLabel(page),
      icon: page === state.page ? 'lucide-check' : 'lucide-file',
      onClick: () => switchPage(page),
    })),
)

// The picked section goes to the group the list was opened for, so another page closes the list.
watch(() => state.requestedPage, () => (pickingGroup.value = null))

function closePicker() {
  const group = pickingGroup.value
  pickingGroup.value = null
  focusSoon(`[data-add-section="${group}"]`)
}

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

const publishEffect = computed(() => {
  if (!state.live) {
    return isStorefrontPublished.value
      ? __('Shoppers see {0} straight away.', [state.theme])
      : __('{0} becomes your current theme while your store stays private.', [state.theme])
  }
  if (!isStorefrontPublished.value) {
    return __('This updates the layout. Your store stays private, and drafts on other pages stay unpublished.')
  }
  return publishScope.value.shared
    ? __(
        'Shoppers see this updated layout straight away. Drafts on other pages stay unpublished. Header and footer changes apply across every page.',
      )
    : __('Shoppers see this updated layout straight away. Drafts on other pages stay unpublished.')
})

function publish() {
  if (hasUnsavedChanges.value || themeSettingsDirty.value) return askAboutUnsavedChanges()
  if (state.live && !hasChanges.value) return toast.info(__('Already published'))
  if (!state.live) {
    dialog.confirm({
      title: __('Publish {0}?', [state.theme]),
      message: publishEffect.value,
      confirmLabel: __('Publish theme'),
      onConfirm: () => publishConfirmed(),
    })
    return
  }
  const currentPageLabel = pageLabel(state.page)
  const { page, shared } = publishScope.value
  const title = shared
    ? page
      ? __('Publish {0} and shared sections?', [currentPageLabel])
      : __('Publish shared header and footer?')
    : __('Publish {0}?', [currentPageLabel])
  dialog.confirm({
    title,
    message: publishEffect.value,
    confirmLabel: shared ? __('Publish layout') : __('Publish page'),
    onConfirm: () => publishConfirmed(),
  })
}

function askAboutUnsavedChanges() {
  const canLeaveOut = !state.live || hasDraftToPublish.value
  const question = canLeaveOut
    ? __('Do you want to publish them too?')
    : __('Do you want to save and publish them?')
  dialog.confirm({
    title: __('You have unsaved changes'),
    message: `${question} ${publishEffect.value}`,
    actions: [
      ...(isPhone.value && canLeaveOut ? [] : [{ label: __('Cancel'), variant: 'outline' }]),
      ...(canLeaveOut
        ? [
            {
              label: __('Publish without them'),
              variant: 'outline',
              onClick: () => publishConfirmed({ includeUnsaved: false }),
            },
          ]
        : []),
      { label: __('Save and publish'), variant: 'solid', onClick: () => publishConfirmed() },
    ],
  })
}

async function publishConfirmed({ includeUnsaved = true } = {}) {
  const wasLive = state.live
  const published = await track('Publish', async () => {
    if (includeUnsaved && themeSettingsDirty.value && !(await themeSettingsPanel.value.save())) return false
    return wasLive ? editor.publish({ includeUnsaved }) : editor.makeLive({ includeUnsaved })
  })
  if (!published) return
  if (wasLive) {
    toast.success(isStorefrontPublished.value ? __('Published to your store') : __('Theme updated. Store still private.'))
  } else {
    toast.success(
      isStorefrontPublished.value
        ? __('{0} is now the live theme', [state.theme])
        : __('{0} is now the current theme', [state.theme]),
      { action: { label: __('View on store'), onClick: viewLiveTheme } },
    )
  }
  saveThemeThumbnail(state.theme).catch((error) => console.error('Theme thumbnail was not saved', error))
}

function viewOnStore() {
  if (state.live) return viewLiveTheme()
  return previewTheme(state.theme, saveIfChanged)
}

function discard() {
  const currentPageLabel = pageLabel(state.page)
  const { page, shared } = discardScope.value
  const title = shared
    ? page
      ? __('Discard changes to {0} and shared sections?', [currentPageLabel])
      : __('Discard shared header and footer changes?')
    : __('Discard changes to {0}?', [currentPageLabel])
  dialog.confirm({
    title,
    message:
      state.live && isStorefrontPublished.value
        ? __('Reverts this layout to what is live on your store. Drafts on other pages are kept.')
        : __("Reverts this layout to this theme's last published version. Drafts on other pages are kept."),
    theme: 'red',
    confirmLabel: __('Discard changes'),
    onConfirm: async () => {
      if (await track('Discard', () => editor.discard())) toast.success(__('Changes discarded'))
    },
  })
}

const actions = computed(() => [
  ...(hasChanges.value && !isPhone.value
    ? [{ key: 'Discard', label: __('Discard'), variant: 'subtle', onClick: discard }]
    : []),
  { key: 'Save', label: __('Save draft'), variant: state.live && hasUnsavedChanges.value ? 'solid' : 'subtle', onClick: save },
  {
    key: 'Publish',
    label: __('Publish'),
    variant: !state.live || (!hasUnsavedChanges.value && hasUnpublishedChanges.value) ? 'solid' : 'subtle',
    disabled: !state.loaded,
    onClick: publish,
  },
])

// Layout drafts auto-save on leave; theme settings ask first, and a failed layout save asks too.
// Another theme counts as leaving; a page or preview change in the query does not.
useUnsavedGuard({
  dirty: () => hasUnsavedChanges.value || themeSettingsDirty.value,
  skipUpdate: (to, from) => to.params.theme === from.params.theme,
  onLeave: async () => {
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
  },
})

async function retryLoad() {
  if (busy.value) return
  await editor.load(state.requestedPage)
}
</script>

<template>
  <div class="theme-editor flex h-dvh flex-col bg-surface-base" data-theme-layout-editor>
    <DefineSaveState>
      <template v-if="state.loaded && !state.loadError">
        <Badge v-if="hasUnsavedChanges" :label="isPhone ? __('Unsaved') : __('Unsaved changes')" theme="amber" variant="subtle" />
        <Badge v-else-if="hasUnpublishedChanges" :label="__('Draft saved')" theme="amber" variant="subtle" />
        <Badge v-else :label="state.live && isStorefrontPublished ? __('Published') : __('Saved')" theme="gray" variant="subtle" />
      </template>
    </DefineSaveState>

    <DefineStoreState>
      <template v-if="state.loaded && !state.loadError">
        <Badge v-if="!isStorefrontPublished" :label="__('Store private')" theme="gray" variant="subtle" />
        <Badge v-if="!state.live" :label="__('Not live')" theme="gray" variant="subtle" />
        <Badge v-else-if="isStorefrontPublished" :label="__('Live')" theme="green" variant="subtle" />
        <Button
          variant="ghost"
          icon="lucide-external-link"
          :label="state.live ? __('View on store') : __('Preview on store')"
          :tooltip="state.live ? __('View on store') : __('Preview on store')"
          :disabled="busy"
          @click="viewOnStore"
        />
      </template>
    </DefineStoreState>

    <header class="touch-bar flex shrink-0 flex-wrap items-center gap-2 border-b border-outline-gray-2 px-3 py-2">
      <!-- Split header space on basis-0 so late-arriving status badges truncate the title instead of shifting the picker. -->
      <div class="flex min-w-0 flex-1 basis-0 items-center gap-2">
        <template v-if="isWide">
          <Breadcrumbs class="min-w-0" :items="breadcrumbs" />
          <SaveState />
          <StoreState />
        </template>
        <template v-else>
          <Button
            variant="ghost"
            icon="lucide-arrow-left rtl:-scale-x-100"
            :aria-label="__('Back to themes')"
            :route="{ name: 'StorefrontTheme' }"
          />
          <h1 class="min-w-0 truncate text-base font-medium text-ink-gray-9 sm:text-lg-medium">{{ state.theme }}</h1>
        </template>
      </div>

      <div class="order-last flex w-full min-w-0 items-center gap-2 lg:order-none lg:mx-auto lg:w-auto">
        <!-- Shut while a load or save runs: a second pick would race the first one's save. -->
        <Dropdown :options="pageOptions" :disabled="busy || !state.pages.length">
          <Button
            icon-left="lucide-file"
            icon-right="lucide-chevron-down"
            :label="pageLabel(state.loadError ? state.requestedPage : state.page)"
            :disabled="busy || !state.pages.length"
          />
        </Dropdown>
        <PreviewEntryPicker v-if="state.loaded && !state.loadError && state.hasPreviewEntries" :editor="editor" />
        <div v-if="!isWide" class="ms-auto flex shrink-0 items-center gap-2">
          <StoreState />
          <Button
            v-if="isPhone && hasChanges && !state.loadError"
            icon="lucide-undo-2"
            :label="__('Discard')"
            :disabled="busy"
            @click="discard"
          />
        </div>
      </div>

      <div class="ms-auto flex items-center justify-end gap-2 lg:ms-0 lg:flex-1 lg:basis-0">
        <Button
          v-for="action in state.loadError ? [] : actions"
          :key="action.key"
          :variant="action.variant"
          :label="action.label"
          :disabled="action.disabled || (busy && pendingAction !== action.key)"
          :loading="pendingAction === action.key"
          @click="action.onClick"
        />
      </div>
    </header>

    <EmptyState
      v-if="state.loadError"
      class="mt-16"
      icon="lucide-triangle-alert"
      :title="__('Could not load {0}', [pageLabel(state.requestedPage)])"
      :description="errorMessage(state.loadError)"
    >
      <Button class="touch-target" :label="__('Try again')" :loading="busy" @click="retryLoad" />
    </EmptyState>

    <template v-else>
      <div v-if="!isWide" class="touch-bar flex shrink-0 items-center gap-2 border-b border-outline-gray-2 px-3 py-2">
        <TabButtons v-model="panel" class="min-w-0 flex-1" :options="panels" :aria-label="__('Panel')" />
        <SaveState />
        <PreviewOptions v-if="panel === 'preview'" :state="state" />
      </div>

      <DefineTreePanel>
        <!-- Same rows, gaps and label column as the tree it stands in for. -->
        <div v-if="!state.loaded" class="flex flex-col gap-3" role="status" :aria-label="__('Loading sections')">
          <div v-for="(widths, group) in SKELETON_GROUPS" :key="group">
            <div v-for="(width, row) in widths" :key="row" class="flex h-8 items-center ps-8 [@media(pointer:coarse)]:h-11">
              <Skeleton class="rounded-4" :class="[width, row ? 'h-3.5' : 'h-3']" />
            </div>
          </div>
        </div>
        <LayoutSectionPicker
          v-else-if="pickingGroup"
          :schemas="state.schemas"
          :group="pickingGroup"
          @pick="pickSection"
          @back="closePicker"
        />
        <LayoutSectionTree
          v-else
          class="transition-opacity duration-150"
          :class="{ 'opacity-60 delay-150': isSwitchingPage }"
          :inert="isSwitchingPage"
          :editor="editor"
          @add-section="pickingGroup = $event"
        />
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
                :disabled="!state.loaded"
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
          class="panel-enter w-80 shrink-0 border-s border-outline-gray-2"
          data-editor-panel="settings"
        >
          <ThemeSettingsPanel
            v-if="themeSettingsOpen"
            ref="themeSettingsPanel"
            :editor="editor"
            @close="leaveThemeSettings()"
            @dirty="themeSettingsDirty = $event"
          />
          <LayoutSettingsPanel v-else-if="state.loaded && state.selection" :editor="editor" :inert="isSwitchingPage" />
        </aside>
      </div>

      <div v-else class="flex min-h-0 flex-1">
        <aside v-show="panel === 'tree'" class="mx-auto flex w-full min-w-0 max-w-xl flex-col">
          <div class="min-h-0 flex-1 overflow-y-auto p-2">
            <TreePanel />
          </div>
          <div class="touch-bar shrink-0 border-t border-outline-gray-2 p-2">
            <Button
              class="w-full !justify-start"
              variant="ghost"
              icon-left="lucide-settings"
              :label="__('Theme settings')"
              :disabled="!state.loaded"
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

        <aside v-show="panel === 'settings'" class="mx-auto w-full min-w-0 max-w-xl">
          <template v-if="state.loaded">
            <ThemeSettingsPanel
              v-if="themeSettingsOpen"
              ref="themeSettingsPanel"
              :editor="editor"
              @close="leaveThemeSettings()"
              @dirty="themeSettingsDirty = $event"
            />
            <LayoutSettingsPanel v-else :editor="editor" :inert="isSwitchingPage" />
          </template>
        </aside>
      </div>
    </template>
  </div>
</template>

<style scoped>
@media (pointer: coarse) {
  .theme-editor :deep(.touch-bar button) {
    min-width: 40px;
    min-height: 40px;
  }
  .theme-editor :deep([data-slot='tab-button']) {
    display: flex;
    align-items: center;
    justify-content: center;
  }
  .theme-editor :deep([data-editor-field] :is(input, button:not([role='switch']))) {
    min-height: 40px;
  }
  /* Menus open in the body, outside this page's element. */
  :global(body:has(.theme-editor) [role='menuitem']) {
    min-height: 40px;
  }
}
@media (prefers-reduced-motion: no-preference) {
  .panel-enter {
    animation: reveal-panel 150ms cubic-bezier(0.2, 0, 0, 1);
  }
  @keyframes reveal-panel {
    from { opacity: 0; }
  }
}
</style>
