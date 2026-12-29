<script setup>
// Record history and team comments from Frappe's activity timeline, merged with record milestones by date.
import { computed, reactive, ref, watch } from 'vue'
import { Button, dayjs, toast } from 'frappe-ui'
import {
  ActivityTimeline,
  LogItem,
  RecordCommentItem,
  RecordEmailItem,
} from '@framework/ui/ActivityTimeline'
import { DotIcon } from '@framework/ui/components/ActivityTimeline/icons.ts'
import { CommentComposer } from '@framework/ui/components/Composer'
import { useMethodAction, useMethodRead, wasAborted } from '../data/api'
import { bootValue } from '../data/boot'
import { errorMessage } from '../data/errors'
import { __ } from '../data/translation'
import PriceUpdateItem from './PriceUpdateItem.vue'

const props = defineProps({
  doctype: { type: String, required: true },
  name: { type: String, required: true },
  visibleTypes: { type: Array, default: () => ['comment', 'email', 'attachment_log'] },
  milestones: { type: Array, default: () => [] },
  placeholder: { type: String, default: () => __('Add a comment. Only your team can see it.') },
  emptyLabel: { type: String, default: () => __('No comments yet.') },
})

const zone = bootValue('system_time_zone', '')
function localTime(row) {
  if (!zone || !/^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}(\.\d+)?$/.test(row.timestamp)) return row
  return { ...row, timestamp: dayjs.tz(row.timestamp, zone).toISOString() }
}

const user = bootValue('user', '')

// Quiet read so failures render inline beside already-loaded milestones without a duplicate toast.
const timelineRequest = useMethodRead('frappe.desk.form.activity.get_activity_timeline', {
  params: () => ({ doctype: props.doctype, name: props.name, visible_types: props.visibleTypes }),
  refetch: true,
  quiet: true,
})
const moreEmailsAction = useMethodAction('frappe.desk.form.activity.get_more_email_activities', { quiet: true })
const addCommentAction = useMethodAction('frappe.desk.form.utils.add_comment', { quiet: true })

const olderEmails = ref([])
const hasMoreEmails = ref(false)
const pendingComments = ref([])

watch(
  () => timelineRequest.data,
  (data) => {
    hasMoreEmails.value = Boolean(data?.has_more_emails)
    if (!data?.activities) return
    const loadedKeys = new Set(data.activities.map((row) => row.key))
    olderEmails.value = olderEmails.value.filter((row) => !loadedKeys.has(row.key))
    pendingComments.value = pendingComments.value.filter((row) => !row.resolvedKey || !loadedKeys.has(row.resolvedKey))
  },
)

watch(
  () => [props.doctype, props.name],
  () => {
    olderEmails.value = []
    pendingComments.value = []
  },
)

const activities = computed(() => [
  ...(timelineRequest.data?.activities ?? []),
  ...olderEmails.value,
  ...pendingComments.value,
])
const loading = computed(() => timelineRequest.loading)
const failed = computed(() => Boolean(timelineRequest.error) && !timelineRequest.loading)
const reload = () => timelineRequest.reload()

const paginate = reactive({
  hasNextPage: computed(() => hasMoreEmails.value),
  isFetchingNextPage: computed(() => moreEmailsAction.loading),
  // A page that lands after the record changed belongs to the old record, so it is dropped.
  async fetchNextPage() {
    if (moreEmailsAction.loading || !hasMoreEmails.value) return
    const { doctype, name } = props
    const loadedEmailCount = activities.value.filter((row) => row.type === 'email' && !row.from_record).length
    let response
    try {
      response = await moreEmailsAction.submit({ doctype, name, start: loadedEmailCount })
    } catch (error) {
      if (!wasAborted(error)) toast.error(errorMessage(error))
      return
    }
    if (doctype !== props.doctype || name !== props.name) return
    if (response?.activities?.length) olderEmails.value = [...olderEmails.value, ...response.activities]
    hasMoreEmails.value = Boolean(response?.has_more_emails)
  },
  isPagedRow: (row) => !row.from_record && row.type === 'email',
  loadMore: { position: 'inline', icon: 'lucide-chevrons-up' },
})

const toTimestamp = (value) => dayjs(value).format('YYYY-MM-DD HH:mm:ss')

const milestoneRows = computed(() =>
  props.milestones
    .filter((milestone) => milestone.at)
    .map((milestone) => ({
      type: 'milestone',
      key: `milestone:${milestone.key}`,
      timestamp: toTimestamp(milestone.at),
      data: milestone,
    })),
)

const isPriceUpdate = (row) =>
  row.type === 'comment' && /^(<p>)?Bulk pricing by .+ created, .+ updated,/.test(row.data.content)
const asPriceUpdate = (row) => (isPriceUpdate(row) ? { ...row, type: 'price_update' } : row)

const rows = computed(() =>
  [...milestoneRows.value, ...activities.value.map(asPriceUpdate)]
    .map(localTime)
    .sort((a, b) => dayjs(a.timestamp).valueOf() - dayjs(b.timestamp).valueOf()),
)

// Store emails go out from the shop's account, so replying answers recipients rather than the shop.
const replyAs = (email) => (email.data.deliveryStatus ? bareAddress(email.data.sender) : user)
const bareAddress = (sender) => sender?.match(/<([^>]+)>/)?.[1] ?? sender

function asLog(activity) {
  const { label, detail } = activity.data
  return { ...activity, type: 'log', data: { name: activity.key, text: detail ? `${label} · ${detail}` : label } }
}

// A page that writes the record itself asks for the new rows.
defineExpose({ reload })

const draft = ref('')
const composer = ref(null)
const posting = ref(false)
let pendingSeq = 0

async function postComment({ body }) {
  posting.value = true
  const content = body
  const pendingKey = `pending:${++pendingSeq}`
  const pendingRow = {
    type: 'comment',
    key: pendingKey,
    pending: true,
    timestamp: (zone ? dayjs().tz(zone) : dayjs()).format('YYYY-MM-DD HH:mm:ss'),
    author: { email: user, fullname: bootValue('user_full_name', user) },
    data: { name: '', content },
  }
  pendingComments.value = [...pendingComments.value, pendingRow]
  composer.value?.reset()
  try {
    const comment = await addCommentAction.submit({
      reference_doctype: props.doctype,
      reference_name: props.name,
      content,
      comment_email: user,
      comment_by: bootValue('user_full_name', user),
    })
    if (comment?.name) {
      pendingRow.resolvedKey = `comment:${comment.name}`
    } else {
      pendingComments.value = pendingComments.value.filter((row) => row.key !== pendingKey)
    }
    reload()
  } catch (error) {
    pendingComments.value = pendingComments.value.filter((row) => row.key !== pendingKey)
    draft.value = content
    toast.error(__('Could not post your comment. Try again.'), { description: errorMessage(error) })
  } finally {
    posting.value = false
  }
}
</script>

<template>
  <section>
    <h2 class="text-lg-semibold text-ink-gray-8">{{ __('Activity') }}</h2>
    <div class="mt-3">
      <!-- Beside the feed, not instead of it: milestones and rows already loaded stay readable. -->
      <div v-if="failed" class="mb-3 flex items-center justify-between gap-3 rounded-5 border border-outline-gray-1 px-4 py-3" role="alert">
        <p class="text-base text-ink-gray-7">
          {{ activities.length ? __('Could not refresh the activity. Showing what loaded last.') : __('Could not load the activity.') }}
        </p>
        <Button :label="__('Try again')" @click="reload" />
      </div>
      <ActivityTimeline v-if="!failed || rows.length" :activities="rows" :loading="loading" :paginate="paginate">
        <template #item-comment="{ activity }">
          <RecordCommentItem :comment="activity" :user="user" @changed="reload" />
        </template>
        <template #icon-price_update>
          <DotIcon class="text-ink-gray-3" />
        </template>
        <template #item-price_update="{ activity }">
          <PriceUpdateItem :activity="activity" />
        </template>
        <template #item-email="{ activity }">
          <RecordEmailItem :email="activity" :doctype="doctype" :name="name" :user="replyAs(activity)" @changed="reload" />
        </template>
        <template #icon-milestone="{ activity }">
          <span
            class="flex size-6 items-center justify-center rounded-full bg-surface-gray-2 text-ink-gray-6"
            aria-hidden="true"
          >
            <span :class="[activity.data.icon || 'lucide-circle-check', 'size-3.5']" />
          </span>
        </template>
        <template #item-milestone="{ activity }">
          <LogItem :activity="asLog(activity)" />
        </template>
        <template #empty>
          <p class="py-2 text-base text-ink-gray-5">{{ emptyLabel }}</p>
        </template>
      </ActivityTimeline>
    </div>
    <!-- An empty, unfocused box is one line tall with no Comment row, so it does not read as a blank panel; it opens up on focus. -->
    <div
      class="mt-4 overflow-hidden rounded-5 border border-outline-gray-2"
      :class="draft ? '' : '[&:not(:focus-within)_.composer-body>:first-child]:pb-2 [&:not(:focus-within)_.composer-body>:first-child]:pt-2.5 [&:not(:focus-within)_.mt-auto>.border-t]:hidden'"
    >
      <CommentComposer
        ref="composer"
        v-model="draft"
        :placeholder="placeholder"
        :submit-label="__('Comment')"
        :submitting="posting"
        :toolbar="[]"
        @submit="postComment"
      />
    </div>
  </section>
</template>
