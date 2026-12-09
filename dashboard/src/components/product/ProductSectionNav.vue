<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useEventListener, useIntersectionObserver } from '@vueuse/core'
import { Button, Dropdown } from 'frappe-ui'
import { __ } from '../../data/translation'
import { prefersReducedMotion } from '../../utils/reveal'

/** Sticky links to the product page's sections, marking the one in view; a Jump to menu on a phone. */
defineOptions({ inheritAttrs: false })
const props = defineProps({
  // { id, label } for each section on the page, in page order.
  sections: { type: Array, required: true },
})

const nav = ref(null)
const links = ref(null)
const sentinel = ref(null)
const isStuck = ref(false)
const active = ref('')
const menuOpen = ref(false)
let scroller = null

// The pane that really scrolls: on a phone the form's own scroll area grows to its content and the
// app's main column scrolls instead, so a scrollable style alone is not enough.
function findScroller(element) {
  for (let node = element?.parentElement; node; node = node.parentElement) {
    const scrolls = /(auto|scroll)/.test(getComputedStyle(node).overflowY)
    if (scrolls && node.scrollHeight > node.clientHeight) return node
  }
  return null
}

// The bar sticks only where its own scroll area is the one scrolling (not on a phone), and covers
// the top of the pane there.
const coverHeight = () => (findOverflowParent(nav.value) === scroller ? nav.value.offsetHeight : 0)

function findOverflowParent(element) {
  for (let node = element?.parentElement; node; node = node.parentElement) {
    if (/(auto|scroll)/.test(getComputedStyle(node).overflowY)) return node
  }
  return null
}

function offsetOf(id) {
  const target = document.getElementById(id)
  if (!target || !scroller) return null
  const top = target.getBoundingClientRect().top - scroller.getBoundingClientRect().top
  return scroller.scrollTop + top - coverHeight() - 8
}

// A clicked link stays marked while its smooth scroll runs, even when the page ends before that
// section can reach the top.
let heldUntil = 0

function markActive() {
  if (!scroller || Date.now() < heldUntil) return
  const passed = props.sections.filter(({ id }) => (offsetOf(id) ?? Infinity) <= scroller.scrollTop + 1)
  const atEnd = scroller.scrollTop + scroller.clientHeight >= scroller.scrollHeight - 1
  active.value = (atEnd ? props.sections.at(-1) : passed.at(-1) ?? props.sections[0])?.id ?? ''
}

function jump(id) {
  bindScroller()
  const top = offsetOf(id)
  if (top === null) return
  active.value = id
  heldUntil = Date.now() + 1000
  scroller.scrollTo({ top, behavior: prefersReducedMotion() ? 'auto' : 'smooth' })
  const target = document.getElementById(id)
  if (!target.hasAttribute('tabindex')) {
    target.setAttribute('tabindex', '-1')
    target.classList.add('outline-none')
  }
  target.focus({ preventScroll: true })
}

// The menu hands focus back to Jump to as it closes, and that focus would scroll the pane back to
// the bar. So the jump waits for the menu to close and focus to settle first.
let pending = null
watch(menuOpen, async (isOpen) => {
  if (isOpen || !pending) return
  const id = pending
  pending = null
  await nextTick()
  setTimeout(() => requestAnimationFrame(() => jump(id)), 200)
})

const menu = computed(() =>
  props.sections.map(({ id, label }) => ({ label, icon: id === active.value ? 'lucide-check' : null, onClick: () => (pending = id) })),
)

// Which pane scrolls changes with the layout (the form's own pane on a desktop, the app's main column on
// a phone) and with the content's height, so it is found again on resize and before each jump.
function bindScroller() {
  const found = findScroller(nav.value)
  if (found === scroller) return
  scroller?.removeEventListener('scroll', markActive)
  scroller = found
  scroller?.addEventListener('scroll', markActive, { passive: true })
  markActive()
}

// A narrow pane scrolls the links sideways, so the marked one is kept in view. Only that row moves:
// scrollIntoView would also nudge the page and cut a running jump short.
watch(active, async () => {
  await nextTick()
  const button = links.value?.querySelector('[aria-current]')
  if (!button) return
  const row = links.value.getBoundingClientRect()
  const { left, right } = button.getBoundingClientRect()
  if (left < row.left) links.value.scrollBy({ left: left - row.left - 16 })
  else if (right > row.right) links.value.scrollBy({ left: right - row.right + 16 })
})

// The sentinel sits just above the bar, so it leaves the pane exactly when the bar sticks.
useIntersectionObserver(sentinel, ([entry]) => (isStuck.value = !entry.isIntersecting))

onMounted(bindScroller)
useEventListener(window, 'resize', bindScroller, { passive: true })
onBeforeUnmount(() => scroller?.removeEventListener('scroll', markActive))
</script>

<template>
  <div ref="sentinel" class="-mb-px -mt-2 h-px" aria-hidden="true" />
  <!-- -mx-1 px-1 widens the bar over the cards' borders, so nothing scrolling under it shows at its sides.
       The border is always there, transparent until stuck, so sticking does not move the page by 1px. -->
  <nav
    ref="nav"
    v-bind="$attrs"
    class="sticky top-0 z-10 -mx-1 border-b bg-surface-base px-1 py-2"
    :class="isStuck ? 'border-outline-gray-1' : 'border-transparent'"
    :aria-label="__('Sections')"
  >
    <div ref="links" v-scroll-fade class="scroll-fade -ms-2 flex items-center gap-x-0.5 overflow-x-auto max-sm:hidden lg:gap-x-1">
      <Button
        v-for="section in sections"
        :key="section.id"
        variant="ghost"
        size="sm"
        :label="section.label"
        :aria-current="section.id === active ? 'location' : undefined"
        class="shrink-0 max-lg:!px-2"
        :class="section.id === active ? '!bg-surface-gray-2 !text-ink-gray-8' : '!text-ink-gray-6 hover:!text-ink-gray-8'"
        @click="jump(section.id)"
      />
    </div>
    <div class="sm:hidden">
      <Dropdown v-model:open="menuOpen" :options="menu">
        <Button variant="subtle" size="sm" icon-right="lucide-chevron-down" :label="__('Jump to')" />
      </Dropdown>
    </div>
  </nav>
</template>
