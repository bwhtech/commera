<script setup>
import { computed, ref, watch } from 'vue'
import { Button, FormControl, TabButtons, dialog, toast } from 'frappe-ui'
import { useRouter } from 'vue-router'
import { useAdminAction, trySubmit } from '../../data/api'
import { useNavMenu } from '../../data/navMenu'
import { askConfirm } from '../../utils/confirmDialog'
import { __ } from '../../data/translation'

const { menuName, menuTitle, menuType, menuLive, settingsOpen, load, call } = useNavMenu()
const renameAction = useAdminAction('menus.rename_menu')
const typeAction = useAdminAction('menus.set_menu_type')
const deleteAction = useAdminAction('menus.delete_menu')
const router = useRouter()

const MENU_TYPES = [
  { label: __('Header'), value: 'Header' },
  { label: __('Footer', null, 'Storefront navigation'), value: 'Footer' },
]

const title = ref('')
const type = ref('')
watch(
  [menuTitle, menuType],
  () => {
    title.value = menuTitle.value
    type.value = menuType.value
  },
  { immediate: true },
)

const typeLabel = computed(() => MENU_TYPES.find((option) => option.value === menuType.value)?.label ?? '')
const dirty = computed(() => title.value.trim() !== menuTitle.value || type.value !== menuType.value)
const saving = computed(() => renameAction.loading || typeAction.loading)

async function switchType() {
  const preview = await call('get_type_change_preview', { name: menuName.value, menu_type: type.value })
  if (!preview) return false
  const typeName = MENU_TYPES.find((option) => option.value === type.value).label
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
    if (!confirmed) return false
  }
  return trySubmit(typeAction, {
    name: menuName.value,
    menu_type: type.value,
    move_entries_up: preview.entries_to_move ? 1 : 0,
  })
}

async function save() {
  if (title.value.trim() !== menuTitle.value) {
    if (!(await trySubmit(renameAction, { name: menuName.value, title: title.value }))) return
  }
  if (type.value !== menuType.value && !(await switchType())) {
    type.value = menuType.value
    await load()
    return
  }
  await load()
  toast.success(__('Menu saved'))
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
  <div class="flex min-h-0 flex-1 flex-col">
    <div class="flex min-h-12 items-center justify-between border-b border-outline-gray-1 px-5">
      <span class="truncate text-base font-medium text-ink-gray-8">{{ __('Menu settings') }}</span>
      <div class="flex shrink-0 items-center gap-1">
        <Button variant="ghost" theme="red" icon-left="lucide-trash-2" :label="__('Delete')" @click="deleteMenu" />
        <Button variant="ghost" icon="lucide-x" :aria-label="__('Close')" @click="settingsOpen = false" />
      </div>
    </div>

    <div v-scroll-fade class="min-h-0 flex-1 space-y-5 overflow-y-auto px-5 pb-8 pt-5">
      <FormControl v-model="title" type="text" :label="__('Name')" required />
      <div class="space-y-1.5">
        <p class="text-xs text-ink-gray-5">{{ __('Type') }}</p>
        <TabButtons v-model="type" :options="MENU_TYPES" />
      </div>
      <div class="space-y-1.5">
        <p class="text-xs text-ink-gray-5">{{ __('On your store') }}</p>
        <p class="text-p-sm text-ink-gray-8">
          {{ menuLive ? __('Shown in the {0}', [typeLabel.toLowerCase()]) : __('Not shown yet') }}
        </p>
        <p class="text-p-sm text-ink-gray-5">
          {{ __('Pick the header and footer menus in') }}
          <router-link :to="{ name: 'StorefrontTheme' }" class="text-ink-gray-8 underline underline-offset-2">
            {{ __('Theme') }}
          </router-link>
        </p>
      </div>
    </div>

    <div class="flex justify-end border-t border-outline-gray-1 px-5 py-3">
      <Button variant="solid" theme="gray" :label="__('Save')" :disabled="!dirty" :loading="saving" @click="save" />
    </div>
  </div>
</template>
