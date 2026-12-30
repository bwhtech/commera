<script setup>
import { computed, nextTick, ref, watch } from 'vue'
import { useEventListener } from '@vueuse/core'
import { Button, Switch, toast } from 'frappe-ui'
import MenuEntryFields from './MenuEntryFields.vue'
import MenuPaneHeader from './MenuPaneHeader.vue'
import { emptyEntryForm, linkTarget } from './menuEntryForm'
import { useNavMenu } from '../../data/navMenu'
import { __ } from '../../data/translation'

const props = defineProps({
  // The nearest hidden entry above this one.
  hiddenBy: { type: Object, default: null },
})

const { selected, selectedLabel, draftLabel, inspectorDirty, pathTo, mutate, canAddChild } = useNavMenu()

const emit = defineEmits(['add', 'show', 'remove', 'close'])

const form = ref(emptyEntryForm())
const visible = ref(true)
const saving = ref(false)
const savingVisibility = ref(false)
const submitted = ref(false)
const touchedLabel = ref(false)
const touchedTarget = ref(false)
let syncing = false

function loadFromSelected() {
  if (!selected.value) return
  syncing = true
  form.value = emptyEntryForm(selected.value)
  visible.value = Boolean(selected.value.visible)
  submitted.value = false
  touchedLabel.value = false
  touchedTarget.value = false
  syncing = false
}

watch(() => selected.value?.name, loadFromSelected, { immediate: true })

watch(
  () => selected.value?.visible,
  (next) => (visible.value = Boolean(next)),
)

// Saves at once, as the row's own "Hide from menu" does; the fields above wait for Save.
async function setVisible(next) {
  const node = selected.value
  if (!node || savingVisibility.value) return
  visible.value = next
  savingVisibility.value = true
  try {
    await mutate('set_visibility', { name: node.name, visible: next ? 1 : 0 })
  } finally {
    savingVisibility.value = false
    visible.value = Boolean(selected.value?.visible)
  }
}

watch(
  () => form.value.label,
  (next, prev) => {
    if (!syncing && prev !== undefined && next !== prev) touchedLabel.value = true
  },
)

watch(
  () => [form.value.link_type, linkTarget(form.value)],
  (next, prev) => {
    if (syncing || prev === undefined) return
    if (next[0] !== prev[0]) {
      touchedTarget.value = false
    } else if (hasValue(prev[1]) && !hasValue(next[1])) {
      touchedTarget.value = true
    }
  },
)

function hasValue(val) {
  return Array.isArray(val) ? val.length > 0 : Boolean(String(val ?? '').trim())
}

const parentPath = computed(() => {
  if (!selected.value) return ''
  return pathTo(selected.value.name)
    .slice(0, -1)
    .map((node) => node.label)
    .join(' / ')
})

function sameTarget(a, b) {
  if (Array.isArray(a) || Array.isArray(b)) {
    const left = Array.isArray(a) ? a : []
    const right = Array.isArray(b) ? b : []
    return left.length === right.length && left.every((item, index) => item === right[index])
  }
  return (a ?? '') === (b ?? '')
}

const linkDirty = computed(() => {
  if (!selected.value) return false
  const saved = emptyEntryForm(selected.value)
  return form.value.link_type !== saved.link_type || !sameTarget(linkTarget(form.value), linkTarget(saved))
})
const dirty = computed(
  () => linkDirty.value || form.value.label.trim() !== (selected.value?.label ?? form.value.label).trim(),
)

watch(() => form.value.label, (label) => (draftLabel.value = label), { immediate: true })

watch(dirty, (isDirty) => (inspectorDirty.value = isDirty), { immediate: true })

const missingLabel = computed(() => !form.value.label.trim())
const missingTarget = computed(() => {
  if (!form.value.link_type) return false
  const target = linkTarget(form.value)
  if (Array.isArray(target)) return target.length === 0
  return !String(target ?? '').trim()
})

// An entry already saved without its destination says so on opening.
const targetNotice = computed(() => {
  if (!missingTarget.value || targetError.value || selected.value?.link_type !== form.value.link_type) return ''
  return form.value.link_type === 'URL' ? __('Enter a URL for this link.') : __('Pick a destination for this link.')
})

const showHiderLabel = computed(() => __('Show "{0}"', [props.hiddenBy?.label]))

// The button goes once its work is done, so a keyboard user lands on the switch above it.
watch(
  () => [selected.value?.name, props.hiddenBy],
  async ([name, hider], [previousName, previousHider]) => {
    if (hider || !previousHider || name !== previousName) return
    await nextTick()
    if (document.activeElement !== document.body) return
    document.querySelector('.visibility-switch [role="switch"]')?.focus({ preventScroll: true })
  },
)

const nestedLabel = computed(() => {
  const count = selected.value?.children.length ?? 0
  if (!count) return __('None yet')
  return count === 1 ? __('1 entry') : __('{0} entries', [count])
})

const labelError = computed(() =>
  (touchedLabel.value || submitted.value) && missingLabel.value ? __('Label is required.') : '',
)
const targetError = computed(() => {
  if (!(touchedTarget.value || submitted.value) || !missingTarget.value) return ''
  return form.value.link_type === 'URL' ? __('Enter a URL for this link.') : __('Pick a destination for this link.')
})
const canSave = computed(() => !missingLabel.value && !missingTarget.value)

function reset() {
  loadFromSelected()
}

async function save() {
  const node = selected.value
  if (!node || saving.value) return
  submitted.value = true
  if (!canSave.value || !dirty.value) return

  const snapshot = {
    label: form.value.label.trim(),
    link_type: form.value.link_type,
    link_target: linkTarget(form.value),
  }
  saving.value = true
  try {
    const saved = await mutate('update_node', {
      name: node.name,
      display_name: snapshot.label,
      link_type: snapshot.link_type,
      link_target: snapshot.link_target,
    })
    if (saved) {
      const unchangedDuringSave =
        form.value.label.trim() === snapshot.label &&
        form.value.link_type === snapshot.link_type &&
        sameTarget(linkTarget(form.value), snapshot.link_target)
      if (unchangedDuringSave) loadFromSelected()
      toast.success(__('Menu entry saved'))
    }
  } finally {
    saving.value = false
  }
}

useEventListener(window, 'keydown', (event) => {
  if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 's' && selected.value) {
    if (document.querySelector('[role="dialog"], [role="menu"], [role="listbox"]')) return
    event.preventDefault()
    save()
  }
})

useEventListener(window, 'beforeunload', (event) => {
  if (dirty.value) event.preventDefault()
})
</script>

<template>
  <div v-if="selected" class="menu-fade-in flex flex-1 flex-col lg:min-h-0">
    <MenuPaneHeader class="max-lg:hidden">
      <div class="flex min-w-0 flex-1 items-baseline gap-1.5">
        <template v-if="parentPath">
          <p class="max-w-[45%] shrink-0 truncate text-base text-ink-gray-6" :title="parentPath">
            <bdi>{{ parentPath }}</bdi>
          </p>
          <span class="text-base text-ink-gray-5" aria-hidden="true">/</span>
        </template>
        <h2 class="min-w-0 truncate text-base-semibold text-ink-gray-8" :title="selectedLabel">
          <bdi>{{ selectedLabel }}</bdi>
        </h2>
      </div>
      <Button
        variant="ghost"
        icon="lucide-x"
        class="touch-target -me-1.5 shrink-0"
        :label="__('Close')"
        @click="emit('close')"
      />
    </MenuPaneHeader>

    <form id="nav-entry-form" class="flex flex-1 flex-col lg:min-h-0" @submit.prevent="save">
      <div v-scroll-fade class="flex-1 space-y-5 overflow-y-auto px-4 pb-8 pt-5 sm:max-lg:max-w-xl sm:px-5 lg:min-h-0">
        <MenuEntryFields v-model="form" :entry="selected" :label-error="labelError" :target-error="targetError" :target-notice="targetNotice" />

        <div
          v-if="selected.href && form.link_type && form.link_type !== 'URL'"
          class="rounded-5 bg-surface-gray-1 px-3 py-2"
        >
          <div class="flex items-center justify-between gap-2">
            <p class="text-xs text-ink-gray-6">{{ __('Link on your store') }}</p>
            <span v-if="linkDirty" class="text-xs text-ink-gray-6">{{ __('Updates on save') }}</span>
          </div>
          <p class="mt-0.5 truncate text-sm text-ink-gray-7" dir="ltr" :title="selected.href">
            {{ selected.href }}
          </p>
        </div>

        <div
          v-if="canAddChild(selected) || selected.children.length"
          class="flex items-center justify-between gap-3 border-t border-outline-gray-1 pt-5"
        >
          <div class="min-w-0">
            <h3 class="text-base-medium text-ink-gray-8">{{ __('Nested entries') }}</h3>
            <p class="mt-1 text-p-sm text-ink-gray-6 tabular-nums">{{ nestedLabel }}</p>
          </div>
          <Button
            v-if="canAddChild(selected)"
            class="shrink-0 max-lg:h-11 [@media(pointer:coarse)]:h-11"
            variant="subtle"
            theme="gray"
            icon-left="lucide-plus"
            :label="__('Add entry inside')"
            @click="emit('add', selected)"
          />
        </div>

        <div class="visibility-switch touch-target space-y-2 border-t border-outline-gray-1 pt-5">
          <Switch
            :model-value="visible"
            :label="__('Show in menu')"
            :description="!visible && selected.children.length ? __('Nested entries are hidden too.') : ''"
            @update:model-value="setVisible"
          />
          <div v-if="props.hiddenBy && visible" class="flex flex-col items-start gap-2">
            <p class="text-p-sm text-ink-gray-7">{{ __('Hidden because "{0}" is hidden.', [props.hiddenBy.label]) }}</p>
            <Button
              class="max-w-full max-lg:h-11 [@media(pointer:coarse)]:h-11"
              variant="subtle"
              theme="gray"
              icon-left="lucide-eye"
              :label="showHiderLabel"
              @click="emit('show', props.hiddenBy)"
            />
          </div>
        </div>
      </div>

      <div
        class="sticky bottom-0 mt-auto shrink-0 border-t border-outline-gray-1 bg-surface-base pb-[env(safe-area-inset-bottom)] lg:static lg:pb-0"
      >
        <div class="flex items-center justify-between gap-2 px-4 py-3 sm:px-5 sm:max-lg:max-w-xl">
          <Button
            variant="ghost"
            theme="red"
            icon-left="lucide-trash-2"
            class="-ms-2 max-lg:h-11 [@media(pointer:coarse)]:h-11"
            :label="__('Delete entry')"
            @click="emit('remove', selected)"
          />
          <div class="flex items-center gap-2">
            <Transition name="commera-fade">
              <Button
                v-if="dirty"
                variant="subtle"
                theme="gray"
                class="max-lg:h-11 [@media(pointer:coarse)]:h-11"
                :label="__('Discard')"
                :disabled="saving"
                @click="reset"
              />
            </Transition>
            <Button
              type="submit"
              variant="solid"
              theme="gray"
              class="max-lg:h-11 [@media(pointer:coarse)]:h-11"
              :label="__('Save entry')"
              :disabled="!dirty"
              :loading="saving"
            />
          </div>
        </div>
      </div>
    </form>
  </div>
</template>

<style scoped>
@media (pointer: coarse) {
  .visibility-switch :deep([role='switch'])::after {
    inset: -0.875rem -0.5625rem;
  }
}
</style>
