<script setup>
import { computed } from 'vue'
import { Badge, Button } from 'frappe-ui'
import Thumb from '../Thumb.vue'
import ThemeLink from './ThemeLink.vue'
import { isStorefrontPublished, openStorefront } from '../../data/storefront'
import { __ } from '../../data/translation'
import { useThemeSummary } from '../../utils/useThemeSummary'

const props = defineProps({ theme: { type: Object, required: true } })

const { isClassic, summary, editorRoute, builderUrl, thumbnail } = useThemeSummary(() => props.theme)
const details = computed(() =>
  [isStorefrontPublished.value ? '' : __('Store private'), summary.value].filter(Boolean).join(' · '),
)
</script>

<template>
  <article class="group relative overflow-hidden rounded-5 border border-outline-gray-2 sm:grid sm:grid-cols-2 sm:gap-x-4 lg:grid-cols-3">
    <Thumb
      :image="thumbnail"
      pulse
      size="aspect-video w-full sm:min-h-full"
      class="rounded-none lg:col-span-2 border-b border-outline-gray-2 object-top transition-opacity duration-150 sm:border-b-0 sm:border-e"
      :class="{ 'can-hover:group-hover:opacity-90': editorRoute || builderUrl }"
    />
    <div class="min-w-0 p-4 sm:self-center sm:py-5 sm:ps-0">
      <div class="flex flex-wrap items-center gap-2">
        <h3 class="min-w-0 truncate text-xl-semibold text-ink-gray-9">
          <ThemeLink :to="editorRoute" :href="builderUrl" class="after:rounded-5 focus-visible:after:ring-inset">
            {{ theme.theme_name }}
          </ThemeLink>
        </h3>
        <Badge
          :label="isStorefrontPublished ? __('Live') : __('Current')"
          :theme="isStorefrontPublished ? 'green' : 'gray'"
          variant="subtle"
        />
        <Badge v-if="isClassic" :label="__('Classic')" theme="gray" variant="subtle" />
      </div>
      <p v-if="details" class="mt-1 text-p-base text-balance text-ink-gray-5">{{ details }}</p>
      <div class="relative z-10 mt-4 flex w-fit items-center gap-2 max-sm:w-full">
        <Button
          v-if="editorRoute"
          class="max-sm:flex-1"
          size="md"
          variant="solid"
          theme="gray"
          :label="__('Customize')"
          :route="editorRoute"
        />
        <Button
          v-else-if="builderUrl"
          class="max-sm:flex-1"
          size="md"
          variant="solid"
          theme="gray"
          icon-right="lucide-external-link"
          :label="__('Edit in Builder')"
          :href="builderUrl"
        />
        <Button
          size="md"
          variant="ghost"
          icon="lucide-external-link"
          :label="isStorefrontPublished ? __('View on store') : __('Preview on store')"
          :tooltip="isStorefrontPublished ? __('View on store') : __('Preview on store')"
          @click="openStorefront"
        />
      </div>
    </div>
  </article>
</template>
