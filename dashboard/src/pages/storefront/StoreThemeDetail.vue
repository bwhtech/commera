<script setup>
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { Button, Skeleton } from 'frappe-ui'
import AppPageHeader from '../../components/AppPageHeader.vue'
import PageBody from '../../components/PageBody.vue'
import EmptyState from '../../components/EmptyState.vue'
import Thumb from '../../components/Thumb.vue'
import { useTheme } from '../../data/theme'
import { __ } from '../../data/translation'

const props = defineProps({ name: { type: String, required: true } })

const route = useRoute()
const router = useRouter()
const { storeThemes, storeError, installingName, loadStore, installStoreTheme } = useTheme()

const findTheme = () => storeThemes.value.find((storeTheme) => storeTheme.name === props.name) ?? null

// A copy, because installing takes the theme out of the store list while this page still shows it.
const theme = ref(findTheme())
const loading = ref(!theme.value)
const selectedIndex = ref(0)

const screenshots = computed(() => theme.value?.screenshots ?? [])
const selectedScreenshot = computed(() => screenshots.value[selectedIndex.value])
const installing = computed(() => installingName.value === props.name)
const title = computed(() => theme.value?.theme_name ?? __('Theme'))
const breadcrumbs = computed(() => [
  { label: __('Themes'), route: { name: 'StorefrontTheme' } },
  ...(theme.value ? [{ label: title.value }] : []),
])

async function load() {
  loading.value = true
  await loadStore()
  theme.value = findTheme()
  loading.value = false
}

onMounted(() => {
  if (!theme.value) load()
})

async function install() {
  const installed = await installStoreTheme(theme.value)
  if (installed && route.name === 'StorefrontStoreTheme') router.replace({ name: 'StorefrontTheme' })
}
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
        @click="install"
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
        <Button :label="__('Try again')" @click="load" />
      </template>
    </EmptyState>

    <EmptyState
      v-else-if="!theme"
      icon="lucide-search-x"
      :title="__('Theme not found')"
      :description="__('It may already be in your theme library.')"
    >
      <template #actions>
        <Button :label="__('Back to themes')" :route="{ name: 'StorefrontTheme' }" />
      </template>
    </EmptyState>

    <article v-else data-store-theme>
      <p v-if="theme.description" class="mb-4 max-w-prose whitespace-pre-line text-p-base text-ink-gray-8">
        {{ theme.description }}
      </p>

      <Thumb
        :image="selectedScreenshot?.image ?? theme.thumbnail"
        :alt="selectedScreenshot ? `${theme.theme_name}: ${selectedScreenshot.label}` : theme.theme_name"
        size="aspect-video w-full"
        class="border border-outline-gray-2 object-top"
      />

      <ul v-if="screenshots.length > 1" class="mt-4 grid grid-cols-3 gap-3 sm:flex sm:flex-wrap">
        <li v-for="(screenshot, index) in screenshots" :key="screenshot.image" class="sm:w-40">
          <button
            type="button"
            class="group w-full touch-manipulation rounded-4 text-start transition-transform duration-150 ease-out-strong active:scale-[0.97] focus-visible:outline-none motion-reduce:transition-none motion-reduce:active:scale-100"
            :aria-pressed="index === selectedIndex"
            @click="selectedIndex = index"
          >
            <Thumb
              :image="screenshot.image"
              size="aspect-video w-full"
              class="border object-top group-focus-visible:ring-2 group-focus-visible:ring-outline-gray-5 group-focus-visible:ring-offset-2"
              :class="
                index === selectedIndex
                  ? 'border-outline-gray-5 ring-1 ring-outline-gray-5'
                  : 'border-outline-gray-2 can-hover:group-hover:border-outline-gray-4'
              "
            />
            <span
              class="mt-1.5 block truncate text-xs sm:text-sm"
              :class="index === selectedIndex ? 'text-ink-gray-9' : 'text-ink-gray-5'"
            >
              {{ screenshot.label }}
            </span>
          </button>
        </li>
      </ul>

      <Button
        class="mt-6 w-full sm:hidden"
        :label="__('Install')"
        size="lg"
        variant="solid"
        theme="gray"
        :loading="installing"
        :disabled="Boolean(installingName)"
        @click="install"
      />
    </article>
  </PageBody>
</template>
