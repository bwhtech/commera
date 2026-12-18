<script setup>
/**
 * The public images already on the site, newest first, to pick several from. The order they are
 * picked in is the order they are added in, so each picked image shows its number.
 */
import { computed, ref, watch } from 'vue'
import { Badge, Button, Skeleton } from 'frappe-ui'
import EmptyState from './EmptyState.vue'
import SearchInput from './SearchInput.vue'
import { useAdminRead } from '../data/api'
import { errorMessage } from '../data/errors'
import { __ } from '../data/translation'

const PAGE_LENGTH = 24

const props = defineProps({
  // URLs already in use where the picked images go: shown, but not pickable again.
  added: { type: Array, default: () => [] },
})
const picked = defineModel('picked', { type: Array, default: () => [] })

const query = ref('')
const offset = ref(0)
watch(query, () => (offset.value = 0))

const request = useAdminRead('files.get_image_files', {
  params: () => ({ search: query.value || undefined, start: offset.value, page_length: PAGE_LENGTH }),
  refetch: true,
})

const files = ref([])
const nextOffset = ref(0)
watch(
  () => request.data,
  (data) => {
    if (!data) return
    const shown = offset.value ? files.value : []
    // An upload elsewhere shifts the pages, so a file can come back on the next one.
    const shownUrls = new Set(shown.map((file) => file.file_url))
    files.value = [...shown, ...data.files.filter((file) => !shownUrls.has(file.file_url))]
    nextOffset.value = offset.value + data.files.length
  },
)
const hasMore = computed(() => Boolean(request.data?.has_more))
const isFirstLoad = computed(() => request.loading && !files.value.length)

function loadMore() {
  if (request.error) request.reload()
  else offset.value = nextOffset.value
}

const brokenUrls = ref(new Set())
const addedUrls = computed(() => new Set(props.added))

function toggle(fileUrl) {
  picked.value = picked.value.includes(fileUrl)
    ? picked.value.filter((url) => url !== fileUrl)
    : [...picked.value, fileUrl]
}
</script>

<template>
  <div>
    <SearchInput
      v-model="query"
      class="w-full"
      :placeholder="__('Search by file name')"
      :aria-label="__('Search by file name')"
    />

    <div v-if="isFirstLoad" class="mt-4 grid grid-cols-3 gap-3 sm:grid-cols-4" aria-hidden="true">
      <Skeleton v-for="tile in 8" :key="tile" class="aspect-square rounded-4" />
    </div>

    <EmptyState
      v-else-if="request.error && !files.length"
      compact
      icon="lucide-triangle-alert"
      :title="__('Could not load your images')"
      :description="errorMessage(request.error)"
    />

    <EmptyState
      v-else-if="!files.length"
      compact
      icon="lucide-image"
      :title="__('No images on your site yet')"
      :description="__('Images you upload appear here, so you can use them again.')"
      :filtered="Boolean(query)"
      :filtered-title="__('No images match “{0}”.', [query])"
    />

    <template v-else>
      <ul class="mt-4 grid grid-cols-3 gap-3 sm:grid-cols-4">
        <li v-for="file in files" :key="file.file_url" class="min-w-0">
          <button
            type="button"
            class="relative block aspect-square w-full overflow-hidden rounded-4 border bg-surface-gray-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-outline-gray-3"
            :class="[
              picked.includes(file.file_url)
                ? 'border-outline-gray-5 ring-1 ring-outline-gray-5'
                : 'border-outline-gray-1 enabled:hover:border-outline-gray-3',
            ]"
            :aria-label="addedUrls.has(file.file_url) ? __('{0}, already added', [file.file_name]) : file.file_name"
            :aria-pressed="picked.includes(file.file_url)"
            :disabled="addedUrls.has(file.file_url)"
            @click="toggle(file.file_url)"
          >
            <span
              v-if="brokenUrls.has(file.file_url)"
              class="grid size-full place-content-center text-ink-gray-4"
              aria-hidden="true"
            >
              <span class="lucide-image-off size-5" />
            </span>
            <img
              v-else
              :src="file.thumbnail"
              class="size-full object-cover"
              :class="{ 'opacity-40': addedUrls.has(file.file_url) }"
              loading="lazy"
              alt=""
              @error="brokenUrls.add(file.file_url)"
            />
            <Badge
              v-if="addedUrls.has(file.file_url)"
              class="absolute bottom-1 start-1"
              :label="__('Added')"
              theme="gray"
              variant="solid"
              size="sm"
            />
            <span
              v-else-if="picked.includes(file.file_url)"
              class="absolute end-1 top-1 grid size-5 place-content-center rounded-full bg-surface-gray-10 text-sm tabular-nums text-ink-base"
              aria-hidden="true"
            >
              {{ picked.indexOf(file.file_url) + 1 }}
            </span>
          </button>
          <p class="mt-1 truncate text-sm text-ink-gray-6" dir="auto" :title="file.file_name">{{ file.file_name }}</p>
        </li>
      </ul>
      <div v-if="hasMore || request.error" class="mt-4 flex justify-center">
        <Button :label="__('Load more')" :loading="request.loading" @click="loadMore" />
      </div>
    </template>
  </div>
</template>
