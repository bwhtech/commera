<script setup>
import { computed, nextTick, ref, watch } from 'vue'
import {
  Avatar,
  Badge,
  Button,
  Checkbox,
  Dropdown,
  FormControl,
  Popover,
  SettingsBody,
  Skeleton,
  dialog,
  toast,
} from 'frappe-ui'
import EmptyState from '../../EmptyState.vue'
import SettingsPanelHeader from '../SettingsPanelHeader.vue'
import { currentUser } from '../../../data/boot'
import { errorMessage } from '../../../data/errors'
import { __ } from '../../../data/translation'
import { personName, userActions } from '../../../data/users'

const props = defineProps({
  request: { type: Object, required: true },
})

const emit = defineEmits(['add'])

const COLUMNS =
  'grid grid-cols-[1.25rem_minmax(0,1fr)_1.75rem] items-center gap-x-2.5 sm:grid-cols-[1.25rem_minmax(0,1fr)_minmax(0,1fr)_1.75rem] sm:gap-2'
const TOUCH_TARGET = "relative max-sm:after:absolute max-sm:after:-inset-2 max-sm:after:content-['']"
const SKELETON_WIDTHS = ['w-28', 'w-36', 'w-24', 'w-32']

const search = ref('')
const chosen = ref(new Set())
const animateRows = ref(false)

const rows = computed(() => {
  const { members = [], invites = [] } = props.request.data ?? {}
  return [
    ...members.map((member) => ({ ...member, key: member.name, title: personName(member), isInvite: false })),
    ...invites.map((invite) => ({ ...invite, key: `invite:${invite.name}`, title: invite.email, isInvite: true })),
  ]
})

const visibleRows = computed(() => {
  const query = search.value.trim().toLowerCase()
  if (!query) return rows.value
  return rows.value.filter((row) => `${row.title} ${row.email}`.toLowerCase().includes(query))
})

const selected = computed(() => rows.value.filter((row) => chosen.value.has(row.key) && canChange(row)))

function canChange(row) {
  return !row.isInvite && row.name !== currentUser && !row.is_system_manager
}

function toggle(row) {
  const next = new Set(chosen.value)
  if (!next.delete(row.key)) next.add(row.key)
  chosen.value = next
}

function clearSelection() {
  chosen.value = new Set()
}

watch(
  () => props.request.data,
  async () => {
    await nextTick()
    animateRows.value = false
  },
)

function refresh(message) {
  clearSelection()
  animateRows.value = true
  props.request.reload()
  toast.success(message)
}

function confirmRemove(people) {
  const only = people.length === 1 ? people[0] : null
  dialog.confirm({
    title: only ? __('Remove {0}?', [only.title]) : __('Remove {0} users?', [people.length]),
    message: only
      ? __('They lose access to the Commera dashboard. Their Frappe account and other ERPNext roles stay intact.')
      : __('They lose access to the Commera dashboard. Their Frappe accounts and other ERPNext roles stay intact.'),
    confirmLabel: __('Remove access'),
    theme: 'red',
    onConfirm: async () => {
      const { error } = await userActions.attempt(
        'remove_users',
        { users: people.map((person) => person.name) },
        { quiet: true },
      )
      if (error) throw new Error(errorMessage(error))
      refresh(only ? __('{0} removed', [only.title]) : __('{0} users removed', [people.length]))
    },
  })
}

async function resend(invite) {
  const { error } = await userActions.attempt('resend_invite', { name: invite.name })
  if (!error) toast.success(__('Invite sent again to {0}', [invite.email]))
}

function confirmRetract(invite) {
  dialog.confirm({
    title: __('Cancel this invite?'),
    message: __('The link sent to {0} stops working, and they get an email about it.', [invite.email]),
    confirmLabel: __('Cancel invite'),
    cancelLabel: __('Keep invite'),
    theme: 'red',
    onConfirm: async () => {
      const { error } = await userActions.attempt('retract_invite', { name: invite.name }, { quiet: true })
      if (error) throw new Error(errorMessage(error))
      refresh(__('Invite to {0} cancelled', [invite.email]))
    },
  })
}

function actionsFor(row) {
  if (row.isInvite) {
    return [
      { label: __('Send again'), icon: 'lucide-send', onClick: () => resend(row) },
      { label: __('Cancel invite'), icon: 'lucide-x', theme: 'red', onClick: () => confirmRetract(row) },
    ]
  }
  if (!canChange(row)) return []
  return [{ label: __('Remove'), icon: 'lucide-trash-2', theme: 'red', onClick: () => confirmRemove([row]) }]
}
</script>

<template>
  <SettingsPanelHeader :title="__('Users')" :description="__('People with access to this dashboard.')">
    <template v-if="!request.error || request.data" #actions>
      <Button
        variant="solid"
        theme="gray"
        icon-left="lucide-plus"
        :label="__('Add users')"
        :disabled="!request.data"
        @click="emit('add')"
      />
    </template>
  </SettingsPanelHeader>

  <SettingsBody v-scroll-fade>
    <EmptyState
      v-if="request.error && !request.data"
      compact
      icon="lucide-triangle-alert"
      :title="__('Users could not be loaded')"
      :description="errorMessage(request.error)"
    >
      <Button class="mt-1.5" :label="__('Try again')" variant="subtle" theme="gray" @click="request.reload()" />
    </EmptyState>

    <template v-else>
      <div class="flex min-h-7 items-center justify-between gap-4">
        <FormControl
          v-model="search"
          type="text"
          class="min-w-0 flex-1 sm:w-56 sm:flex-none"
          :class="{ 'max-sm:hidden': selected.length }"
          :disabled="!request.data"
          :placeholder="__('Search users')"
          :aria-label="__('Search users')"
        >
          <template #prefix>
            <span class="lucide-search size-4 text-ink-gray-5" aria-hidden="true" />
          </template>
        </FormControl>
        <Transition name="actions">
          <div
            v-if="selected.length"
            role="toolbar"
            :aria-label="__('Bulk actions')"
            class="flex min-w-0 items-center gap-2 max-sm:w-full"
          >
            <Button
              variant="ghost"
              icon="lucide-x"
              :class="TOUCH_TARGET"
              :aria-label="__('Clear selection')"
              @click="clearSelection"
            />
            <span class="me-auto truncate text-base font-medium tabular-nums text-ink-gray-8" aria-live="polite">
              {{ __('{0} selected', [selected.length]) }}
            </span>
            <Button theme="red" :label="__('Remove access')" @click="confirmRemove(selected)" />
          </div>
        </Transition>
      </div>

      <EmptyState
        v-if="request.data && !visibleRows.length"
        compact
        :title="__('No users yet')"
        :filtered="Boolean(search.trim())"
        :filtered-title="__('No users match')"
        clearable
        :clear-label="__('Clear search')"
        @clear="search = ''"
      />

      <template v-else>
        <div :class="COLUMNS" class="mt-4 min-h-7 pb-1 text-sm text-ink-gray-5">
          <span class="col-start-2">{{ __('Name') }}</span>
          <span class="max-sm:hidden">{{ __('Email') }}</span>
        </div>

        <div v-if="!request.data" aria-hidden="true">
          <div v-for="width in SKELETON_WIDTHS" :key="width" :class="COLUMNS" class="min-h-14 sm:min-h-11">
            <div class="col-start-2 flex items-center gap-3">
              <Skeleton class="size-7 shrink-0 rounded-full" />
              <div>
                <Skeleton class="h-4 rounded-4" :class="width" />
                <Skeleton class="mt-1.5 h-3 w-32 rounded-4 sm:hidden" />
              </div>
            </div>
            <Skeleton class="h-4 w-32 rounded-4 max-sm:hidden" />
          </div>
        </div>

        <TransitionGroup
          v-else
          tag="ul"
          class="relative"
          :name="animateRows ? 'row' : 'still'"
          :aria-label="__('Users')"
        >
          <li
            v-for="row in visibleRows"
            :key="row.key"
            :class="[COLUMNS, chosen.has(row.key) ? 'bg-surface-gray-1 dark:bg-surface-gray-2' : 'can-hover:hover:bg-surface-gray-1']"
            class="-mx-2 min-h-14 rounded-4 px-2 py-1.5 sm:min-h-11"
          >
            <label v-if="canChange(row)" class="-m-3 flex p-3 sm:m-0 sm:p-0">
              <Checkbox
                :model-value="chosen.has(row.key)"
                :aria-label="__('Select {0}', [row.title])"
                @update:model-value="toggle(row)"
              />
            </label>
            <span v-else />

            <div class="flex min-w-0 items-center gap-3" :class="{ 'sm:col-span-2': row.isInvite }">
              <Avatar :image="row.user_image" :label="row.title" size="lg" />
              <div class="min-w-0">
                <div class="flex items-center gap-2">
                  <span v-if="row.isInvite" class="min-w-0 break-words text-base text-ink-gray-7 sm:truncate" :title="row.email">
                    {{ row.email.split('@')[0] }}<wbr />@{{ row.email.split('@')[1] }}
                  </span>
                  <span v-else class="truncate text-base font-medium text-ink-gray-9" :title="row.title">{{ row.title }}</span>
                  <Badge v-if="row.name === currentUser" size="sm" variant="subtle" :label="__('You')" />
                  <Badge v-if="row.isInvite" class="max-sm:hidden" size="sm" variant="outline" :label="__('Invited')" />
                </div>
                <span class="mt-1 block truncate text-sm text-ink-gray-5 sm:hidden">
                  {{ row.isInvite ? __('Invited') : row.email }}
                </span>
              </div>
            </div>

            <span v-if="!row.isInvite" class="truncate text-base text-ink-gray-6 max-sm:hidden" :title="row.email">
              {{ row.email }}
            </span>

            <Dropdown v-if="actionsFor(row).length" :options="actionsFor(row)" align="end">
              <Button
                variant="ghost"
                icon="lucide-ellipsis"
                :class="TOUCH_TARGET"
                :aria-label="__('Actions for {0}', [row.title])"
              />
            </Dropdown>
            <Popover v-else-if="row.name !== currentUser" align="end">
              <template #trigger>
                <Button
                  variant="ghost"
                  icon="lucide-lock"
                  class="text-ink-gray-4"
                  :class="TOUCH_TARGET"
                  :aria-label="__('System Managers have Commera access automatically. Change their role in ERPNext.')"
                />
              </template>
              <p class="px-3 py-2 text-sm text-ink-gray-7">
                {{ __('System Managers have Commera access automatically. Change their role in ERPNext.') }}
              </p>
            </Popover>
          </li>
        </TransitionGroup>
      </template>
    </template>
  </SettingsBody>
</template>

<style scoped>
.actions-enter-active {
  transition:
    opacity 160ms cubic-bezier(0.23, 1, 0.32, 1),
    transform 160ms cubic-bezier(0.23, 1, 0.32, 1);
}
.actions-leave-active {
  transition: opacity 100ms cubic-bezier(0.23, 1, 0.32, 1);
  pointer-events: none;
}
.actions-enter-from {
  opacity: 0;
  transform: translateY(4px);
}
.actions-leave-to {
  opacity: 0;
}
.row-leave-active {
  position: absolute;
  inset-inline: 0;
  pointer-events: none;
  transition: opacity 150ms cubic-bezier(0.23, 1, 0.32, 1);
}
.row-leave-to {
  opacity: 0;
}
.row-move {
  transition: transform 200ms cubic-bezier(0.77, 0, 0.175, 1);
}
@media (max-width: 639px) {
  .actions-enter-active,
  .actions-leave-active {
    transition: none;
  }
}
@media (prefers-reduced-motion: reduce) {
  .row-move {
    transition: none;
  }
  .actions-enter-from {
    transform: none;
  }
}
</style>
