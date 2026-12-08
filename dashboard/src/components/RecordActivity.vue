<script setup>
/**
 * A record's history and team comments, from Frappe's activity timeline.
 * `milestones` are the record's own events, such as an order's payment, merged in by date.
 */
import { computed, ref } from 'vue'
import { call, toast } from 'frappe-ui'
import {
  ActivityTimeline,
  LogItem,
  RecordCommentItem,
  RecordEmailItem,
  addPendingActivity,
  useActivityTimeline,
} from '@framework/ui/ActivityTimeline'
import { CommentComposer } from '@framework/ui/components/Composer'
import { bootValue } from '../data/boot'
import { errorMessage } from '../data/errors'
import { __ } from '../data/translation'

const props = defineProps({
  doctype: { type: String, required: true },
  name: { type: String, required: true },
  visibleTypes: { type: Array, default: () => ['comment', 'email', 'attachment_log'] },
  milestones: { type: Array, default: () => [] },
  placeholder: { type: String, default: () => __('Add a comment. Only your team can see it.') },
})

const user = bootValue('user', '')
const { activities, loading, reload } = useActivityTimeline(props.doctype, props.name, props.visibleTypes)

const milestoneRows = computed(() =>
  props.milestones
    .filter((milestone) => milestone.at)
    .map((milestone) => ({
      type: 'milestone',
      key: `milestone:${milestone.key}`,
      timestamp: milestone.at,
      data: milestone,
    })),
)

const rows = computed(() =>
  [...milestoneRows.value, ...activities.value].sort((a, b) => String(a.timestamp).localeCompare(String(b.timestamp))),
)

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
    timestamp: new Date().toISOString(),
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
    toast.error(errorMessage(error) || __('Could not post the comment'))
  } finally {
    posting.value = false
  }
}
</script>

<template>
  <section>
    <h2 class="text-lg-semibold text-ink-gray-8">{{ __('Activity') }}</h2>
    <div class="mt-3">
      <ActivityTimeline :activities="rows" :loading="loading">
        <template #item-comment="{ activity }">
          <RecordCommentItem :comment="activity" :user="user" @changed="reload" />
        </template>
        <template #item-email="{ activity }">
          <RecordEmailItem :email="activity" :doctype="doctype" :name="name" :user="user" @changed="reload" />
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
          <p class="py-2 text-base text-ink-gray-5">{{ __('No comments or emails yet.') }}</p>
        </template>
      </ActivityTimeline>
    </div>
    <div class="mt-4 overflow-hidden rounded-5 border border-outline-gray-2">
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
