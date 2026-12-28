<script setup>
import { computed } from 'vue'
import { Badge, Button } from 'frappe-ui'
import Thumb from '../Thumb.vue'
import { isStorefrontPublished } from '../../data/storefront'
import { __ } from '../../data/translation'
import { useThemeSummary } from '../../utils/useThemeSummary'

const props = defineProps({ theme: { type: Object, required: true } })

const { isBuilder, isClassic, summary, editorRoute, thumbnail } = useThemeSummary(() => props.theme)
const details = computed(() =>
  [isStorefrontPublished.value ? '' : __('Store private'), summary.value].filter(Boolean).join(' · '),
)
</script>

<template>
  <article class="overflow-hidden rounded-5 border border-outline-gray-2 sm:grid sm:grid-cols-2 sm:items-center sm:gap-x-4 lg:grid-cols-3">
    <Thumb
      :image="thumbnail"
      size="aspect-video w-full"
      class="rounded-none lg:col-span-2 border-b border-outline-gray-2 object-top sm:border-b-0 sm:border-e"
    />
    <div class="min-w-0 p-4 sm:ps-0">
      <div class="flex flex-wrap items-center gap-2">
        <h3 class="min-w-0 truncate text-xl-semibold text-ink-gray-9">{{ theme.theme_name }}</h3>
        <Badge
          :label="isStorefrontPublished ? __('Live') : __('Current')"
          :theme="isStorefrontPublished ? 'green' : 'gray'"
          variant="subtle"
        />
        <Badge v-if="isClassic" :label="__('Classic')" theme="gray" variant="subtle" />
      </div>
      <p v-if="details" class="mt-1 text-p-base text-ink-gray-5">{{ details }}</p>
      <Button
        v-if="editorRoute"
        class="mt-4 max-sm:w-full"
        size="md"
        variant="solid"
        theme="gray"
        :label="__('Customize')"
        :route="editorRoute"
      />
      <Button
        v-else-if="isBuilder && theme.builder_editor_url"
        class="mt-4 max-sm:w-full"
        size="md"
        variant="solid"
        theme="gray"
        icon-right="lucide-external-link"
        :label="__('Edit in Builder')"
        :href="theme.builder_editor_url"
      />
    </div>
  </article>
</template>
