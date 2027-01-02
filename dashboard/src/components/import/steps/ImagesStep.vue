<script setup>
import { computed, onMounted, ref } from 'vue'
import { Badge, Button, Progress, Select, Spinner, TabButtons, toast, useFileUpload } from 'frappe-ui'
import { beginPhase, canChangeStep, endPhase, imp, importParams, isCurrentImport } from '../../../data/importFlow'
import { manyPhotoGroupsTip, photoCount, photoGroupKind, photoGroupsHavePhoto, photoGroupsNeedPhoto } from '../../../data/importCounts'
import { useAdminAction, trySubmit } from '../../../data/api'
import { uploadErrorMessage } from '../../../data/errors'
import { storeExamples } from '../../../data/categoryExamples'
import CoachTip from '../CoachTip.vue'
import ToneBadge from '../ToneBadge.vue'
import EmptyState from '../../EmptyState.vue'
import { __ } from '../../../data/translation'
import { useIsMobile } from '../../../utils/useIsMobile'

const { upload } = useFileUpload()
const matchAction = useAdminAction('imports.match_import_images')

// A phone has no drag: its drop zone names the button a thumb taps instead.
const isMobile = useIsMobile()

const uploading = computed(() => imp.phase === 'uploading')
const chosenCount = ref(0)
const doneCount = ref(0)

const bulkInput = ref(null)
const groupInput = ref(null)
const activeGroupKey = ref('')

const groups = computed(() => imp.imageMatch?.groups ?? [])

// Split around the placeholder so the example file name keeps its own color inside one translated sentence.
const { photoProduct, photoColor, photoFile } = storeExamples
const matchExample = __('We match each file to a product by its name, so {0} lands on {1} in {2}.', {
  1: photoProduct,
  2: photoColor,
}).split('{0}')

// A product with no colors is one group, named by its title alone.
const groupName = (group) => [group.title, group.color].filter(Boolean).join(' · ')

function assignedPhotos(key) {
  return imp.imageAssignments[key] ?? []
}

const assignedFileUrls = computed(() => new Set(Object.values(imp.imageAssignments).flat()))
const unplacedFiles = computed(() => imp.imageFiles.filter((file) => !assignedFileUrls.value.has(file.file_url)))
const groupsWithPhoto = computed(() => groups.value.filter((group) => assignedPhotos(group.key).length).length)
const groupKind = computed(() => photoGroupKind(groups.value))

// Every row skipped: no product will be made, so there is nothing a photo could land on, and the
// step says so instead of a "0 of 0" count and a drop zone whose photos could never match.
const hasNothingToPhotograph = computed(() => !imp.counts.ready)

const groupOptions = computed(() => [
  { label: __('Leave unmatched'), value: '' },
  ...groups.value.map((group) => ({ label: groupName(group), value: group.key })),
])

// A merchant's manual pick beats the file-name match, so re-running the match after another
// upload never drags a photo back off the product they put it on by hand.
function rebuildAssignments() {
  const assignments = {}
  const add = (key, fileUrl) => {
    if (!assignments[key]) assignments[key] = []
    assignments[key].push(fileUrl)
  }
  // A pick made under an earlier column mapping may name a group that no longer exists.
  const groupKeys = new Set(groups.value.map((group) => group.key))
  for (const match of imp.imageMatch?.matched ?? []) {
    if (imp.imageChoices[match.file_url] && groupKeys.has(imp.imageChoices[match.file_url])) continue
    add(match.key, match.file_url)
  }
  for (const [fileUrl, key] of Object.entries(imp.imageChoices)) {
    if (key && groupKeys.has(key)) add(key, fileUrl)
  }
  imp.imageAssignments = assignments
}

// Called with the ticket of an upload already in flight, so the match after it does not need a
// second phase; on its own (on mount) it takes one, which keeps Continue shut until the groups land.
async function matchUploadedFiles(uploadTicket = null) {
  const ticket = uploadTicket ?? beginPhase('matching')
  if (ticket === null) return
  const matched = await trySubmit(matchAction, { ...importParams(), image_files: imp.imageFiles })
  if (matched && isCurrentImport(ticket)) {
    imp.imageMatch = matchAction.data
    rebuildAssignments()
  }
  if (!uploadTicket) endPhase(ticket)
}

async function addFiles(files, groupKey = '') {
  if (!files.length) return
  const ticket = beginPhase('uploading')
  if (ticket === null) return
  chosenCount.value = files.length
  doneCount.value = 0

  const uploadedFiles = []
  for (const file of files) {
    try {
      // Public: these are storefront product photos, not access-controlled files.
      const result = await upload(file, { private: false })
      // The dialog was reset under this loop: the rest of the batch belongs to a flow that is gone.
      if (!isCurrentImport(ticket)) return
      uploadedFiles.push({ file_name: result.file_name, file_url: result.file_url })
      if (groupKey) imp.imageChoices[result.file_url] = groupKey
      // Counted inside the try: a file that failed is not one of "8 of 8 uploaded".
      doneCount.value += 1
    } catch (error) {
      if (!isCurrentImport(ticket)) return
      const description = uploadErrorMessage(error)
      if (description) toast.error(__('Could not upload {0}', [file.name]), { description })
    }
  }

  imp.imageFiles.push(...uploadedFiles)
  if (uploadedFiles.length) await matchUploadedFiles(ticket)
  endPhase(ticket)
}

function setAssignment(fileUrl, key) {
  imp.imageChoices[fileUrl] = key
  rebuildAssignments()
}

function onBulkFilesPicked(event) {
  const files = [...(event.target.files ?? [])]
  event.target.value = ''
  addFiles(files)
}

function onDrop(event) {
  addFiles([...(event.dataTransfer?.files ?? [])])
}

function chooseGroupFiles(key) {
  activeGroupKey.value = key
  groupInput.value.click()
}

function onGroupFilesPicked(event) {
  const files = [...(event.target.files ?? [])]
  event.target.value = ''
  addFiles(files, activeGroupKey.value)
}

onMounted(() => {
  if (!imp.imageMatch && !hasNothingToPhotograph.value) matchUploadedFiles()
})
</script>

<template>
  <div class="space-y-6">
    <input ref="bulkInput" type="file" accept="image/*" multiple hidden @change="onBulkFilesPicked" />
    <input ref="groupInput" type="file" accept="image/*" multiple hidden @change="onGroupFilesPicked" />

    <div class="flex flex-col items-start gap-3 sm:flex-row sm:gap-4">
      <div class="min-w-0 flex-1">
        <h2 class="text-lg-semibold text-ink-gray-9">{{ __('Add product photos') }}</h2>
        <!-- Advice about photos is beside the point when nothing can take one; the empty state says why. -->
        <p v-if="!hasNothingToPhotograph" class="mt-1 text-p-base text-ink-gray-6">
          {{ __('Products sell far better with a photo. You can also skip this and add them from each product page later.') }}
        </p>
      </div>
      <!-- The tabs are unbreakable content, wider than the dialog body on a phone.
           Scroll the strip in place rather than letting it push the body. -->
      <TabButtons
        v-if="!hasNothingToPhotograph"
        v-model="imp.imagesMode"
        class="max-w-full overflow-x-auto sm:shrink-0 sm:overflow-visible"
        :options="[
          { label: __('Several at once'), value: 'bulk' },
          { label: __('One by one'), value: 'each' },
        ]"
      />
    </div>

    <div v-if="imp.phase === 'matching'" class="flex items-center gap-3 text-base text-ink-gray-6">
      <Spinner class="size-4" />
      {{ __('Reading your products…') }}
    </div>

    <div v-if="hasNothingToPhotograph" class="rounded-5 border border-outline-gray-1">
      <EmptyState
        compact
        icon="lucide-image-off"
        :title="__('No products to add photos to')"
        :description="__('Every row in your file is skipped. Review shows what to fix in each one.')"
      />
    </div>

    <!-- A: a folder of files, matched on the product and colour in each name -->
    <template v-else-if="imp.imagesMode === 'bulk'">
      <div
        v-if="uploading"
        class="rounded-5 border border-outline-gray-1 p-4"
      >
        <div class="flex items-center gap-3">
          <Spinner class="size-4" />
          <span class="text-base text-ink-gray-8">
            {{ matchAction.loading ? __('Matching photos to your products…') : __('Uploading photos') }}
          </span>
          <span class="ms-auto text-sm tabular-nums text-ink-gray-6">{{ __('{0} of {1} uploaded', [doneCount, chosenCount]) }}</span>
        </div>
        <Progress :value="Math.round((doneCount / chosenCount) * 100)" size="sm" class="mt-3" />
      </div>

      <div
        v-else-if="!imp.imageFiles.length"
        class="flex flex-col items-center justify-center rounded-5 border-2 border-dashed border-outline-gray-2 bg-surface-gray-1 px-6 py-12 text-center"
        @dragover.prevent
        @drop.prevent="onDrop"
      >
        <div class="flex size-11 items-center justify-center rounded-full bg-surface-base text-ink-gray-6 shadow-sm">
          <span class="lucide-images size-5" aria-hidden="true" />
        </div>
        <p class="mt-3 text-base text-ink-gray-7">{{ isMobile ? __('Choose your photos') : __('Drop your photos here') }}</p>
        <p class="mt-1 max-w-md text-p-sm text-ink-gray-6">
          {{ matchExample[0] }}<span class="whitespace-nowrap text-ink-gray-7">{{ photoFile }}-1.jpg</span>{{ matchExample[1] }}
        </p>
        <Button
          class="mt-3"
          variant="solid"
          theme="gray"
          :label="__('Browse photos')"
          :disabled="!canChangeStep"
          @click="bulkInput.click()"
        />
      </div>

      <template v-else>
        <p class="text-p-base tabular-nums text-ink-gray-7">
          {{ __('{0} of {1} photos matched.', [assignedFileUrls.size, imp.imageFiles.length]) }}
          <span v-if="groups.length - groupsWithPhoto" class="text-ink-gray-6">
            {{ photoGroupsNeedPhoto(groups.length - groupsWithPhoto, groups.length, groupKind) }}
          </span>
        </p>

        <div v-if="unplacedFiles.length" class="rounded-5 border border-outline-gray-1">
          <div class="flex items-center gap-2 border-b border-outline-gray-1 px-4 py-3">
            <span class="text-base-semibold text-ink-gray-8">{{ __('Files we could not place') }}</span>
            <!-- Gray: amber-7 on amber-2 is 3.55:1 in light mode, and the heading already says these need a pick. -->
            <Badge class="tabular-nums" :label="String(unplacedFiles.length)" theme="gray" variant="subtle" />
          </div>
          <div v-scroll-fade class="max-h-72 divide-y divide-outline-gray-1 overflow-y-auto">
            <!-- Stacked below sm so the file name keeps its width next to the picker. -->
            <div
              v-for="file in unplacedFiles"
              :key="file.file_url"
              class="flex flex-col gap-2 px-4 py-3 sm:flex-row sm:items-center sm:gap-3"
            >
              <div class="flex min-w-0 flex-1 items-center gap-3">
                <img
                  :src="file.file_url"
                  alt=""
                  class="size-10 shrink-0 rounded-4 border border-outline-gray-1 object-cover"
                />
                <div class="min-w-0 flex-1 truncate text-base text-ink-gray-7">{{ file.file_name }}</div>
              </div>
              <Select
                :model-value="imp.imageChoices[file.file_url] ?? ''"
                :options="groupOptions"
                class="w-full sm:w-64 sm:shrink-0"
                @update:model-value="(key) => setAssignment(file.file_url, key)"
              />
            </div>
          </div>
        </div>

        <Button icon-left="lucide-plus" :label="__('Add more photos')" :disabled="!canChangeStep" @click="bulkInput.click()" />
      </template>

      <CoachTip
        :title="__('File names do the matching')"
        :text="__('Name each photo after the product and its color, like {0}, and add -1, -2, -3 for extra shots. The first photo for a color becomes its main photo.', [`${photoFile}.jpg`])"
      />
    </template>

    <!-- B: one product colour at a time -->
    <template v-else>
      <!-- Below sm the bar takes a row of its own: beside a long mixed-batch count it shrank to a
           44px stub. -->
      <div class="flex flex-wrap items-center gap-3 rounded-4 border border-outline-gray-1 bg-surface-gray-1 px-3 py-2.5">
        <span class="text-base tabular-nums text-ink-gray-7">{{ photoGroupsHavePhoto(groupsWithPhoto, groups.length, groupKind) }}</span>
        <Progress
          v-if="groups.length"
          :value="Math.round((groupsWithPhoto / groups.length) * 100)"
          size="sm"
          class="flex-1 max-sm:basis-full sm:max-w-56"
        />
      </div>

      <div v-if="groups.length" class="overflow-hidden rounded-5 border border-outline-gray-1">
        <div class="divide-y divide-outline-gray-1">
          <!-- Below sm the badge and the action go under the product: beside it they left the title
               50px, and two tees in different colors could not be told apart. From sm one row again. -->
          <div
            v-for="group in groups"
            :key="group.key"
            class="flex flex-col gap-3 px-4 py-3 sm:flex-row sm:items-center"
          >
            <div class="flex min-w-0 flex-1 items-center gap-3">
              <div class="flex shrink-0 gap-1">
                <img
                  v-for="fileUrl in assignedPhotos(group.key).slice(0, 3)"
                  :key="fileUrl"
                  :src="fileUrl"
                  alt=""
                  class="size-12 rounded-4 border border-outline-gray-1 object-cover"
                />
                <div
                  v-if="!assignedPhotos(group.key).length"
                  class="flex size-12 items-center justify-center rounded-4 border border-dashed border-outline-gray-2 text-ink-gray-4"
                >
                  <span class="lucide-image-off size-4" aria-hidden="true" />
                </div>
              </div>
              <!-- min-w-0 lets the name wrap (below sm) or truncate (from sm) inside the row, instead of
                   holding the row at the name's full width. -->
              <div class="min-w-0">
                <div class="break-words text-base text-ink-gray-8 sm:truncate">{{ group.title }}</div>
                <div v-if="group.color" class="break-words text-sm text-ink-gray-6 sm:truncate">{{ group.color }}</div>
              </div>
            </div>
            <div class="flex shrink-0 items-center gap-3 max-sm:justify-between">
              <ToneBadge
                v-if="assignedPhotos(group.key).length"
                class="tabular-nums"
                tone="ready"
                :label="photoCount(assignedPhotos(group.key).length)"
              />
              <!-- The words go in the slot, not in `label`: Button makes `label` its aria-label, and
                   five buttons all named "Upload" do not say which product each one is for. -->
              <Button
                class="ms-auto"
                :variant="assignedPhotos(group.key).length ? 'subtle' : 'solid'"
                theme="gray"
                :disabled="!canChangeStep"
                icon-left="lucide-upload"
                :aria-label="assignedPhotos(group.key).length ? __('Add more photos to {0}', [groupName(group)]) : __('Upload photos for {0}', [groupName(group)])"
                @click="chooseGroupFiles(group.key)"
              >
                {{ assignedPhotos(group.key).length ? __('Add more') : __('Upload') }}
              </Button>
            </div>
          </div>
        </div>
      </div>

      <CoachTip
        v-if="groups.length >= 10"
        icon="lucide-clock"
        :title="__('Many products to go')"
        :text="manyPhotoGroupsTip(groups.length, groupKind)"
      />
    </template>
  </div>
</template>
