<script setup>
import { computed, ref } from 'vue'
import { Button, Dropdown, FormControl, dialog, toast } from 'frappe-ui'
import { useRouter } from 'vue-router'
import AppPageHeader from '../../components/AppPageHeader.vue'
import PageBody from '../../components/PageBody.vue'
import NavigationEditor from '../../components/storefront/NavigationEditor.vue'
import { useAdminAction, trySubmit } from '../../data/api'
import { useNavMenu } from '../../data/navMenu'
import { askConfirm } from '../../utils/confirmDialog'
import { __ } from '../../data/translation'

const props = defineProps({
  menu: { type: String, required: true },
})

const router = useRouter()
const { menuName, menuTitle, menuType, load, call } = useNavMenu()
const deleteAction = useAdminAction('menus.delete_menu')
const typeAction = useAdminAction('menus.set_menu_type')

// The store keeps the last menu opened, so its title only counts once it is this menu's.
const title = computed(() => (menuName.value === props.menu && menuTitle.value) || __('Menu'))
const MENU_TYPES = [
  { label: __('Header'), value: 'Header' },
  { label: __('Footer', null, 'Storefront navigation'), value: 'Footer' },
]

// A cancelled or refused change re-renders the select so it shows the menu's real type again.
const typeKey = ref(0)

async function changeType(value) {
  if (!value || value === menuType.value) return
  const changed = await switchType(value)
  if (!changed) typeKey.value += 1
}

async function switchType(value) {
  const preview = await call('get_type_change_preview', { name: props.menu, menu_type: value })
  if (!preview) return false
  const typeName = MENU_TYPES.find((option) => option.value === value).label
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
  const saved = await trySubmit(typeAction, {
    name: props.menu,
    menu_type: value,
    move_entries_up: preview.entries_to_move ? 1 : 0,
  })
  if (!saved) return false
  toast.success(__('Menu type changed'))
  await load(props.menu)
  return true
}

function deleteMenu() {
  dialog.danger({
    title: __('Delete "{0}"?', [title.value]),
    message: __('The menu and every entry in it are removed. Products and pages are not deleted.'),
    confirmLabel: __('Delete menu'),
    onConfirm: async () => {
      if (!(await trySubmit(deleteAction, { name: props.menu }))) return
      toast.success(__('Menu deleted'))
      router.replace({ name: 'StorefrontNavigation' })
    },
  })
}

const actions = computed(() => [
  { label: __('Delete menu'), icon: 'lucide-trash-2', theme: 'red', onClick: deleteMenu },
])
</script>

<template>
  <AppPageHeader
    :title="title"
    back-to="/storefront/menus"
    :breadcrumbs="[{ label: __('Menus'), route: '/storefront/menus' }, { label: title }]"
  >
    <template #actions>
      <FormControl
        v-if="menuName === menu && menuType"
        :key="typeKey"
        type="select"
        class="w-28"
        :aria-label="__('Menu type')"
        :options="MENU_TYPES"
        :model-value="menuType"
        :disabled="typeAction.loading"
        @update:model-value="changeType"
      />
      <Dropdown :options="actions">
        <Button icon="lucide-ellipsis" :aria-label="__('Menu actions')" />
      </Dropdown>
    </template>
  </AppPageHeader>

  <PageBody>
    <NavigationEditor :key="menu" :menu-id="menu" />
  </PageBody>
</template>
