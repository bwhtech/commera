<script setup>
import { computed, onMounted, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { Button, Skeleton } from 'frappe-ui'
import AppPageHeader from '../../components/AppPageHeader.vue'
import PageBody from '../../components/PageBody.vue'
import EmptyState from '../../components/EmptyState.vue'
import Thumb from '../../components/Thumb.vue'
import { useTheme } from '../../data/theme'
import { __ } from '../../data/translation'
import { useThemeSummary } from '../../utils/useThemeSummary'

const props = defineProps({ name: { type: String, required: true } })

const router = useRouter()
const { storeCatalog, storeError, storeLoading, installingName, loadStore, installStoreTheme } = useTheme()

const theme = computed(() => storeCatalog.value.find((storeTheme) => storeTheme.name === props.name) ?? null)
const loading = computed(() => storeLoading.value && !theme.value)
const selectedIndex = ref(0)

const screenshots = computed(() => theme.value?.screenshots ?? [])
const selectedScreenshot = computed(() => screenshots.value[selectedIndex.value])
const { thumbnail } = useThemeSummary(() => theme.value ?? {})
const shownImage = computed(() => selectedScreenshot.value?.image ?? thumbnail.value)
const installing = computed(() => installingName.value === props.name)
const title = computed(() => theme.value?.theme_name ?? __('Theme'))
const breadcrumbs = computed(() => [
  { label: __('Themes'), route: { name: 'StorefrontTheme' } },
  ...(theme.value || loading.value ? [{ label: theme.value ? title.value : '…' }] : []),
])

onMounted(() => {
  if (!theme.value) loadStore()
})

watch(
  screenshots,
  (screenshots) => screenshots.forEach(({ image }) => (new Image().src = image)),
  { immediate: true },
)

watch(
  () => theme.value?.installed_theme,
  (name) => name && router.replace({ name: 'StorefrontTheme' }),
  { immediate: true },
)
</script>

<template>
  <AppPageHeader
    :title="title"
    :back-to="{ name: 'StorefrontTheme' }"
    :breadcrumbs="breadcrumbs"
  />

  <PageBody width="wide">
    <div v-if="loading" aria-busy="true">
      <div class="gap-4 sm:flex sm:items-center sm:justify-between">
        <div>
          <Skeleton class="h-6 w-32 rounded-4" />
          <Skeleton class="mt-2 h-4 w-72 max-w-full rounded-4" />
        </div>
        <Skeleton class="h-10 w-full rounded-5 max-sm:mt-4 sm:h-8 sm:w-20" />
      </div>
      <Skeleton class="mt-5 aspect-[8/5] w-full rounded-4" />
      <div class="mt-4 grid grid-cols-3 gap-3 sm:flex">
        <div v-for="index in 3" :key="index" class="sm:w-40">
          <Skeleton class="aspect-[8/5] w-full rounded-4" />
          <Skeleton class="mt-2 h-3.5 w-16 rounded-4" />
        </div>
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
      <div class="gap-4 sm:flex sm:items-center sm:justify-between">
        <div class="min-w-0">
          <h1 class="text-xl-semibold text-ink-gray-9">{{ theme.theme_name }}</h1>
          <p v-if="theme.description" class="mt-1 max-w-prose whitespace-pre-line text-p-base text-ink-gray-6">
            {{ theme.description }}
          </p>
        </div>
        <Button
          class="shrink-0 max-sm:mt-4 max-sm:h-10 max-sm:w-full"
          :label="__('Install theme')"
          size="md"
          variant="solid"
          theme="gray"
          :loading="installing"
          :disabled="Boolean(installingName)"
          @click="installStoreTheme(theme)"
        />
      </div>

      <div class="relative mt-5">
        <Transition
          :duration="200"
          enter-from-class="opacity-0"
          enter-active-class="relative z-10 transition-opacity duration-200 ease-out motion-reduce:transition-none"
          leave-active-class="absolute inset-0"
        >
          <div :key="shownImage">
            <Thumb
              :image="shownImage"
              :alt="selectedScreenshot ? `${theme.theme_name}: ${selectedScreenshot.label}` : theme.theme_name"
              :size="selectedScreenshot ? 'aspect-[8/5] w-full' : 'aspect-video w-full'"
              pulse
              class="border border-outline-gray-2 object-top"
            />
          </div>
        </Transition>
      </div>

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
              size="aspect-[8/5] w-full"
              pulse
              class="border object-top group-focus-visible:ring-2 group-focus-visible:ring-outline-gray-5 group-focus-visible:ring-offset-2"
              :class="
                index === selectedIndex
                  ? 'border-outline-gray-5 ring-1 ring-outline-gray-5'
                  : 'border-outline-gray-2 can-hover:group-hover:border-outline-gray-4'
              "
            />
            <span
              class="mt-1.5 block truncate text-sm"
              :class="index === selectedIndex ? 'text-ink-gray-9' : 'text-ink-gray-6'"
            >
              {{ screenshot.label }}
            </span>
          </button>
        </li>
      </ul>
    </article>
  </PageBody>
</template>
