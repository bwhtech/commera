<script setup>
/**
 * A record's history and team comments, from Frappe's activity timeline.
 * `milestones` are the record's own events, such as an order's payment, merged in by date.
 */
import { computed, ref } from 'vue'
import { Button, call, dayjs, getCachedResource, toast } from 'frappe-ui'
import {
  ActivityTimeline,
  LogItem,
  RecordCommentItem,
  RecordEmailItem,
  addPendingActivity,
  useActivityTimeline,
} from '@framework/ui/ActivityTimeline'
import { DotIcon } from '@framework/ui/components/ActivityTimeline/icons.ts'
import { CommentComposer } from '@framework/ui/components/Composer'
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
const { activities, loading, reload, paginate } = useActivityTimeline(props.doctype, props.name, props.visibleTypes)

// The composable swallows read errors, so the failure is read off its cached resource. The key
// mirrors useActivityTimeline's own `activities:<doctype>:<name>:<visible types>`.
const timeline = getCachedResource(`activities:${props.doctype}:${props.name}:${JSON.stringify(props.visibleTypes)}`)
const failed = computed(() => Boolean(timeline?.error) && !timeline.loading)

// Some steps carry only a date: as a full timestamp they sort and read "x days ago" like the rest.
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

// A stable sort keeps same-moment milestones in the order the record lists them.
const rows = computed(() =>
  [...milestoneRows.value, ...activities.value.map(asPriceUpdate)]
    .map(localTime)
    .sort((a, b) => dayjs(a.timestamp).valueOf() - dayjs(b.timestamp).valueOf()),
)

// The shared reply answers the sender unless the session user sent it, but a store email goes out
// from the shop's account: replying to one of those must answer its recipients, not the shop.
// The sender reads "Team Summer <hello@shop>", and the shared reply compares bare addresses.
const replyAs = (email) => (email.data.deliveryStatus ? bareAddress(email.data.sender) : user)
const bareAddress = (sender) => sender?.match(/<([^>]+)>/)?.[1] ?? sender

// Drawn as Frappe's own log rows, so a milestone reads and dates itself like the rest of the feed.
function asLog(activity) {
  const { label, detail } = activity.data
  return { ...activity, type: 'log', data: { name: activity.key, text: detail ? `${label} · ${detail}` : label } }
}

const draft = ref('')
const composer = ref(null)
const posting = ref(false)

async function postComment({ body }) {
  posting.value = true
  const content = body
  const pending = addPendingActivity(props.doctype, props.name, {
    type: 'comment',
    timestamp: (zone ? dayjs().tz(zone) : dayjs()).format('YYYY-MM-DD HH:mm:ss'),
    author: { email: user, fullname: bootValue('user_full_name', user) },
    data: { name: '', content },
  })
  composer.value?.reset()
  try {
    const comment = await call('frappe.desk.form.utils.add_comment', {
      reference_doctype: props.doctype,
      reference_name: props.name,
      content,
      comment_email: user,
      comment_by: bootValue('user_full_name', user),
    })
    comment?.name ? pending.resolve(`comment:${comment.name}`) : pending.drop()
    reload()
  } catch (error) {
    pending.drop()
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
      <ActivityTimeline :activities="rows" :loading="loading" :paginate="paginate">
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
          <p v-if="!failed" class="py-2 text-base text-ink-gray-5">{{ emptyLabel }}</p>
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
