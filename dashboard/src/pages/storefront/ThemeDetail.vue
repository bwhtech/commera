<script setup>
import { computed, onMounted, watch } from 'vue'
import { useRouter } from 'vue-router'
import { Badge, Breadcrumbs, Button, Dropdown, Skeleton } from 'frappe-ui'
import AppPageHeader from '../../components/AppPageHeader.vue'
import PageBody from '../../components/PageBody.vue'
import EmptyState from '../../components/EmptyState.vue'
import ThemeGallery from '../../components/storefront/ThemeGallery.vue'
import { isStorefrontPublished, openStorefront } from '../../data/storefront'
import { useTheme } from '../../data/theme'
import { __ } from '../../data/translation'
import { useIsMobile } from '../../utils/useIsMobile'
import { useThemeSummary } from '../../utils/useThemeSummary'

const props = defineProps({ name: { type: String, required: true } })

const router = useRouter()
const isMobile = useIsMobile()
const {
  themes,
  storeCatalog,
  loadError,
  loading,
  load,
  loadStore,
  activatingName,
  confirmSwitch,
  confirmDelete,
} = useTheme()

const theme = computed(
  () => themes.value.find((installedTheme) => installedTheme.name === props.name && !installedTheme.is_base) ?? null,
)
const { isBuilder, isClassic, summary, editorRoute, thumbnail } = useThemeSummary(() => theme.value ?? {})
const screenshots = computed(
  () => storeCatalog.value.find((storeTheme) => storeTheme.installed_theme === props.name)?.screenshots,
)
const title = computed(() => theme.value?.theme_name ?? __('Theme'))
const breadcrumbs = computed(() => [
  { label: __('Themes'), route: { name: 'StorefrontTheme' } },
  ...(theme.value ? [{ label: title.value }] : []),
])
const storeLabel = computed(() => (isStorefrontPublished.value ? __('View on store') : __('Preview on store')))
const moreActions = computed(() => [
  { label: __('Delete'), icon: 'lucide-trash-2', theme: 'red', onClick: () => confirmDelete(theme.value) },
])

onMounted(() => {
  if (!theme.value) load()
  if (!storeCatalog.value.length) loadStore()
})

watch(theme, (current, previous) => {
  if (previous && !current) router.replace({ name: 'StorefrontTheme' })
})
</script>

<template>
  <AppPageHeader :title="title" :back-to="{ name: 'StorefrontTheme' }">
    <template #title>
      <h1 v-if="isMobile" class="min-w-0 truncate text-lg-semibold text-ink-gray-8" dir="auto">{{ title }}</h1>
      <Breadcrumbs v-else class="min-w-0" :items="breadcrumbs" />
      <template v-if="theme?.live">
        <Badge
          class="ms-1 shrink-0"
          :label="isStorefrontPublished ? __('Live') : __('Current')"
          :theme="isStorefrontPublished ? 'green' : 'gray'"
          variant="subtle"
        />
        <Button
          class="shrink-0"
          variant="ghost"
          icon="lucide-external-link"
          :label="storeLabel"
          :tooltip="storeLabel"
          @click="openStorefront"
        />
      </template>
      <Badge v-if="theme && isClassic" class="ms-1 shrink-0" :label="__('Classic')" theme="gray" variant="subtle" />
    </template>
    <template v-if="theme" #actions>
      <Dropdown v-if="theme.can_delete" :options="moreActions" align="end">
        <Button icon="lucide-ellipsis" :label="__('More actions')" :disabled="Boolean(activatingName)" />
      </Dropdown>
      <Button
        v-if="editorRoute"
        :label="__('Customize')"
        :variant="theme.live ? 'solid' : 'subtle'"
        theme="gray"
        :route="editorRoute"
      />
      <Button
        v-else-if="isBuilder && theme.builder_editor_url"
        :label="__('Edit in Builder')"
        :variant="theme.live ? 'solid' : 'subtle'"
        theme="gray"
        icon-right="lucide-external-link"
        :href="theme.builder_editor_url"
      />
      <Button
        v-if="!theme.live"
        :label="__('Switch')"
        :aria-label="__('Switch theme to {0}', [theme.theme_name])"
        variant="solid"
        theme="gray"
        :loading="activatingName === theme.name"
        :disabled="Boolean(activatingName)"
        @click="confirmSwitch(theme)"
      />
    </template>
  </AppPageHeader>

  <PageBody width="wide">
    <article v-if="theme" data-theme-detail>
      <p v-if="summary" class="mb-4 max-w-prose whitespace-pre-line text-p-base text-ink-gray-8">{{ summary }}</p>
      <ThemeGallery :name="theme.theme_name" :image="thumbnail" :screenshots="screenshots" />
    </article>

    <div v-else-if="loading" aria-busy="true">
      <Skeleton class="h-5 w-72 max-w-full rounded-4" />
      <Skeleton class="mt-4 aspect-video w-full rounded-4" />
    </div>

    <EmptyState v-else-if="loadError" icon="lucide-triangle-alert" :title="__('Could not load theme')">
      <template #actions>
        <Button :label="__('Try again')" @click="load" />
      </template>
    </EmptyState>

    <EmptyState v-else icon="lucide-search-x" :title="__('Theme not found')">
      <template #actions>
        <Button :label="__('Back to themes')" :route="{ name: 'StorefrontTheme' }" />
      </template>
    </EmptyState>
  </PageBody>
</template>
