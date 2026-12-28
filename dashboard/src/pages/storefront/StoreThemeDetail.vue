<script setup>
import { computed, onMounted, watch } from 'vue'
import { useRouter } from 'vue-router'
import { Button, Skeleton } from 'frappe-ui'
import AppPageHeader from '../../components/AppPageHeader.vue'
import PageBody from '../../components/PageBody.vue'
import EmptyState from '../../components/EmptyState.vue'
import ThemeGallery from '../../components/storefront/ThemeGallery.vue'
import { useTheme } from '../../data/theme'
import { __ } from '../../data/translation'

const props = defineProps({ name: { type: String, required: true } })

const router = useRouter()
const { storeCatalog, storeError, storeLoading, installingName, loadStore, installStoreTheme } = useTheme()

const theme = computed(() => storeCatalog.value.find((storeTheme) => storeTheme.name === props.name) ?? null)
const loading = computed(() => storeLoading.value && !theme.value)
const installing = computed(() => installingName.value === props.name)
const title = computed(() => theme.value?.theme_name ?? __('Theme'))
const breadcrumbs = computed(() => [
  { label: __('Themes'), route: { name: 'StorefrontTheme' } },
  ...(theme.value ? [{ label: title.value }] : []),
])

onMounted(() => {
  if (!theme.value) loadStore()
})

watch(
  () => theme.value?.installed_theme,
  (name) => name && router.replace({ name: 'StorefrontThemeDetail', params: { name } }),
  { immediate: true },
)
</script>

<template>
  <AppPageHeader
    :title="title"
    :back-to="{ name: 'StorefrontTheme' }"
    :breadcrumbs="breadcrumbs"
  >
    <template v-if="theme || loading" #actions>
      <Button
        class="max-sm:hidden"
        :label="__('Install')"
        variant="solid"
        theme="gray"
        :loading="installing"
        :disabled="loading || Boolean(installingName)"
        @click="installStoreTheme(theme)"
      />
    </template>
  </AppPageHeader>

  <PageBody width="wide">
    <div v-if="loading" aria-busy="true">
      <Skeleton class="h-5 w-72 max-w-full rounded-4" />
      <Skeleton class="mt-4 aspect-video w-full rounded-4" />
      <div class="mt-4 grid grid-cols-3 gap-3 sm:flex">
        <Skeleton v-for="index in 3" :key="index" class="aspect-video rounded-4 sm:w-40" />
      </div>
    </div>

    <EmptyState
      v-else-if="!theme && storeError"
      icon="lucide-triangle-alert"
      :title="__('Could not load theme')"
    >
      <template #actions>
        <Button :label="__('Try again')" @click="loadStore" />
      </template>
    </EmptyState>

    <EmptyState
      v-else-if="!theme"
      icon="lucide-search-x"
      :title="__('Theme not found')"
    >
      <template #actions>
        <Button :label="__('Back to themes')" :route="{ name: 'StorefrontTheme' }" />
      </template>
    </EmptyState>

    <article v-else data-store-theme>
      <p v-if="theme.description" class="mb-4 max-w-prose whitespace-pre-line text-p-base text-ink-gray-8">
        {{ theme.description }}
      </p>

      <ThemeGallery :name="theme.theme_name" :image="theme.thumbnail" :screenshots="theme.screenshots" />

      <Button
        class="mt-6 w-full sm:hidden"
        :label="__('Install')"
        size="lg"
        variant="solid"
        theme="gray"
        :loading="installing"
        :disabled="Boolean(installingName)"
        @click="installStoreTheme(theme)"
      />
    </article>
  </PageBody>
</template>
