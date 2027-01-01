<script setup>
import { computed, watch } from 'vue'
import { Avatar, Button, SettingsBody, Skeleton } from 'frappe-ui'
import { latestRelease, updates } from '../../ia/whatsNew'
import ReleasePreview from '../whatsNew/ReleasePreview.vue'
import AppVersion from './AppVersion.vue'
import ReleaseTour from '../whatsNew/ReleaseTour.vue'
import SettingsConfigHeader from './SettingsConfigHeader.vue'
import SettingsPanelHeader from './SettingsPanelHeader.vue'
import EmptyState from '../EmptyState.vue'
import commeraLogo from '../../assets/commera.svg'
import { useAdminRead } from '../../data/api'
import { bootValue } from '../../data/boot'
import { errorMessage } from '../../data/errors'
import { __ } from '../../data/translation'
import { useIsMobile } from '../../utils/useIsMobile'

const props = defineProps({
  active: { type: Boolean, default: false },
})

const showTour = defineModel('showTour', { type: Boolean, required: true })
const isMobile = useIsMobile()
const tourLabel = updates.length > 1 ? __('View all {0} updates', [updates.length]) : __('View update')
const commeraVersion = bootValue('app_version', '')
const installedApps = useAdminRead('settings.get_installed_apps', { immediate: false, quiet: true })

watch(
  () => props.active,
  (isActive) => {
    if (isActive && !installedApps.isFinished) installedApps.reload()
  },
  { immediate: true },
)

const versionsText = computed(() =>
  [{ title: 'Commera', version: commeraVersion }, ...(installedApps.data ?? [])]
    .map(({ title, version }) => `${title} ${version}`)
    .join('\n'),
)

const links = computed(() => [
  { label: __('Documentation'), icon: 'lucide-book-open', url: 'https://docs.bwh.tech/commera' },
  {
    label: __('Report an issue'),
    icon: 'lucide-message-circle',
    url: `https://github.com/bwhtech/commera/issues/new?body=${encodeURIComponent(`\n\n${versionsText.value}`)}`,
  },
])
</script>

<template>
  <SettingsPanelHeader v-if="!showTour" :title="__('About')" />
  <SettingsConfigHeader v-else-if="!isMobile" :title="__('What\'s new')" @back="showTour = false" />

  <SettingsBody v-if="showTour" v-scroll-fade>
    <ReleaseTour class="max-sm:pt-4" @done="showTour = false" />
  </SettingsBody>
  <SettingsBody v-else v-scroll-fade>
    <section
      class="relative overflow-hidden rounded-7 bg-surface-gray-2 after:pointer-events-none after:absolute after:inset-0 after:rounded-7 after:border after:border-outline-alpha-gray-1"
      :class="{ 'grid max-sm:gap-5 max-sm:p-4 sm:min-h-56 sm:grid-cols-[15rem_1fr]': latestRelease }"
    >
      <div class="flex flex-col justify-between gap-7 p-5 sm:p-6" :class="{ 'max-sm:contents sm:pe-0': latestRelease }">
        <div class="flex items-center gap-3.5">
          <img :src="commeraLogo" alt="" class="size-11 shrink-0" />
          <div>
            <h3 class="text-2xl font-semibold text-ink-gray-9">Commera</h3>
            <AppVersion name="Commera" :version="commeraVersion" />
          </div>
        </div>

        <div class="flex flex-col items-start">
          <p class="text-sm-medium text-ink-gray-6">{{ __("What's new") }}</p>
          <p v-if="latestRelease" class="mt-1 text-balance text-xl font-semibold text-ink-gray-9">
            <bdi :lang="latestRelease.language">{{ latestRelease.title }}</bdi>
          </p>
          <Button
            class="mt-3 touch-manipulation max-sm:h-11 max-sm:w-full"
            variant="solid"
            size="md"
            :label="latestRelease ? tourLabel : __('Full changelog')"
            :icon-left="latestRelease ? 'lucide-circle-play' : undefined"
            :icon-right="latestRelease ? undefined : 'lucide-arrow-up-right'"
            :href="latestRelease ? undefined : 'https://commera.app/changelog/'"
            @click="showTour = Boolean(latestRelease)"
          />
        </div>
      </div>

      <div
        v-if="latestRelease"
        class="relative max-sm:row-start-2 sm:mx-4"
        :class="latestRelease.demo === 'gift' ? 'max-sm:h-[clamp(10rem,50vw,12.5rem)]' : 'max-sm:h-52'"
        aria-hidden="true"
      >
        <ReleasePreview :release="latestRelease" :progress="0" :still="latestRelease.demo !== 'gift'" />
      </div>
    </section>

    <h3 class="mb-1 mt-7 text-sm font-medium text-ink-gray-5">{{ __('Installed apps') }}</h3>
    <EmptyState
      v-if="installedApps.error && !installedApps.data"
      compact
      icon="lucide-triangle-alert"
      :title="__('Installed apps could not be loaded')"
      :description="errorMessage(installedApps.error)"
    >
      <Button :label="__('Try again')" :loading="installedApps.loading" @click="installedApps.reload()" />
    </EmptyState>
    <ul v-else-if="installedApps.data" v-scroll-fade class="divide-y divide-outline-gray-1 sm:max-h-[15.75rem] sm:overflow-y-auto">
      <li v-for="app in installedApps.data" :key="app.name" class="flex h-14 items-center gap-3 pe-1.5">
        <Avatar shape="square" size="xl" :image="app.logo" :label="app.title" aria-hidden="true" />
        <span class="min-w-0 flex-1 truncate text-base font-medium text-ink-gray-8">{{ app.title }}</span>
        <AppVersion :name="app.title" :version="app.version" icon-first />
      </li>
    </ul>
    <div v-else class="divide-y divide-outline-gray-1" aria-hidden="true">
      <div v-for="row in 2" :key="row" class="flex h-14 items-center gap-3">
        <Skeleton class="size-8 rounded-5" />
        <Skeleton class="h-4 w-28 rounded-4" />
        <Skeleton class="ms-auto h-4 w-16 rounded-4" />
      </div>
    </div>

    <div class="mt-5 grid gap-3 pb-1 sm:grid-cols-2">
      <a
        v-for="link in links"
        :key="link.url"
        :href="link.url"
        target="_blank"
        rel="noopener noreferrer"
        class="group/link flex touch-manipulation items-center gap-3 rounded-6 border border-outline-gray-1 p-3 transition-colors hover:bg-surface-gray-1 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-outline-gray-3"
      >
        <span class="grid size-9 shrink-0 place-items-center rounded-5 bg-surface-gray-2">
          <span :class="[link.icon, 'size-4.5 text-ink-gray-6']" aria-hidden="true" />
        </span>
        <span class="min-w-0 flex-1 text-base font-medium text-ink-gray-8">{{ link.label }}</span>
        <span class="lucide-arrow-up-right size-4 shrink-0 text-ink-gray-5 transition-colors group-hover/link:text-ink-gray-8" aria-hidden="true" />
      </a>
    </div>
  </SettingsBody>
</template>
