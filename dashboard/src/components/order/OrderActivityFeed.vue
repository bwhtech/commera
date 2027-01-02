<script setup>
import { computed, ref } from 'vue'
import { Avatar, Button, Dropdown, Textarea, dayjs, toast } from 'frappe-ui'
import { useMethodAction, useMethodRead } from '../../data/api'
import { bootValue } from '../../data/boot'
import { errorMessage } from '../../data/errors'
import { initialOf, moneyIn } from '../../data/format'
import { __ } from '../../data/translation'
import { whenTime } from './fulfilmentView'

/**
 * The order's Activity timeline, newest first: team comment composer on top,
 * team comment cards, customer emails, payments in green, and fulfilment events.
 */
const props = defineProps({
  order: { type: Object, required: true },
})

const LIMIT = 8
const userEmail = bootValue('user', '')
const userFullName = bootValue('user_full_name', userEmail || 'Team')

const timelineRequest = useMethodRead('frappe.desk.form.activity.get_activity_timeline', {
  params: () => ({ doctype: 'Sales Order', name: props.order.name, visible_types: ['comment', 'email'] }),
  refetch: true,
  quiet: true,
})
const activities = computed(() => timelineRequest.data?.activities ?? [])
const reload = () => timelineRequest.reload()
const addCommentAction = useMethodAction('frappe.desk.form.utils.add_comment', { quiet: true })
const deleteCommentAction = useMethodAction('frappe.client.delete', { quiet: true })

const draft = ref('')
const focused = ref(false)
const posting = ref(false)
const showAll = ref(false)
const open = computed(() => focused.value || draft.value.length > 0)

const TONE = { green: 'bg-surface-green-2 text-ink-green-7' }

// Literal class names keep Tailwind from purging icons that only originate in Python timeline logs.
const EVENT_ICONS = {
  'lucide-ban': 'lucide-ban',
  'lucide-banknote': 'lucide-banknote',
  'lucide-circle-check': 'lucide-circle-check',
  'lucide-circle-dashed': 'lucide-circle-dashed',
  'lucide-circle-dot': 'lucide-circle-dot',
  'lucide-circle-pause': 'lucide-circle-pause',
  'lucide-circle-play': 'lucide-circle-play',
  'lucide-mail': 'lucide-mail',
  'lucide-map-pin': 'lucide-map-pin',
  'lucide-package-check': 'lucide-package-check',
  'lucide-package-minus': 'lucide-package-minus',
  'lucide-package-open': 'lucide-package-open',
  'lucide-package-plus': 'lucide-package-plus',
  'lucide-phone': 'lucide-phone',
  'lucide-printer': 'lucide-printer',
  'lucide-rotate-ccw': 'lucide-rotate-ccw',
  'lucide-shopping-bag': 'lucide-shopping-bag',
  'lucide-split': 'lucide-split',
  'lucide-truck': 'lucide-truck',
  'lucide-undo-2': 'lucide-undo-2',
}

function htmlToPlainText(html) {
  if (!html) return ''
  return String(html)
    .replace(/<br\s*\/?>/gi, '\n')
    .replace(/<\/(p|div|li)>/gi, '\n')
    .replace(/<[^>]*>/g, '')
    .replace(/&nbsp;/g, ' ')
    .replace(/&amp;/g, '&')
    .replace(/&lt;/g, '<')
    .replace(/&gt;/g, '>')
    .replace(/&quot;/g, '"')
    .replace(/\n{3,}/g, '\n\n')
    .trim()
}

const timelineEvents = computed(() => {
  const rows = []

  for (const event of props.order.fulfilment_events ?? []) {
    rows.push({
      id: event.id,
      kind: 'event',
      at: event.at,
      ts: dayjs(event.at).valueOf() || 0,
      text: event.text,
      detail: event.detail || null,
      icon: event.icon || 'lucide-circle-dot',
      tone: event.tone || null,
    })
  }

  for (const refund of props.order.refunds ?? []) {
    rows.push({
      id: `refund:${refund.name}`,
      kind: 'event',
      at: refund.date,
      ts: dayjs(refund.date).valueOf() || 0,
      text: __('Refunded · {0}', [moneyIn(refund.amount, props.order.currency)]),
      icon: 'lucide-rotate-ccw',
    })
  }

  for (const step of props.order.progress ?? []) {
    if ((step.key === 'cancelled' || step.key === 'returned') && step.at) {
      rows.push({
        id: `step:${step.key}`,
        kind: 'event',
        at: step.at,
        ts: dayjs(step.at).valueOf() || 0,
        text: step.label,
        icon: step.key === 'cancelled' ? 'lucide-ban' : 'lucide-undo-2',
      })
    }
  }

  for (const activity of activities.value ?? []) {
    if (activity.type === 'comment') {
      const text = htmlToPlainText(activity.data?.content)
      if (!text) continue
      rows.push({
        id: activity.key || `comment:${activity.data?.name}`,
        commentName: activity.data?.name,
        kind: 'comment',
        at: activity.timestamp,
        ts: dayjs(activity.timestamp).valueOf() || 0,
        author: activity.author?.fullname || activity.author?.email || __('Team'),
        authorEmail: activity.author?.email || '',
        text,
      })
    } else if (activity.type === 'email') {
      const subject = activity.data?.subject || __('Email sent')
      rows.push({
        id: activity.key || `email:${activity.data?.name}`,
        kind: 'event',
        at: activity.timestamp,
        ts: dayjs(activity.timestamp).valueOf() || 0,
        text: subject,
        icon: 'lucide-mail',
      })
    }
  }

  return rows.sort((a, b) => b.ts - a.ts)
})

const visibleEvents = computed(() =>
  showAll.value ? timelineEvents.value : timelineEvents.value.slice(0, LIMIT),
)

async function postComment() {
  const text = draft.value.trim()
  if (!text || posting.value) return
  posting.value = true
  try {
    await addCommentAction.submit({
      reference_doctype: 'Sales Order',
      reference_name: props.order.name,
      content: text,
      comment_email: userEmail,
      comment_by: userFullName,
    })
    draft.value = ''
    focused.value = false
    await reload()
  } catch (error) {
    toast.error(__('Could not post your comment. Try again.'), { description: errorMessage(error) })
  } finally {
    posting.value = false
  }
}

async function deleteComment(event) {
  if (!event.commentName) return
  try {
    await deleteCommentAction.submit({ doctype: 'Comment', name: event.commentName })
    toast.success(__('Comment deleted'))
    await reload()
  } catch (error) {
    toast.error(__('Could not delete comment'), { description: errorMessage(error) })
  }
}

const commentMenu = (event) => [
  { label: __('Delete comment'), icon: 'lucide-trash-2', theme: 'red', onClick: () => deleteComment(event) },
]
</script>

<template>
  <section aria-labelledby="activity-title">
    <h2 id="activity-title" class="text-lg font-semibold text-ink-gray-9">{{ __('Activity') }}</h2>

    <div class="mt-3 flex items-start gap-3">
      <Avatar :label="userFullName" size="md" class="mt-1 shrink-0">
        <span class="flex size-full items-center justify-center">{{ initialOf(userFullName) }}</span>
      </Avatar>
      <div class="min-w-0 flex-1">
        <Textarea
          v-model="draft"
          class="resize-none placeholder:text-ink-gray-6 [&_textarea]:resize-none [&_textarea::placeholder]:text-ink-gray-6"
          variant="outline"
          :rows="open ? 3 : 1"
          :placeholder="__('Add a comment. Only your team sees it.')"
          :aria-label="__('Add a comment')"
          @focus="focused = true"
          @blur="focused = false"
          @keydown.meta.enter.prevent="postComment"
          @keydown.ctrl.enter.prevent="postComment"
        />
        <div v-if="open" class="mt-2 flex items-center justify-between gap-3">
          <p class="text-xs text-ink-gray-5">{{ __('Ctrl + Enter to post') }}</p>
          <div class="flex gap-2">
            <Button v-if="draft" variant="ghost" :label="__('Discard')" @click="draft = ''" />
            <Button
              variant="subtle"
              :label="__('Comment')"
              :loading="posting"
              :disabled="!draft.trim()"
              @click="postComment"
            />
          </div>
        </div>
      </div>
    </div>

    <div
      v-if="timelineRequest.error"
      role="alert"
      class="mt-4 flex flex-wrap items-center gap-2 rounded-4 bg-surface-amber-1 px-3 py-2"
    >
      <span class="lucide-triangle-alert size-4 shrink-0 text-ink-amber-6" aria-hidden="true" />
      <p class="min-w-0 flex-1 text-p-sm text-ink-amber-7">
        {{ __('Could not load team comments and emails. Fulfilment events are still shown.') }}
      </p>
      <Button
        size="sm"
        variant="outline"
        :label="__('Try again')"
        :loading="timelineRequest.loading"
        @click="timelineRequest.reload()"
      />
    </div>

    <TransitionGroup
      tag="ol"
      class="mt-5"
      enter-active-class="transition duration-300 ease-out motion-reduce:transition-opacity"
      enter-from-class="opacity-0 -translate-y-1 motion-reduce:translate-y-0"
    >
      <li v-for="(event, index) in visibleEvents" :key="event.id" class="relative flex gap-3 pb-4">
        <span
          v-if="index < visibleEvents.length - 1"
          class="absolute bottom-0 start-3 top-7 border-s border-outline-gray-2"
          aria-hidden="true"
        />

        <template v-if="event.kind === 'comment'">
          <Avatar :label="event.author" size="md" class="relative shrink-0">
            <span class="flex size-full items-center justify-center">{{ initialOf(event.author) }}</span>
          </Avatar>
          <div class="min-w-0 flex-1 rounded-5 border border-outline-gray-2 bg-surface-base px-3 pb-2.5 pt-1.5">
            <div class="flex min-h-7 items-center gap-1.5">
              <p class="min-w-0 truncate text-sm text-ink-gray-5">
                <span class="font-medium text-ink-gray-8">{{ event.author }}</span> · {{ whenTime(event.at) }}
              </p>
              <span class="flex-1" />
              <Dropdown v-if="event.authorEmail === userEmail && event.commentName" :options="commentMenu(event)" align="end">
                <Button
                  variant="ghost"
                  size="sm"
                  icon="lucide-ellipsis"
                  :label="__('Comment actions')"
                  class="max-sm:relative max-sm:before:absolute max-sm:before:-inset-1"
                />
              </Dropdown>
            </div>
            <p class="whitespace-pre-line text-pretty break-words text-p-sm text-ink-gray-8">{{ event.text }}</p>
          </div>
        </template>

        <template v-else>
          <span
            class="relative flex size-6 shrink-0 items-center justify-center rounded-full"
            :class="TONE[event.tone] || 'bg-surface-gray-2 text-ink-gray-6'"
          >
            <span :class="EVENT_ICONS[event.icon] || 'lucide-circle-dot'" class="size-3.5" aria-hidden="true" />
          </span>
          <div class="flex min-w-0 flex-1 flex-col gap-0.5 pt-0.5 sm:flex-row sm:items-baseline sm:justify-between sm:gap-3">
            <p class="min-w-0 text-p-sm text-ink-gray-8">
              {{ event.text }}<template v-if="event.detail"><span class="max-sm:hidden"> · </span><span class="whitespace-nowrap tabular-nums max-sm:block">{{ event.detail }}</span></template>
            </p>
            <span class="shrink-0 text-sm tabular-nums text-ink-gray-5">{{ whenTime(event.at) }}</span>
          </div>
        </template>
      </li>
    </TransitionGroup>

    <Button
      v-if="timelineEvents.length > LIMIT"
      class="-ms-2 -mt-1"
      variant="ghost"
      :label="showAll ? __('Show less') : __('Show {0} older', [timelineEvents.length - LIMIT])"
      @click="showAll = !showAll"
    />
  </section>
</template>
