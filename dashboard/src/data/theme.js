import { ref } from 'vue'
import { dialog, toast } from 'frappe-ui'
import { createAdminCaller } from './adminCaller'
import { __ } from './translation'

const INSTALLED_TOAST = 'store-theme-installed'

const themes = ref([])

// A refused read leaves `themes` empty, which reads as "this store has no themes"
// unless the failure is kept.
const loadError = ref(null)

const builderInstalled = ref(false)

const storeThemes = ref([])
const storeError = ref(null)
const storeLoading = ref(false)

// Shared, so an install started in the grid still shows on the theme's own page.
const installingName = ref(null)
const activatingName = ref(null)
const installedName = ref(null)

const { attempt, call, loading } = createAdminCaller('theme.')

async function load() {
  const { data, error } = await attempt('get_editor_data')
  loadError.value = error
  if (!data) return
  themes.value = data.themes ?? []
  builderInstalled.value = Boolean(data.builder_installed)
}

async function activate(theme) {
  const data = await call('activate_theme', { theme })
  if (!data) return false
  themes.value = data.themes ?? []
  return true
}

function confirmSwitch(theme) {
  toast.dismiss(INSTALLED_TOAST)
  const previous = themes.value.find((installedTheme) => installedTheme.live)?.theme_name
  dialog.confirm({
    title: __('Switch to {0}?', [theme.theme_name]),
    message: previous
      ? __('Shoppers see {0} straight away. {1} moves to the theme library and keeps all its changes.', [theme.theme_name, previous])
      : __('Shoppers see {0} straight away.', [theme.theme_name]),
    confirmLabel: __('Switch theme'),
    onConfirm: async () => {
      activatingName.value = theme.name
      try {
        if (await activate(theme.name)) toast.success(__('{0} is now the live theme', [theme.theme_name]))
      } finally {
        activatingName.value = null
      }
    },
  })
}

function confirmDelete(theme) {
  dialog.danger({
    title: __('Delete {0}?', [theme.theme_name]),
    message: __('Changes you made to it will be lost.'),
    confirmLabel: __('Delete theme'),
    onConfirm: async () => {
      const data = await call('delete_theme', { theme: theme.name })
      if (!data) return
      toast.dismiss(INSTALLED_TOAST)
      themes.value = data.themes ?? []
      toast.success(__('{0} deleted', [theme.theme_name]))
      loadStore()
    },
  })
}

async function loadStore() {
  storeLoading.value = true
  const { data, error } = await attempt('get_store_themes', {}, { quiet: true })
  storeThemes.value = data ?? []
  storeError.value = error
  storeLoading.value = false
}

async function installStoreTheme(theme) {
  installingName.value = theme.name
  try {
    const data = await call('install_store_theme', { theme: theme.name })
    if (!data) return false
    themes.value = data.themes ?? []
    storeThemes.value = storeThemes.value.filter((storeTheme) => storeTheme.name !== theme.name)
    const installedTheme = themes.value.find((each) => each.theme_name === theme.theme_name)
    installedName.value = installedTheme.name
    toast.success(__('{0} installed', [theme.theme_name]), {
      id: INSTALLED_TOAST,
      action: { label: __('Switch theme'), onClick: () => confirmSwitch(installedTheme) },
    })
    return true
  } finally {
    installingName.value = null
  }
}

// Both halves, so the dialog can show the refusal under its field.
function createBuilderTheme(themeName) {
  return attempt('create_builder_theme', { theme_name: themeName })
}

export function useTheme() {
  return {
    themes,
    storeThemes,
    storeError,
    storeLoading,
    installingName,
    installedName,
    loadError,
    loading,
    builderInstalled,
    load,
    loadStore,
    activatingName,
    confirmSwitch,
    confirmDelete,
    installStoreTheme,
    createBuilderTheme,
  }
}
