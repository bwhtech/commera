import { computed, ref } from 'vue'
import { dialog, toast } from 'frappe-ui'
import { createAdminCaller } from './adminCaller'
import { isStorefrontPublished } from './storefront'
import { __ } from './translation'

const INSTALLED_TOAST = 'store-theme-installed'
const INSTALL_CHECK_MS = 2000

const themes = ref([])

// A refused read leaves `themes` empty, which reads as "this store has no themes"
// unless the failure is kept.
const loadError = ref(null)

const builderInstalled = ref(false)

const storeCatalog = ref([])
const storeThemes = computed(() => storeCatalog.value.filter((theme) => !theme.installed_theme))
const storeError = ref(null)
const storeLoading = ref(false)

// Shared, so an install started in the grid still shows on the theme's own page.
const startedInstall = ref(null)
const installingName = computed(
  () => startedInstall.value ?? storeCatalog.value.find((theme) => theme.installing)?.name ?? null,
)
const activatingName = ref(null)
const installedName = ref(null)

const { attempt, call, loading } = createAdminCaller('theme.')
const layoutCaller = createAdminCaller('theme_layout.')

function shareRequest(read) {
  let request = null
  return () => (request ??= read().finally(() => (request = null)))
}

const load = shareRequest(async () => {
  const { data, error } = await attempt('get_editor_data', {}, { quiet: true })
  loadError.value = error
  if (!data) return
  themes.value = data.themes ?? []
  builderInstalled.value = Boolean(data.builder_installed)
})

async function activate(theme) {
  const data = await layoutCaller.call('make_live', { theme })
  if (!data) return false
  themes.value = data.themes ?? []
  return true
}

function switchMessage(theme, previous, published) {
  const isBuilder = theme.theme_type === 'Builder'
  if (published) {
    if (previous) {
      return isBuilder
        ? __(
            'Shoppers see {0} straight away. {1} moves to the theme library and keeps all its changes. Any unpublished Builder pages fall back to the starter theme.',
            [theme.theme_name, previous],
          )
        : __('Shoppers see {0} straight away. {1} moves to the theme library and keeps all its changes.', [
            theme.theme_name,
            previous,
          ])
    }
    return isBuilder
      ? __('Shoppers see {0} straight away. Any unpublished Builder pages fall back to the starter theme.', [
          theme.theme_name,
        ])
      : __('Shoppers see {0} straight away.', [theme.theme_name])
  }
  if (previous) {
    return isBuilder
      ? __(
          '{0} becomes your current theme while your store stays private. {1} moves to the theme library and keeps all its changes. Any unpublished Builder pages fall back to the starter theme.',
          [theme.theme_name, previous],
        )
      : __(
          '{0} becomes your current theme while your store stays private. {1} moves to the theme library and keeps all its changes.',
          [theme.theme_name, previous],
        )
  }
  return isBuilder
    ? __(
        '{0} becomes your current theme while your store stays private. Any unpublished Builder pages fall back to the starter theme.',
        [theme.theme_name],
      )
    : __('{0} becomes your current theme while your store stays private.', [theme.theme_name])
}

function confirmSwitch(theme) {
  toast.dismiss(INSTALLED_TOAST)
  const previous = themes.value.find((installedTheme) => installedTheme.live)?.theme_name
  const published = isStorefrontPublished.value
  dialog.confirm({
    title: __('Switch to {0}?', [theme.theme_name]),
    message: switchMessage(theme, previous, published),
    confirmLabel: __('Switch theme'),
    onConfirm: async () => {
      activatingName.value = theme.name
      try {
        if (await activate(theme.name)) {
          toast.success(
            isStorefrontPublished.value
              ? __('{0} is now the live theme', [theme.theme_name])
              : __('{0} is now the current theme', [theme.theme_name]),
          )
        }
      } finally {
        activatingName.value = null
      }
    },
  })
}

function confirmDelete(theme) {
  dialog.danger({
    title: __('Delete {0}?', [theme.theme_name]),
    message: theme.marketplace_theme
      ? __('Removes {0}, its layouts, and its custom files. You can reinstall a fresh copy from More themes later.', [
          theme.theme_name,
        ])
      : __('Permanently deletes {0}, its layouts, and all its files. This cannot be undone.', [
          theme.theme_name,
        ]),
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

const loadStore = shareRequest(async () => {
  storeLoading.value = true
  const { data, error } = await attempt('get_store_themes', {}, { quiet: true })
  storeCatalog.value = data ?? []
  storeError.value = error
  storeLoading.value = false
  followInstall()
})

let followingInstall = false

async function followInstall() {
  const name = installingName.value
  if (!name || startedInstall.value || followingInstall) return
  followingInstall = true
  while (installingName.value === name) {
    await new Promise((resolve) => setTimeout(resolve, INSTALL_CHECK_MS))
    await loadStore()
  }
  followingInstall = false

  const theme = storeCatalog.value.find((storeTheme) => storeTheme.name === name)
  if (theme?.installed_theme) {
    await load()
    announceInstall(theme.installed_theme)
  } else if (theme) {
    toast.error(__('Could not install {0}. Please try again.', [theme.theme_name]))
  }
}

function announceInstall(name) {
  const theme = themes.value.find((installedTheme) => installedTheme.name === name)
  if (!theme) return
  installedName.value = name
  toast.success(__('{0} installed', [theme.theme_name]), {
    id: INSTALLED_TOAST,
    action: { label: __('Switch theme'), onClick: () => confirmSwitch(theme) },
  })
}

async function installStoreTheme(theme) {
  startedInstall.value = theme.name
  const data = await call('install_store_theme', { theme: theme.name })
  startedInstall.value = null
  if (!data) return loadStore()
  themes.value = data.themes ?? []
  storeCatalog.value = storeCatalog.value.map((storeTheme) =>
    storeTheme.name === theme.name ? { ...storeTheme, installed_theme: theme.theme_name } : storeTheme,
  )
  announceInstall(theme.theme_name)
}

// Both halves, so the dialog can show the refusal under its field.
function createBuilderTheme(themeName) {
  return attempt('create_builder_theme', { theme_name: themeName })
}

export function useTheme() {
  return {
    themes,
    storeCatalog,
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
