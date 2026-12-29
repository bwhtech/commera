import { ref } from 'vue'
import { createAdminCaller } from './adminCaller'
import { __ } from './translation'

export const MENU_TYPES = [
  { label: __('Header'), value: 'Header' },
  { label: __('Footer', null, 'Storefront navigation'), value: 'Footer' },
]

const menus = ref([])
const loaded = ref(false)
const loading = ref(false)
const loadError = ref(null)
let loadVersion = 0

const { attempt } = createAdminCaller('menus.')

// Shared, so a rename or a type change in the menu's settings shows in the list beside it.
async function loadMenus() {
  const version = ++loadVersion
  loading.value = true
  const { data, error } = await attempt('get_menus', {}, { quiet: true })
  if (version !== loadVersion) return
  loadError.value = error
  loaded.value = true
  loading.value = false
  if (data) menus.value = data
}

export function useMenuList() {
  return { menus, loaded, loading, loadError, loadMenus }
}
