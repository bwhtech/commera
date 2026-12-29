<script setup>
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import { useLocalStorage } from '@vueuse/core'
import { Button, Skeleton } from 'frappe-ui'
import AppPageHeader from '../../components/AppPageHeader.vue'
import PageBody from '../../components/PageBody.vue'
import EmptyState from '../../components/EmptyState.vue'
import CurrentTheme from '../../components/storefront/CurrentTheme.vue'
import LibraryThemeCard from '../../components/storefront/LibraryThemeCard.vue'
import ThemeCardSkeleton from '../../components/storefront/ThemeCardSkeleton.vue'
import StoreThemeCard from '../../components/storefront/StoreThemeCard.vue'
import NewBuilderThemeDialog from '../../components/storefront/NewBuilderThemeDialog.vue'
import { useTheme } from '../../data/theme'
import { captureMissingThumbnails } from '../../data/storePreview'
import { __ } from '../../data/translation'
import { useCreateQuery } from '../../utils/useCreateQuery'

const {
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
} = useTheme()

const DEFAULT_THEME = 'Shop Default Theme'
const HIGHLIGHT_MS = 1500

onMounted(async () => {
  loadStore()
  await load()
  showInstalled()
  captureMissingThumbnails(themes.value, load)
})

async function scrollTo(selector) {
  await nextTick()
  document.querySelector(selector)?.scrollIntoView({ block: 'nearest' })
}

const highlightedName = ref(null)

async function showInstalled() {
  const name = installedName.value
  if (!name) return
  installedName.value = null
  highlightedName.value = name
  await scrollTo(`[data-library-theme="${CSS.escape(name)}"]`)
  setTimeout(() => (highlightedName.value = null), HIGHLIGHT_MS)
}
watch(installedName, showInstalled)

const creatingTheme = ref(false)
useCreateQuery(() => (creatingTheme.value = true))

const liveTheme = computed(() => themes.value.find((theme) => theme.live) ?? null)
watch(
  () => liveTheme.value?.name,
  (name, previousName) => previousName && scrollTo('[data-live-theme]'),
)
const libraryThemes = computed(() =>
  themes.value.filter((theme) => !theme.live && !theme.is_base && theme.name !== DEFAULT_THEME),
)
const libraryCount = useLocalStorage('commera:theme-library-count', 0)
watch(libraryThemes, (themesInLibrary) => {
  if (themes.value.length) libraryCount.value = themesInLibrary.length
})
// Waits for the library above it, so the cards do not jump down when that arrives.
const showStoreSkeleton = computed(
  () => !themes.value.length || (storeLoading.value && !storeThemes.value.length),
)

const showStore = computed(
  () =>
    !loadError.value &&
    (loading.value || themes.value.length > 0) &&
    (storeLoading.value || Boolean(storeError.value) || storeThemes.value.length > 0),
)
</script>

<template>
  <AppPageHeader
    :title="__('Themes')"
    back-to="/"
    :breadcrumbs="[{ label: __('Home'), route: '/' }, { label: __('Themes') }]"
  >
    <template v-if="builderInstalled" #actions>
      <Button :label="__('New theme')" icon-left="lucide-plus" @click="creatingTheme = true" />
    </template>
  </AppPageHeader>

  <PageBody width="wide">
    <div v-if="loading && !themes.length" aria-busy="true">
      <h2 class="text-lg-semibold text-ink-gray-8">{{ __('Current theme') }}</h2>
      <div class="mt-3 overflow-hidden rounded-5 border border-outline-gray-2 sm:grid sm:grid-cols-2 sm:gap-x-4 lg:grid-cols-3">
        <Skeleton class="aspect-video w-full rounded-none lg:col-span-2" />
        <div class="p-4 sm:self-center sm:py-5 sm:ps-0">
          <Skeleton class="h-6 w-48 max-w-full rounded-4" />
          <Skeleton class="mt-2 h-4 w-56 max-w-full rounded-4" />
          <Skeleton class="mt-4 h-8 w-full rounded-4 sm:w-24" />
        </div>
      </div>
      <template v-if="libraryCount">
        <h2 class="mt-10 text-lg-semibold text-ink-gray-8">{{ __('Theme library') }}</h2>
        <div class="mt-3 grid grid-cols-1 gap-x-4 gap-y-6 sm:grid-cols-2 lg:grid-cols-3">
          <ThemeCardSkeleton v-for="index in libraryCount" :key="index" menu />
        </div>
      </template>
    </div>

    <EmptyState
      v-else-if="loadError"
      icon="lucide-triangle-alert"
      :title="__('Could not load themes')"
    >
      <template #actions>
        <Button :label="__('Try again')" :loading="loading" @click="load" />
      </template>
    </EmptyState>

    <EmptyState
      v-else-if="!themes.length"
      icon="lucide-palette"
      :title="__('No themes installed')"
    />

    <template v-else>
      <section v-if="liveTheme" class="scroll-mt-6" data-live-theme>
        <h2 class="text-lg-semibold text-ink-gray-8">{{ __('Current theme') }}</h2>
        <CurrentTheme class="mt-3" :theme="liveTheme" />
      </section>

      <section v-if="libraryThemes.length" class="mt-10">
        <h2 class="text-lg-semibold text-ink-gray-8">{{ __('Theme library') }}</h2>
        <div class="mt-3 grid grid-cols-1 gap-x-4 gap-y-6 sm:grid-cols-2 lg:grid-cols-3">
          <LibraryThemeCard
            v-for="theme in libraryThemes"
            :key="theme.name"
            class="scroll-mb-36 scroll-mt-6 sm:scroll-mb-6"
            :theme="theme"
            :activating="activatingName === theme.name"
            :disabled="Boolean(activatingName)"
            :highlighted="highlightedName === theme.name"
            :data-library-theme="theme.name"
            @activate="confirmSwitch"
            @delete="confirmDelete"
          />
        </div>
      </section>
    </template>

    <section v-if="showStore" class="mt-10" :aria-busy="showStoreSkeleton" data-store-themes>
      <h2 class="text-lg-semibold text-ink-gray-8">{{ __('More themes') }}</h2>
      <div class="mt-3 grid grid-cols-1 gap-x-4 gap-y-6 sm:grid-cols-2 lg:grid-cols-3">
        <EmptyState
          v-if="storeError && !storeLoading"
          class="aspect-video rounded-4 border border-outline-gray-2"
          compact
          icon="lucide-triangle-alert"
          :title="__('Could not load themes')"
        >
          <template #actions>
            <Button size="md" :label="__('Try again')" @click="loadStore" />
          </template>
        </EmptyState>
        <template v-else-if="showStoreSkeleton">
          <ThemeCardSkeleton v-for="index in 3" :key="index" />
        </template>
        <template v-else>
          <StoreThemeCard
            v-for="theme in storeThemes"
            :key="theme.name"
            :theme="theme"
            :installing="installingName === theme.name"
            :disabled="Boolean(installingName)"
            @install="installStoreTheme"
          />
        </template>
      </div>
    </section>
  </PageBody>

  <NewBuilderThemeDialog v-if="builderInstalled" v-model:open="creatingTheme" />
</template>
