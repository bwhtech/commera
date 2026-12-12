<script setup>
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { Badge, Button, FormControl, Tooltip, dialog, toast } from 'frappe-ui'
import { useRouter } from 'vue-router'
import { useAdminAction, trySubmit } from '../../data/api'
import { useNavMenu } from '../../data/navMenu'
import { useSettingsAutosave } from '../../data/useSettingsAutosave'
import { askConfirm } from '../../utils/confirmDialog'
import { __ } from '../../data/translation'

const emit = defineEmits(['close'])

const { menuName, menuTitle, menuType, menuLive, settingsOpen, settingsSaveState, load, call } = useNavMenu()
const renameAction = useAdminAction('menus.rename_menu')
const typeAction = useAdminAction('menus.set_menu_type')
const deleteAction = useAdminAction('menus.delete_menu')
const router = useRouter()

const MENU_TYPES = [
  { label: __('Header'), value: 'Header' },
  { label: __('Footer', null, 'Storefront navigation'), value: 'Footer' },
]

const titleError = ref('')
const type = ref('')
let savedTimer = null

const autosave = useSettingsAutosave(
  {
    submit: async ({ title }) => {
      settingsSaveState.value = 'saving'
      try {
        const res = await renameAction.submit({ name: menuName.value, title })
        await load()
        markSaved()
        return { title: res?.title ?? title }
      } catch (err) {
        settingsSaveState.value = 'idle'
        throw err
      }
    },
  },
  { preserveEdits: true },
)

function markSaved() {
  settingsSaveState.value = 'saved'
  clearTimeout(savedTimer)
  savedTimer = setTimeout(() => {
    settingsSaveState.value = 'idle'
  }, 2000)
}

onBeforeUnmount(() => {
  clearTimeout(savedTimer)
  settingsSaveState.value = 'idle'
})

watch(
  [menuTitle, menuType],
  () => {
    autosave.adopt({ title: menuTitle.value })
    type.value = menuType.value
    titleError.value = ''
  },
  { immediate: true },
)

const isFooter = computed(() => menuType.value === 'Footer')
const isSaving = computed(() => settingsSaveState.value === 'saving' || typeAction.loading)

function onTitleInput(value) {
  autosave.set('title', value)
  if (titleError.value && String(value ?? '').trim()) titleError.value = ''
}

async function saveTitle() {
  const next = String(autosave.values.value.title ?? '').trim()
  if (!next) {
    titleError.value = __('Name is required.')
    return
  }
  titleError.value = ''
  await autosave.commit('title', next, __('Name'))
}

async function onTypeChange(nextType) {
  if (!nextType || nextType === menuType.value) return
  type.value = nextType

  const preview = await call('get_type_change_preview', { name: menuName.value, menu_type: nextType })
  if (!preview) {
    type.value = menuType.value
    return
  }

  const typeName = MENU_TYPES.find((option) => option.value === nextType).label
  if (preview.entries_to_move) {
    const confirmed = await askConfirm({
      title: __('Switch to a {0} menu?', [typeName.toLowerCase()]),
      message:
        preview.entries_to_move === 1
          ? __('{0} menus hold {1} levels. 1 deeper entry moves up a level.', [typeName, preview.max_depth])
          : __('{0} menus hold {1} levels. {2} deeper entries move up a level.', [
              typeName,
              preview.max_depth,
              preview.entries_to_move,
            ]),
      confirmLabel: __('Move and switch'),
      cancelLabel: __('Cancel'),
    })
    if (!confirmed) {
      type.value = menuType.value
      return
    }
  }

  settingsSaveState.value = 'saving'
  const ok = await trySubmit(typeAction, {
    name: menuName.value,
    menu_type: nextType,
    move_entries_up: preview.entries_to_move ? 1 : 0,
  })
  if (!ok) {
    settingsSaveState.value = 'idle'
    type.value = menuType.value
    return
  }
  await load()
  markSaved()
  toast.success(__('Menu type updated'))
}

function deleteMenu() {
  dialog.danger({
    title: __('Delete "{0}"?', [menuTitle.value]),
    message: __('The menu and every entry in it are removed. Products and pages are not deleted.'),
    confirmLabel: __('Delete menu'),
    onConfirm: async () => {
      if (!(await trySubmit(deleteAction, { name: menuName.value }))) return
      settingsOpen.value = false
      toast.success(__('Menu deleted'))
      router.replace({ name: 'StorefrontNavigation' })
    },
  })
}
</script>

<template>
  <div class="flex flex-1 flex-col lg:min-h-0">
    <div class="hidden h-14 shrink-0 items-center justify-between gap-2 border-b border-outline-gray-1 px-5 lg:flex">
      <div class="flex min-w-0 flex-1 items-center gap-2">
        <h2 class="truncate text-base-semibold text-ink-gray-9">{{ __('Menu settings') }}</h2>
        <span v-if="isSaving" class="text-xs text-ink-gray-6">{{ __('Saving…') }}</span>
        <span v-else-if="settingsSaveState === 'saved'" class="text-xs text-ink-gray-6">{{ __('Saved') }}</span>
      </div>
      <Button
        variant="ghost"
        icon="lucide-x"
        class="shrink-0"
        :aria-label="__('Close')"
        @click="emit('close')"
      />
    </div>

    <div
      v-scroll-fade
      class="flex-1 space-y-5 overflow-y-auto px-4 pb-[max(2rem,env(safe-area-inset-bottom))] pt-5 sm:px-5 lg:min-h-0"
    >
      <div class="space-y-4">
        <FormControl
          :model-value="autosave.values.value.title"
          type="text"
          :label="__('Name')"
          :error="titleError"
          required
          @update:model-value="onTitleInput"
          @blur="saveTitle"
          @keydown.enter.prevent="saveTitle"
        />

        <FormControl
          :model-value="type"
          type="select"
          :label="__('Type')"
          :options="MENU_TYPES"
          :disabled="menuLive || typeAction.loading"
          @update:model-value="onTypeChange"
        />
      </div>

      <div class="space-y-2.5 border-t border-outline-gray-1 pt-5">
        <p class="text-xs font-medium text-ink-gray-6">{{ __('On your store') }}</p>
        <div class="flex flex-wrap items-center justify-between gap-2">
          <Badge
            v-if="menuLive"
            variant="subtle"
            theme="green"
            :label="isFooter ? __('Shown in footer') : __('Shown in header')"
          />
          <Badge v-else variant="subtle" theme="gray" :label="__('Not shown yet')" />
          <router-link
            :to="{ name: 'StorefrontTheme' }"
            class="inline-flex items-center gap-0.5 text-sm font-medium text-ink-gray-8 hover:text-ink-gray-9"
          >
            {{ __('Change in Theme') }}
            <span class="lucide-chevron-right size-3.5 text-ink-gray-5 rtl:rotate-180" aria-hidden="true" />
          </router-link>
        </div>
        <p v-if="menuLive" class="text-p-sm text-ink-gray-6">
          {{ __('Live menus cannot change type or be deleted. Pick another menu in Theme first.') }}
        </p>
      </div>

      <div class="space-y-3 border-t border-outline-gray-1 pt-5">
        <div class="space-y-1">
          <p class="text-xs font-medium text-ink-gray-6">{{ __('Delete menu') }}</p>
          <p class="text-p-sm text-ink-gray-6">
            {{ __('Removes this menu and every entry in it. Products and pages are not deleted.') }}
          </p>
        </div>
        <Tooltip :text="menuLive ? __('Pick another menu in Theme first.') : ''">
          <span class="inline-flex">
            <Button
              variant="ghost"
              theme="red"
              icon-left="lucide-trash-2"
              class="-ms-2 max-sm:h-10"
              :label="__('Delete')"
              :disabled="menuLive"
              :loading="deleteAction.loading"
              @click="deleteMenu"
            />
          </span>
        </Tooltip>
      </div>
    </div>
  </div>
</template>
