<script setup>
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { onBeforeRouteLeave, onBeforeRouteUpdate, useRoute, useRouter } from 'vue-router'
import { useEventListener } from '@vueuse/core'
import { Badge, Breadcrumbs, Button, Dropdown, FormControl, Skeleton, Switch, toast } from 'frappe-ui'
import AppPageHeader from '../../components/AppPageHeader.vue'
import PageBody from '../../components/PageBody.vue'
import EmptyState from '../../components/EmptyState.vue'
import FormSection from '../../components/FormSection.vue'
import RichTextField from '../../components/RichTextField.vue'
import StatusBadge from '../../components/StatusBadge.vue'
import PageSeoSection from '../../components/storefront/PageSeoSection.vue'
import { useAdminRead } from '../../data/api'
import {
  absoluteStorefrontUrl,
  defaultPageUrlPrefix,
  formatPageTimestamp,
  isBlankRichText,
  isNotFoundError,
  removePage,
  savePage,
  savePageResult,
  slugifyPageTitle,
  validateRouteSlug,
  withPeriod,
} from '../../data/pages'
import { errorMessage } from '../../data/errors'
import { __ } from '../../data/translation'
import { askConfirm } from '../../utils/confirmDialog'
import { confirmLeave } from '../../utils/confirmLeave'
import { createSequence } from '../../utils/sequence'
import { useIsMobile } from '../../utils/useIsMobile'
import { listRoute } from '../../utils/useListQuery'

const EDITABLE_FIELDS = [
  'name',
  'route',
  'content',
  'meta_title',
  'meta_description',
  'og_image',
  'noindex',
]

const route = useRoute()
const router = useRouter()
const isMobile = useIsMobile()

// Quiet reads so a missing page (404) renders the dedicated not-found state without a
// redundant error toast leaking the internal DocType name.
const pageRequest = useAdminRead('pages.get_page', { immediate: false, quiet: true })
const defaultsRequest = useAdminRead('pages.get_page_defaults', { immediate: false, quiet: true })

function blankPage() {
  return {
    name: '',
    route: '',
    published: false,
    content: '',
    meta_title: '',
    meta_description: '',
    og_image: '',
    noindex: false,
    url: '',
    url_prefix: defaultPageUrlPrefix(),
    storefront_origin: '',
    seo_defaults: { title_suffix: '', description: '', share_image: '' },
    modified: '',
  }
}

// The server speaks Check fields as 1/0 and leaves an untouched Data field null,
// either of which breaks a Switch or a `.trim()` on the way in.
function toForm(data) {
  const next = blankPage()
  for (const field of Object.keys(next)) {
    if (field === 'url_prefix') {
      next[field] = data[field] || defaultPageUrlPrefix()
    } else if (field === 'seo_defaults') {
      next[field] = data[field] ?? next[field]
    } else if (typeof next[field] === 'boolean') {
      next[field] = Boolean(data[field])
    } else {
      next[field] = data[field] ?? ''
    }
  }
  return next
}

function snapshotOf(data, includePublished = false) {
  const keys = includePublished ? [...EDITABLE_FIELDS, 'published'] : EDITABLE_FIELDS
  return JSON.stringify(
    Object.fromEntries(
      keys.map((field) => {
        if (field === 'content') {
          return [field, isBlankRichText(data.content) ? '' : String(data.content ?? '').trim()]
        }
        return [field, typeof data[field] === 'boolean' ? data[field] : String(data[field] ?? '')]
      }),
    ),
  )
}

const form = ref(blankPage())
const storedForm = ref(blankPage())
const savedSnapshot = ref(snapshotOf(blankPage(), true))
const loadError = ref(null)
const serverFieldError = ref({ field: '', message: '' })
// 'loading' | 'ready' | 'error' | 'saving' | 'toggling'.
// Save and Delete exist only outside 'loading' and 'error'.
const status = ref('ready')
const savingIntent = ref('save')
const activeUploads = ref(0)
const isUploading = computed(() => activeUploads.value > 0)
const busy = computed(() => status.value === 'saving' || status.value === 'toggling')
const triedSaving = ref(false)
const editingPublishedUrl = ref(false)
const seoResetKey = ref(0)
const copiedUrl = ref(false)
let copyTimer = null

// Only the newest load may fill or redirect the form; retiring the ticket on unmount prevents
// a late save answer from pulling the user back after they already navigated away.
const loads = createSequence()

onUnmounted(() => {
  loads.next()
  if (copyTimer) clearTimeout(copyTimer)
})

// The doc name IS the title, so an unsaved page has no savedName yet.
const savedName = ref('')
const isNew = computed(() => !savedName.value)
const savedPublished = computed(() => Boolean(storedForm.value.published))
const savedRoute = computed(() => storedForm.value.route.trim())
const savedUrl = computed(() => storedForm.value.url)
const urlPrefix = computed(() => form.value.url_prefix || defaultPageUrlPrefix())
const storefrontOrigin = computed(() => form.value.storefront_origin || '')

const heading = computed(() => {
  if (status.value === 'error') return __('Info Pages')
  return savedName.value || route.params.name || __('New info page')
})
const backTarget = computed(() => listRoute('/storefront/pages'))
const breadcrumbs = computed(() =>
  status.value === 'error'
    ? [{ label: __('Info Pages'), route: backTarget.value }]
    : [{ label: __('Info Pages'), route: backTarget.value }, { label: heading.value }],
)

const isDirty = computed(
  () => !['loading', 'error'].includes(status.value) && snapshotOf(form.value, isNew.value) !== savedSnapshot.value,
)

const derivedSlug = computed(() => slugifyPageTitle(form.value.name))
const effectiveSlug = computed(() => form.value.route.trim() || derivedSlug.value)
const isChangingPublishedUrl = computed(
  () => !isNew.value && savedPublished.value && effectiveSlug.value !== savedRoute.value,
)

watch(
  () => [form.value.name, form.value.route],
  () => {
    serverFieldError.value = { field: '', message: '' }
  },
)

const titleError = computed(() => {
  if (serverFieldError.value.field === 'name') return serverFieldError.value.message
  if (!triedSaving.value) return ''
  return form.value.name.trim() ? '' : __('Enter a title.')
})
const contentError = computed(() => {
  if (!triedSaving.value) return ''
  return isBlankRichText(form.value.content) ? __('Add content.') : ''
})
const routeError = computed(() => {
  if (serverFieldError.value.field === 'route') return serverFieldError.value.message
  return validateRouteSlug(form.value.route)
})
const hasErrors = computed(() => Boolean(titleError.value || contentError.value || routeError.value))

const saveLabel = computed(() => {
  if (isNew.value) return form.value.published ? __('Create and publish') : __('Create page')
  return __('Save')
})

const validationSummary = computed(() =>
  isNew.value ? __('Fix the highlighted fields to continue.') : __('Fix the highlighted fields to save.'),
)

const visibilitySwitchLocked = computed(() => !isNew.value && isDirty.value)

const visibilityNote = computed(() => {
  if (isNew.value) {
    return form.value.published ? __('Will publish when created.') : __('Will be saved as not published.')
  }
  if (visibilitySwitchLocked.value) {
    return savedPublished.value
      ? __('Live — save or discard to change.')
      : __('Hidden — save or discard to change.')
  }
  return savedPublished.value ? __('Shoppers can visit this page.') : __('Hidden from shoppers.')
})

const showMobileActionBar = computed(
  () => isMobile.value && status.value !== 'loading' && status.value !== 'error' && (isNew.value || isDirty.value),
)

const loadFailure = computed(() =>
  isNotFoundError(loadError.value)
    ? {
        icon: 'lucide-file-x',
        title: __('Page not found'),
        description: __('No info page matches “{0}”. It may have been deleted or renamed.', [route.params.name]),
        retryable: false,
      }
    : {
        icon: 'lucide-triangle-alert',
        title: __('Could not load this page'),
        description: withPeriod(errorMessage(loadError.value)) || __('Check your connection and try again.'),
        retryable: loadError.value?.type !== 'PermissionError',
      },
)

const titleInput = ref(null)
const contentField = ref(null)
const routeInput = ref(null)
const moreActionsButton = ref(null)
const saveButton = ref(null)

function onUploadStateChange(uploading) {
  activeUploads.value = Math.max(0, activeUploads.value + (uploading ? 1 : -1))
}

async function markClean(nextData, asNew = false) {
  storedForm.value = { ...nextData }
  // Wait a tick for TipTap to normalize initial HTML before snapshotting.
  await nextTick()
  savedSnapshot.value = snapshotOf(form.value, asNew)
}

async function load(name) {
  const ticket = loads.next()
  const fresh = blankPage()
  form.value = fresh
  storedForm.value = { ...fresh }
  savedName.value = ''
  loadError.value = null
  serverFieldError.value = { field: '', message: '' }
  triedSaving.value = false
  editingPublishedUrl.value = false
  seoResetKey.value += 1

  if (!name) {
    status.value = 'ready'
    await markClean(fresh, true)
    titleInput.value?.focus?.()
    // Fetch production SEO defaults in the background so /new previews match storefront fallbacks.
    try {
      await defaultsRequest.submit()
      if (!loads.isLatest(ticket) || !defaultsRequest.data) return
      form.value.url_prefix = defaultsRequest.data.url_prefix || form.value.url_prefix
      form.value.storefront_origin = defaultsRequest.data.storefront_origin || form.value.storefront_origin
      form.value.seo_defaults = defaultsRequest.data.seo_defaults ?? form.value.seo_defaults
    } catch {
      /* optional defaults — the editor still works with local boot fallbacks */
    }
    return
  }

  status.value = 'loading'
  try {
    await pageRequest.submit({ name })
  } catch (error) {
    if (!loads.isLatest(ticket)) return
    loadError.value = error
    status.value = 'error'
    return
  }

  if (!loads.isLatest(ticket)) return
  const data = pageRequest.data
  if (!data) {
    loadError.value = { type: 'DoesNotExistError' }
    status.value = 'error'
    return
  }

  const hydrated = toForm(data)
  form.value = hydrated
  savedName.value = data.name
  status.value = 'ready'
  await markClean(hydrated, false)
}

onMounted(() => load(route.params.name))

watch(
  () => route.params.name,
  (name) => {
    // A create or rename that just saved replaces the url with its own name — already loaded.
    if (name === savedName.value) return
    load(name)
  },
)

const leaveUnsaved = () =>
  confirmLeave(__('Discard unsaved changes?'), __('The changes to this page have not been saved.'), __('Discard'))

onBeforeRouteLeave(() => (isDirty.value ? leaveUnsaved() : true))
onBeforeRouteUpdate((to) => {
  if (!isDirty.value || (to.params.name && to.params.name === savedName.value)) return true
  return leaveUnsaved()
})
useEventListener(window, 'beforeunload', (event) => {
  if (isDirty.value) event.preventDefault()
})
useEventListener(window, 'keydown', (event) => {
  if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 's') {
    // Always intercept browser Save Page while this editor owns the screen.
    event.preventDefault()
    if (status.value !== 'ready' || isUploading.value || (!isNew.value && !isDirty.value)) return
    save()
  }
})

function openStorefront() {
  if (!savedUrl.value) return
  window.open(savedUrl.value, '_blank', 'noopener')
}

async function copySavedLink() {
  const target = absoluteStorefrontUrl(savedUrl.value, storefrontOrigin.value)
  if (!target) return
  try {
    await navigator.clipboard.writeText(target)
    copiedUrl.value = true
    toast.success(__('Link copied'))
    if (copyTimer) clearTimeout(copyTimer)
    copyTimer = setTimeout(() => {
      copiedUrl.value = false
    }, 1800)
  } catch {
    toast.error(__('Could not copy link'))
  }
}

async function toggleUrlEditor() {
  editingPublishedUrl.value = !editingPublishedUrl.value
  if (editingPublishedUrl.value) {
    await nextTick()
    routeInput.value?.focus?.()
  }
}

async function refocus(buttonRef) {
  await nextTick()
  if (document.activeElement && document.activeElement !== document.body) return
  buttonRef.value?.$el?.focus({ preventScroll: true })
}

function mapServerSaveError(error) {
  const message = errorMessage(error)
  // Match typed exception names so inline field mapping works in Arabic and every locale.
  if (error?.type === 'InvalidPageRouteError' || error?.type === 'DuplicatePageRouteError') {
    serverFieldError.value = { field: 'route', message }
    editingPublishedUrl.value = true
    nextTick(() => routeInput.value?.focus?.())
    return true
  }
  if (error?.type === 'DuplicatePageTitleError' || error?.type === 'DuplicateEntryError') {
    serverFieldError.value = { field: 'name', message }
    nextTick(() => titleInput.value?.focus?.())
    return true
  }
  return false
}

async function save({ publishAfterSave = false } = {}) {
  if (status.value !== 'ready' || isUploading.value) return
  triedSaving.value = true
  serverFieldError.value = { field: '', message: '' }

  if (titleError.value) {
    titleInput.value?.focus?.()
    return
  }
  if (contentError.value) {
    contentField.value?.focus?.()
    return
  }
  if (routeError.value) {
    editingPublishedUrl.value = true
    await nextTick()
    routeInput.value?.focus?.()
    return
  }

  const ticket = loads.current()
  savingIntent.value = publishAfterSave ? 'publish' : 'save'
  status.value = 'saving'
  try {
    const wasNew = isNew.value
    const nextPublished = publishAfterSave ? true : wasNew ? form.value.published : savedPublished.value
    const { data: saved, error } = await savePageResult({
      name: savedName.value || null,
      title: form.value.name.trim(),
      route: form.value.route.trim(),
      published: nextPublished ? 1 : 0,
      content: form.value.content,
      meta_title: form.value.meta_title,
      meta_description: form.value.meta_description,
      og_image: form.value.og_image,
      noindex: form.value.noindex ? 1 : 0,
    })
    // Moved away or unmounted meanwhile: drop the stale response.
    if (!loads.isLatest(ticket)) return
    if (error || !saved) {
      // Quiet save call: show mapped field errors inline only, and toast once for any other refusal.
      if (error && !mapServerSaveError(error)) {
        toast.error(errorMessage(error))
      }
      return
    }

    const hydrated = toForm(saved)
    form.value = hydrated
    savedName.value = saved.name
    triedSaving.value = false
    editingPublishedUrl.value = false
    await markClean(hydrated, false)

    if (route.params.name !== saved.name) {
      router.replace(`/storefront/pages/${encodeURIComponent(saved.name)}`)
    }
    toast.success(
      wasNew
        ? saved.published
          ? __('Page created and published')
          : __('Page created')
        : publishAfterSave
          ? __('Saved and published')
          : __('Saved'),
    )
  } finally {
    if (loads.isLatest(ticket)) {
      status.value = 'ready'
      if (isDirty.value) refocus(saveButton)
      else refocus(moreActionsButton)
    }
  }
}

function discard() {
  form.value = { ...storedForm.value }
  serverFieldError.value = { field: '', message: '' }
  triedSaving.value = false
  editingPublishedUrl.value = false
  seoResetKey.value += 1
  refocus(moreActionsButton)
}

// Single visibility commit path for saved pages: writes `published` alone so header badge
// and Visibility switch always reflect live server state with zero drift.
async function togglePublished(nextPublished) {
  if (status.value !== 'ready' || isNew.value || isDirty.value) return
  const ticket = loads.current()
  status.value = 'toggling'
  try {
    const saved = await savePage({ name: savedName.value, published: nextPublished ? 1 : 0 })
    if (!saved || !loads.isLatest(ticket)) return
    const published = Boolean(saved.published)
    form.value.published = published
    form.value.modified = saved.modified ?? form.value.modified
    storedForm.value = {
      ...storedForm.value,
      published,
      modified: form.value.modified,
      url: saved.url ?? storedForm.value.url,
    }
    savedSnapshot.value = snapshotOf(form.value, false)
    if (!published) editingPublishedUrl.value = false
    toast.success(published ? __('Page published') : __('Page unpublished'))
  } finally {
    if (loads.isLatest(ticket)) status.value = 'ready'
  }
}

function onVisibilitySwitch(nextValue) {
  if (isNew.value) {
    form.value.published = nextValue
  } else {
    togglePublished(nextValue)
  }
}

async function remove() {
  const confirmed = await askConfirm({
    title: __('Delete “{0}”?', [savedName.value]),
    message: __('Links to this page will stop working.'),
    confirmLabel: __('Delete page'),
    cancelLabel: __('Cancel'),
    returnFocus: () => moreActionsButton.value?.$el?.focus({ preventScroll: true }),
  })
  if (!confirmed || !(await removePage(savedName.value))) return
  // Deleted: mark clean so the route leave guard does not prompt on redirect.
  savedSnapshot.value = snapshotOf(form.value, false)
  toast.success(__('Page deleted'))
  router.replace('/storefront/pages')
}

const moreActions = computed(() => [
  {
    group: __('Page'),
    hideLabel: true,
    options: [
      ...(savedPublished.value
        ? [
            {
              label: __('Unpublish'),
              icon: 'lucide-eye-off',
              disabled: busy.value || isDirty.value,
              onClick: () => togglePublished(false),
            },
          ]
        : []),
      ...(isMobile.value && savedUrl.value
        ? [
            {
              label: savedPublished.value ? __('View on store') : __('Preview on store'),
              icon: 'lucide-external-link',
              onClick: openStorefront,
            },
          ]
        : []),
      ...(savedUrl.value
        ? [
            {
              label: __('Copy link'),
              icon: 'lucide-link',
              onClick: copySavedLink,
            },
          ]
        : []),
    ],
  },
  {
    group: __('Danger'),
    hideLabel: true,
    options: [
      {
        label: __('Delete page'),
        icon: 'lucide-trash-2',
        theme: 'red',
        disabled: busy.value,
        onClick: remove,
      },
    ],
  },
])
</script>

<template>
  <AppPageHeader :title="heading" :back-to="backTarget">
    <template #title>
      <h1 v-if="isMobile" class="min-w-0 truncate text-lg-semibold text-ink-gray-8" dir="auto">
        {{ heading }}
      </h1>
      <template v-else>
        <h1 class="sr-only">{{ heading }}</h1>
        <Breadcrumbs class="min-w-0" :items="breadcrumbs" />
      </template>
      <StatusBadge
        v-if="!isNew && status !== 'loading' && status !== 'error'"
        class="ms-1 shrink-0"
        :status="savedPublished ? 'published' : 'unpublished'"
        :label="savedPublished ? __('Published') : __('Not published')"
      />
      <Button
        v-if="!isNew && savedUrl && status !== 'loading' && status !== 'error'"
        class="shrink-0 max-sm:hidden"
        variant="ghost"
        icon="lucide-external-link"
        :label="savedPublished ? __('View on store') : __('Preview on store')"
        :tooltip="savedPublished ? __('View on store') : __('Preview on store')"
        @click="openStorefront"
      />
    </template>

    <template v-if="status === 'loading'" #actions>
      <Skeleton class="size-7 rounded-4" />
    </template>

    <template v-else-if="status !== 'error'" #actions>
      <span v-if="triedSaving && hasErrors" class="hidden text-p-sm text-ink-red-7 sm:inline" role="alert">
        {{ validationSummary }}
      </span>

      <Dropdown v-if="!isNew" :options="moreActions" align="end">
        <Button ref="moreActionsButton" icon="lucide-ellipsis" :label="__('More actions')" :disabled="busy" />
      </Dropdown>

      <!-- On phones the sticky bottom bar owns Create / Discard / Save so the header never cramps. -->
      <template v-if="isNew">
        <Button
          ref="saveButton"
          class="max-sm:hidden"
          :label="saveLabel"
          variant="solid"
          theme="gray"
          :loading="status === 'saving'"
          :disabled="isUploading"
          @click="save()"
        />
      </template>

      <template v-else-if="isDirty">
        <Button class="max-sm:hidden" :label="__('Discard')" variant="subtle" theme="gray" :disabled="busy" @click="discard" />
        <Button
          v-if="!savedPublished"
          class="max-sm:hidden"
          :label="__('Save and publish')"
          variant="subtle"
          theme="gray"
          :loading="status === 'saving' && savingIntent === 'publish'"
          :disabled="(status === 'saving' && savingIntent !== 'publish') || status === 'toggling' || isUploading"
          @click="save({ publishAfterSave: true })"
        />
        <Button
          ref="saveButton"
          class="max-sm:hidden"
          :label="saveLabel"
          variant="solid"
          theme="gray"
          :loading="status === 'saving' && savingIntent === 'save'"
          :disabled="(status === 'saving' && savingIntent !== 'save') || status === 'toggling' || isUploading"
          @click="save()"
        />
      </template>

      <!-- Clean unpublished page leads with Publish; a live page stays calm and puts Unpublish in More actions. -->
      <Button
        v-else-if="!savedPublished"
        :label="__('Publish')"
        variant="solid"
        theme="gray"
        :loading="status === 'toggling'"
        @click="togglePublished(true)"
      />
    </template>
  </AppPageHeader>

  <PageBody width="wide" :class="{ 'max-sm:pb-44': showMobileActionBar }">
    <!-- Loading skeleton sized to match FormSection headers, editor canvas, Visibility divider, and SEO preview. -->
    <div
      v-if="status === 'loading'"
      class="grid items-start gap-5 lg:grid-cols-[minmax(0,1fr)_20rem]"
      role="status"
      aria-busy="true"
    >
      <span class="sr-only">{{ __('Loading page…') }}</span>
      <div class="min-w-0 space-y-5 lg:col-start-1" aria-hidden="true">
        <div class="space-y-4 rounded-5 border border-outline-gray-1 p-4">
          <div class="space-y-1.5">
            <Skeleton class="h-3.5 w-14 rounded-4" />
            <Skeleton class="h-7 w-full rounded-4" />
          </div>
          <div class="space-y-1.5">
            <Skeleton class="h-3.5 w-20 rounded-4" />
            <Skeleton class="h-[22.375rem] w-full rounded-4" />
          </div>
        </div>
        <div class="rounded-5 border border-outline-gray-1">
          <div class="flex min-h-12 items-center justify-between px-4 py-2.5">
            <Skeleton class="h-4 w-36 rounded-4" />
            <Skeleton class="h-7 w-14 rounded-4" />
          </div>
          <div class="border-t border-outline-gray-1 p-4">
            <Skeleton class="h-[7.875rem] w-full rounded-4" />
          </div>
        </div>
      </div>
      <div class="space-y-5 lg:col-start-2" aria-hidden="true">
        <div class="rounded-5 border border-outline-gray-1">
          <div class="flex min-h-12 items-center px-4 py-2.5">
            <Skeleton class="h-4 w-20 rounded-4" />
          </div>
          <div class="space-y-4 border-t border-outline-gray-1 p-4">
            <div class="space-y-1.5">
              <div class="flex h-8 items-center justify-between gap-3">
                <Skeleton class="h-4 w-28 rounded-4" />
                <Skeleton class="h-4 w-7 rounded-full" />
              </div>
              <Skeleton class="h-[1.0625rem] w-44 rounded-4" />
            </div>
            <div class="flex items-center justify-between border-t border-outline-gray-1 pt-3">
              <Skeleton class="h-4 w-16 rounded-4" />
              <Skeleton class="h-4 w-24 rounded-4" />
            </div>
          </div>
        </div>
        <div class="rounded-5 border border-outline-gray-1">
          <div class="flex min-h-12 items-center justify-between px-4 py-2.5">
            <Skeleton class="h-4 w-20 rounded-4" />
            <Skeleton class="h-7 w-14 rounded-4" />
          </div>
          <div class="border-t border-outline-gray-1 p-4">
            <Skeleton class="h-4.5 w-44 rounded-4" />
          </div>
        </div>
      </div>
    </div>

    <EmptyState
      v-else-if="status === 'error'"
      :icon="loadFailure.icon"
      :title="loadFailure.title"
      :description="loadFailure.description"
    >
      <template #actions>
        <Button
          v-if="loadFailure.retryable"
          variant="subtle"
          theme="gray"
          :label="__('Try again')"
          @click="load(route.params.name)"
        />
        <Button
          :variant="loadFailure.retryable ? 'ghost' : 'subtle'"
          theme="gray"
          :label="__('Back to info pages')"
          :route="backTarget"
        />
      </template>
    </EmptyState>

    <template v-else>
      <p v-if="triedSaving && hasErrors" class="mb-3 text-p-sm text-ink-red-7 sm:hidden" role="alert">
        {{ validationSummary }}
      </p>

      <!-- CSS Grid places Visibility & Page URL beside the editor on desktop and right beneath it
           (before optional Search and sharing) on phones without duplicating any DOM. -->
      <div class="grid items-start gap-5 lg:grid-cols-[minmax(0,1fr)_20rem]">
        <div class="min-w-0 lg:col-start-1">
          <FormSection>
            <div class="space-y-4">
              <FormControl
                ref="titleInput"
                v-model="form.name"
                dir="auto"
                :label="__('Title')"
                required
                :disabled="busy"
                :error="titleError"
                :placeholder="__('Shipping & returns')"
              />

              <RichTextField
                ref="contentField"
                v-model="form.content"
                :label="__('Content')"
                required
                toolbar="article"
                min-height="min-h-48 sm:min-h-80"
                :disabled="busy"
                :error="contentError"
                :placeholder="__('Write the page…')"
                @uploading="onUploadStateChange"
              />
            </div>
          </FormSection>
        </div>

        <aside class="space-y-5 lg:col-start-2 lg:row-span-2 lg:sticky lg:top-5">
          <FormSection :title="__('Visibility')">
            <div class="space-y-4">
              <div class="space-y-1.5">
                <Switch
                  :model-value="isNew ? form.published : savedPublished"
                  size="sm"
                  :disabled="busy || visibilitySwitchLocked"
                  :label="__('Visible on store')"
                  @update:model-value="onVisibilitySwitch"
                />
                <!-- Always rendered outside Switch so toggling dirty state keeps full AA contrast and 0px shift. -->
                <p class="text-p-sm text-ink-gray-6">
                  {{ visibilityNote }}
                </p>
              </div>

              <div v-if="!isNew && form.modified" class="flex items-center justify-between gap-2 border-t border-outline-gray-1 pt-3 text-sm">
                <span class="text-ink-gray-6">{{ __('Last saved') }}</span>
                <time
                  class="tabular-nums text-ink-gray-7"
                  :datetime="form.modified"
                  :title="formatPageTimestamp(form.modified, { withYear: true })"
                >
                  {{ formatPageTimestamp(form.modified) }}
                </time>
              </div>
            </div>
          </FormSection>

          <FormSection :title="__('Page URL')">
            <template #actions>
              <Button
                v-if="!isNew && savedUrl"
                size="sm"
                variant="ghost"
                :icon="copiedUrl ? 'lucide-check' : 'lucide-copy'"
                :label="copiedUrl ? __('Copied') : __('Copy link')"
                :tooltip="copiedUrl ? __('Copied') : __('Copy link')"
                @click="copySavedLink"
              />
              <Button
                v-if="!isNew && savedPublished"
                size="sm"
                variant="subtle"
                theme="gray"
                :label="editingPublishedUrl ? __('Hide') : __('Edit')"
                :aria-label="editingPublishedUrl ? __('Hide page URL editor') : __('Edit page URL')"
                :aria-expanded="editingPublishedUrl"
                :disabled="busy"
                @click="toggleUrlEditor"
              />
            </template>

            <div class="space-y-2.5">
              <!-- Plain selectable text on published pages so it never reads as a disabled input. -->
              <div
                v-if="!isNew && savedPublished && !editingPublishedUrl"
                class="flex flex-wrap items-center gap-1.5"
              >
                <p class="min-w-0 break-all text-start text-sm">
                  <span class="inline-block" dir="ltr">
                    <span class="text-ink-gray-6">{{ urlPrefix }}</span>
                    <span class="text-ink-gray-8">{{ effectiveSlug }}</span>
                  </span>
                </p>
                <Badge v-if="isChangingPublishedUrl" :label="__('Unsaved')" theme="amber" variant="subtle" size="sm" />
              </div>

              <FormControl
                v-else
                ref="routeInput"
                v-model="form.route"
                dir="ltr"
                :disabled="busy"
                :error="routeError"
                :aria-label="__('Page URL slug')"
                :placeholder="derivedSlug || __('shipping-returns')"
                autocapitalize="none"
                autocorrect="off"
                spellcheck="false"
              >
                <template v-if="!routeError" #description>
                  <p class="truncate text-xs" dir="ltr">
                    <span class="text-ink-gray-6">{{ urlPrefix }}</span>
                    <span :class="effectiveSlug ? 'text-ink-gray-8' : 'text-ink-gray-6'">
                      {{ effectiveSlug || __('shipping-returns') }}
                    </span>
                  </p>
                </template>
              </FormControl>

              <!-- Kept outside the editor branch so collapsing never hides an unsaved breaking-link change or error. -->
              <p v-if="!isNew && savedPublished && !editingPublishedUrl && routeError" class="text-p-sm text-ink-red-7" role="alert">
                {{ routeError }}
              </p>
              <p v-else-if="isChangingPublishedUrl && !routeError" class="text-p-sm text-ink-amber-8" role="status">
                {{ __('Changing this URL will break existing links to this page.') }}
              </p>
            </div>
          </FormSection>
        </aside>

        <div class="min-w-0 lg:col-start-1">
          <PageSeoSection
            v-model:meta-title="form.meta_title"
            v-model:meta-description="form.meta_description"
            v-model:og-image="form.og_image"
            v-model:noindex="form.noindex"
            :page-title="form.name"
            :url-prefix="urlPrefix"
            :preview-slug="effectiveSlug"
            :route-invalid="Boolean(validateRouteSlug(form.route))"
            :published="isNew ? form.published : savedPublished"
            :seo-defaults="form.seo_defaults"
            :reset-key="seoResetKey"
            :disabled="busy"
            @uploading="onUploadStateChange"
          />
        </div>
      </div>
    </template>
  </PageBody>

  <!-- Opaque sticky phone action bar anchored to MobileShell's live nav offset (safe-area aware). -->
  <Transition
    enter-active-class="transition-[opacity,transform] duration-200 ease-out motion-reduce:transition-none"
    enter-from-class="opacity-0 translate-y-2"
    leave-active-class="transition-[opacity,transform] duration-150 ease-out motion-reduce:transition-none"
    leave-to-class="opacity-0 translate-y-2"
  >
    <div
      v-if="showMobileActionBar"
      class="fixed inset-x-0 bottom-[var(--toast-offset-bottom,3.5rem)] z-20 flex items-center gap-2 border-t border-outline-gray-1 bg-surface-base px-3 py-2.5 shadow-md sm:hidden"
    >
      <Button
        v-if="!isNew"
        class="flex-1"
        :label="__('Discard')"
        variant="subtle"
        theme="gray"
        :disabled="busy"
        @click="discard"
      />
      <Button
        class="flex-1"
        :label="saveLabel"
        variant="solid"
        theme="gray"
        :loading="status === 'saving'"
        :disabled="status === 'toggling' || isUploading"
        @click="save()"
      />
    </div>
  </Transition>
</template>
