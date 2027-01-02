<script setup>
import { computed, onUnmounted, ref, useId, watch } from 'vue'
import { Badge, Button, FormControl, Switch, TextInput, toast, useFileUpload } from 'frappe-ui'
import FormSection from '../FormSection.vue'
import { defaultSeoTitleSuffix, shareImageFilename } from '../../data/pages'
import { uploadErrorMessage } from '../../data/errors'
import { __ } from '../../data/translation'

const props = defineProps({
  pageTitle: { type: String, default: '' },
  urlPrefix: { type: String, required: true },
  previewSlug: { type: String, default: '' },
  routeInvalid: { type: Boolean, default: false },
  published: { type: Boolean, default: false },
  seoDefaults: {
    type: Object,
    default: () => ({ title_suffix: '', description: '', share_image: '' }),
  },
  resetKey: { type: Number, default: 0 },
  disabled: { type: Boolean, default: false },
})

const emit = defineEmits(['uploading'])

const metaTitle = defineModel('metaTitle', { type: String, default: '' })
const metaDescription = defineModel('metaDescription', { type: String, default: '' })
const ogImage = defineModel('ogImage', { type: String, default: '' })
const noindex = defineModel('noindex', { type: Boolean, default: false })

const panelId = useId()
const shareImageLabelId = useId()
const expanded = ref(false)
const showUrlInput = ref(false)
const dragging = ref(false)
const brokenImage = ref(false)
const fileInput = ref(null)
const { upload, isUploading } = useFileUpload()

watch(
  () => props.resetKey,
  () => {
    expanded.value = false
    showUrlInput.value = false
  },
)

let active = true
onUnmounted(() => {
  active = false
})

watch(ogImage, () => {
  brokenImage.value = false
})

watch(isUploading, (value) => {
  emit('uploading', value)
})

const titleSuffix = computed(() => props.seoDefaults?.title_suffix || defaultSeoTitleSuffix())
const fallbackTitle = computed(() => {
  const title = props.pageTitle.trim()
  return title ? `${title}${titleSuffix.value}` : ''
})
const fallbackDescription = computed(() => props.seoDefaults?.description || '')
const fallbackImage = computed(() => props.seoDefaults?.share_image || '')

const hasCustomTitle = computed(() => Boolean(metaTitle.value.trim()))
const hasCustomDescription = computed(() => Boolean(metaDescription.value.trim()))
const effectiveTitle = computed(() => metaTitle.value.trim() || fallbackTitle.value)
const effectiveDescription = computed(() => metaDescription.value.trim() || fallbackDescription.value)
const effectiveImage = computed(() => ogImage.value.trim() || fallbackImage.value)
const isPlaceholderTitle = computed(() => !effectiveTitle.value)
const safeSlug = computed(() => (props.routeInvalid ? '' : props.previewSlug))
const isPlaceholderUrl = computed(() => !safeSlug.value)

const exampleSlug = computed(() => __('shipping-returns'))
const shownTitle = computed(() => effectiveTitle.value || __('Shipping & returns'))
const shownUrl = computed(() => `${props.urlPrefix}${safeSlug.value || exampleSlug.value}`)
const shownDescription = computed(
  () => effectiveDescription.value || __('Add a search description to control the snippet shown in search results.'),
)

const titleLength = computed(() => effectiveTitle.value.length)
const descriptionLength = computed(() => effectiveDescription.value.length)
const imageName = computed(() => shareImageFilename(ogImage.value))

const titleCountText = computed(() => {
  if (titleLength.value > 60) return __('{0} / 60 — may be truncated', [titleLength.value])
  if (!hasCustomTitle.value && titleLength.value > 0) return __('Using default ({0} / 60)', [titleLength.value])
  return __('{0} / 60', [titleLength.value])
})

const descriptionCountText = computed(() => {
  if (descriptionLength.value > 160) return __('{0} / 160 — may be truncated', [descriptionLength.value])
  if (!hasCustomDescription.value && descriptionLength.value > 0) {
    return __('Using default ({0} / 160)', [descriptionLength.value])
  }
  return __('{0} / 160', [descriptionLength.value])
})

const noindexDescription = computed(() =>
  props.published
    ? __('Still reachable by direct link.')
    : __('Will stay out of search results once published.'),
)

async function handleImageFile(file) {
  if (!file) return
  if (!file.type.startsWith('image/')) {
    toast.error(__('Choose an image file (PNG, JPG, or WebP).'))
    return
  }
  try {
    // Public: social share images are fetched by crawlers without a login.
    const uploaded = await upload(file, { private: false })
    if (!active) return
    ogImage.value = uploaded.file_url
    showUrlInput.value = false
    brokenImage.value = false
  } catch (error) {
    const description = uploadErrorMessage(error)
    if (active && description) toast.error(__('Could not upload {0}', [file.name]), { description })
  }
}

async function onFileSelected(event) {
  const [file] = [...(event.target.files ?? [])]
  event.target.value = ''
  await handleImageFile(file)
}

function onDragLeave(event) {
  // Ignore dragleave fired when moving over child elements inside the dropzone.
  if (!event.currentTarget.contains(event.relatedTarget)) {
    dragging.value = false
  }
}

async function onDrop(event) {
  dragging.value = false
  if (props.disabled) return
  const [file] = [...(event.dataTransfer?.files ?? [])]
  await handleImageFile(file)
}

function removeShareImage() {
  ogImage.value = ''
  brokenImage.value = false
}
</script>

<template>
  <FormSection :title="__('Search and sharing')">
    <template #actions>
      <Button
        variant="subtle"
        theme="gray"
        size="sm"
        :icon-right="expanded ? 'lucide-chevron-up' : 'lucide-chevron-down'"
        :label="expanded ? __('Hide') : __('Edit')"
        :aria-label="expanded ? __('Hide search and sharing') : __('Edit search and sharing')"
        :aria-expanded="expanded"
        :aria-controls="panelId"
        :disabled="disabled"
        @click="expanded = !expanded"
      />
    </template>

    <div>
      <!-- Quiet inset preview with no extra border so the card avoids nested-box framing. -->
      <div class="rounded-4 bg-surface-gray-1 px-3.5 py-3">
        <div class="mb-1.5 flex flex-wrap items-center justify-between gap-2">
          <span class="text-xs text-ink-gray-6">{{ __('Search preview (approximate)') }}</span>
          <Badge
            v-if="noindex"
            :label="__('Hidden from search engines')"
            theme="amber"
            variant="subtle"
            size="sm"
          />
        </div>
        <div class="flex items-start gap-3">
          <div class="min-w-0 flex-1">
            <p
              class="truncate text-base-medium"
              :class="isPlaceholderTitle ? 'text-ink-gray-6' : 'text-ink-blue-8'"
              dir="auto"
            >
              {{ shownTitle }}
            </p>
            <p
              class="mt-0.5 truncate text-xs"
              :class="isPlaceholderUrl ? 'text-ink-gray-6' : 'text-ink-green-8'"
              dir="ltr"
            >
              {{ shownUrl }}
            </p>
            <p class="mt-1 line-clamp-2 text-p-sm text-ink-gray-6" dir="auto">{{ shownDescription }}</p>
          </div>
          <img
            v-if="effectiveImage && !brokenImage"
            :src="effectiveImage"
            alt=""
            class="h-14 w-24 shrink-0 rounded-3 border border-outline-gray-1 bg-surface-base object-cover"
            @error="brokenImage = true"
          />
        </div>
      </div>

      <!-- Smooth grid-rows disclosure so height animates cleanly without snapping the card border. -->
      <div
        :id="panelId"
        class="grid transition-[grid-template-rows,opacity] duration-200 ease-out motion-reduce:transition-none"
        :class="expanded ? 'grid-rows-[1fr] opacity-100' : 'grid-rows-[0fr] opacity-0'"
        :inert="!expanded || undefined"
      >
        <div class="overflow-hidden">
          <div class="mt-4 space-y-4 border-t border-outline-gray-1 pt-4">
            <FormControl
              v-model="metaTitle"
              :label="__('Search title')"
              :placeholder="fallbackTitle || __('Shipping & returns')"
              :disabled="disabled"
            >
              <template #description>
                <div class="flex flex-wrap items-center justify-between gap-2 text-xs text-ink-gray-6">
                  <span>{{ __('Uses the page title and store name when blank.') }}</span>
                  <span
                    class="shrink-0 tabular-nums"
                    :class="titleLength > 60 ? 'text-ink-amber-8' : 'text-ink-gray-6'"
                  >
                    {{ titleCountText }}
                  </span>
                </div>
              </template>
            </FormControl>

            <FormControl
              v-model="metaDescription"
              type="textarea"
              :rows="3"
              :label="__('Search description')"
              :placeholder="fallbackDescription || __('A short summary for search results…')"
              :disabled="disabled"
            >
              <template #description>
                <div class="flex flex-wrap items-center justify-between gap-2 text-xs text-ink-gray-6">
                  <span>{{ __('Uses the store description when blank.') }}</span>
                  <span
                    class="shrink-0 tabular-nums"
                    :class="descriptionLength > 160 ? 'text-ink-amber-8' : 'text-ink-gray-6'"
                  >
                    {{ descriptionCountText }}
                  </span>
                </div>
              </template>
            </FormControl>

            <div class="space-y-2" role="group" :aria-labelledby="shareImageLabelId">
              <div class="flex items-center justify-between gap-2">
                <span :id="shareImageLabelId" class="text-sm leading-tighter text-ink-gray-6">
                  {{ __('Share image') }}
                </span>
                <Button
                  size="sm"
                  variant="ghost"
                  theme="gray"
                  class="-me-2 !font-normal !text-ink-gray-6 hover:!text-ink-gray-8"
                  :label="showUrlInput ? __('Hide image URL') : __('Paste image URL')"
                  :disabled="disabled"
                  @click="showUrlInput = !showUrlInput"
                />
              </div>

              <input
                ref="fileInput"
                type="file"
                accept="image/*"
                tabindex="-1"
                aria-hidden="true"
                :disabled="disabled"
                class="sr-only"
                @change="onFileSelected"
              />

              <div
                v-if="ogImage"
                class="flex flex-wrap items-center gap-3 rounded-4 bg-surface-gray-1 p-2.5"
              >
                <img
                  v-if="!brokenImage"
                  :src="ogImage"
                  alt=""
                  class="h-14 w-24 shrink-0 rounded-3 border border-outline-gray-1 bg-surface-base object-cover"
                  @error="brokenImage = true"
                />
                <div
                  v-else
                  class="flex h-14 w-24 shrink-0 items-center justify-center rounded-3 border border-outline-red-3 bg-surface-base text-ink-red-7"
                  aria-hidden="true"
                >
                  <span class="lucide-image-off size-5" />
                </div>
                <div class="min-w-0 flex-1">
                  <p class="truncate text-sm text-ink-gray-8" dir="ltr" :title="ogImage">{{ imageName }}</p>
                  <p v-if="brokenImage" class="mt-0.5 text-xs text-ink-red-7">
                    {{ __('Could not load this image. Check the address or upload a file.') }}
                  </p>
                  <p v-else class="mt-0.5 text-xs text-ink-gray-6">{{ __('Shown when this page is shared.') }}</p>
                </div>
                <div class="flex shrink-0 items-center gap-1.5">
                  <Button
                    size="sm"
                    variant="subtle"
                    theme="gray"
                    :label="__('Replace image')"
                    :loading="isUploading"
                    :disabled="disabled"
                    @click="fileInput.click()"
                  />
                  <Button
                    size="sm"
                    icon="lucide-x"
                    variant="ghost"
                    :aria-label="__('Remove share image')"
                    :disabled="disabled"
                    @click="removeShareImage"
                  />
                </div>
              </div>

              <div
                v-else
                class="flex flex-wrap items-center justify-between gap-3 rounded-4 border border-dashed px-3.5 py-3 transition-colors duration-150"
                :class="dragging ? 'border-outline-gray-5 bg-surface-gray-1' : 'border-outline-gray-2'"
                @dragover.prevent="dragging = true"
                @dragleave="onDragLeave"
                @drop.prevent="onDrop"
              >
                <div class="min-w-0">
                  <p class="text-sm text-ink-gray-7">{{ __('Drop an image here or upload a file.') }}</p>
                  <p class="mt-0.5 text-xs text-ink-gray-6">{{ __('1200 × 630 px recommended.') }}</p>
                </div>
                <Button
                  size="sm"
                  variant="subtle"
                  theme="gray"
                  icon-left="lucide-upload"
                  :label="__('Upload image')"
                  :loading="isUploading"
                  :disabled="disabled"
                  @click="fileInput.click()"
                />
              </div>

              <TextInput
                v-if="showUrlInput"
                v-model="ogImage"
                class="w-full"
                dir="ltr"
                :disabled="disabled"
                :aria-label="__('Share image URL')"
                placeholder="/files/share-image.jpg"
              />
            </div>

            <Switch
              v-model="noindex"
              size="sm"
              :disabled="disabled"
              :label="__('Hide from search engines')"
              :description="noindexDescription"
            />
          </div>
        </div>
      </div>
    </div>
  </FormSection>
</template>
