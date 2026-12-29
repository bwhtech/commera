<script setup>
import { Button, SettingsBody } from 'frappe-ui'
import latestRelease from 'virtual:latest-release'
import AppVersion from './AppVersion.vue'
import SettingsPanelHeader from './SettingsPanelHeader.vue'
import commeraLogo from '../../assets/commera.svg'
import { bootValue } from '../../data/boot'
import { monthYear } from '../../data/format'
import { __ } from '../../data/translation'

const commeraVersion = bootValue('app_version', '')
const platforms = [
  { name: 'ERPNext', version: bootValue('erpnext_version', ''), logo: '/assets/erpnext/images/erpnext-logo.svg' },
  { name: 'Frappe Framework', version: bootValue('frappe_version', ''), logo: '/assets/frappe/images/frappe-framework-logo.svg' },
]
const versionsText = [{ name: 'Commera', version: commeraVersion }, ...platforms]
  .map(({ name, version }) => `${name} ${version}`)
  .join('\n')

const links = [
  { label: __('Documentation'), icon: 'lucide-book-open', url: 'https://docs.bwh.tech/commera' },
  {
    label: __('Report an issue'),
    icon: 'lucide-message-circle',
    url: `https://github.com/bwhtech/commera/issues/new?body=${encodeURIComponent(`\n\n${versionsText}`)}`,
  },
]
</script>

<template>
  <SettingsPanelHeader :title="__('About')" />

  <SettingsBody v-scroll-fade>
    <section
      class="relative overflow-hidden rounded-7 bg-gradient-to-br from-surface-orange-1 to-surface-orange-3 after:pointer-events-none after:absolute after:inset-0 after:rounded-7 after:border after:border-outline-orange-2"
      :class="{ 'sm:grid sm:min-h-64 sm:grid-cols-[15rem_1fr]': latestRelease?.image }"
    >
      <div class="flex flex-col justify-between gap-7 p-5 sm:p-6" :class="{ 'sm:pe-0': latestRelease?.image }">
        <div class="flex items-center gap-3.5">
          <img :src="commeraLogo" alt="" class="size-11 shrink-0" />
          <div>
            <h3 class="text-2xl font-semibold text-ink-gray-9">Commera</h3>
            <AppVersion name="Commera" :version="commeraVersion" />
          </div>
        </div>

        <div class="flex flex-col items-start">
          <template v-if="latestRelease">
            <p class="mb-1 text-sm text-ink-gray-6">{{ __('New in {0}', [monthYear(latestRelease.date)]) }}</p>
            <p class="mb-4 text-balance text-2xl font-semibold text-ink-gray-9"><bdi lang="en">{{ latestRelease.title }}</bdi></p>
          </template>
          <Button
            class="touch-manipulation max-sm:h-11 max-sm:w-full"
            variant="solid"
            size="md"
            :label="__('What\'s new')"
            icon-right="lucide-arrow-up-right"
            href="https://commera.app/changelog/"
          />
        </div>
      </div>

      <div v-if="latestRelease?.image" class="relative max-sm:h-44" aria-hidden="true">
        <div
          class="absolute start-5 top-1 overflow-hidden rounded-t-5 shadow-xl sm:start-7 sm:top-8"
          :class="latestRelease.image.isPortrait ? 'w-56' : 'w-[27rem] sm:w-[35rem]'"
        >
          <img
            :src="latestRelease.image.src"
            alt=""
            class="block max-w-none"
            :class="latestRelease.image.isPortrait ? 'w-full' : '-ms-[6.4%] -mt-[6.3%] w-[112.8%]'"
          />
        </div>
      </div>
    </section>

    <h3 class="mb-1 mt-7 text-sm font-medium text-ink-gray-5">{{ __('Runs on') }}</h3>
    <ul class="divide-y divide-outline-gray-1">
      <li v-for="platform in platforms" :key="platform.name" class="flex h-14 items-center gap-3">
        <img :src="platform.logo" alt="" class="size-8 shrink-0" />
        <span class="min-w-0 flex-1 text-base font-medium text-ink-gray-8">{{ platform.name }}</span>
        <AppVersion :name="platform.name" :version="platform.version" icon-first />
      </li>
    </ul>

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
