<script setup>
import { computed, ref } from 'vue'
import { RouterLink, useRoute } from 'vue-router'
import { BottomSheet, Icon, MobileNav, MobileNavItem, MobileShell } from 'frappe-ui'
import { useAccountMenu } from '../data/account'
import { b2bEnabled, isAdmin } from '../data/boot'
import { activeNavTarget, sections } from '../ia/nav'
import { __ } from '../data/translation'
import TrialCard from './TrialCard.vue'

// The four destinations that earn a permanent tab. Everything else is reached
// through "More", so the bar stays thumb-sized on a 375px screen.
const TAB_TARGETS = ['/', '/orders', '/products', '/customers']

// Read the tabs off the shared nav definition rather than restating them, so a
// label or icon change in the sidebar lands here too.
const navItems = sections.flatMap((section) => section.items)
const tabs = isAdmin
  ? TAB_TARGETS.map((to) => navItems.find((item) => item.to === to)).filter(Boolean)
  : navItems.filter((item) => item.to).slice(0, TAB_TARGETS.length)
const tabTargets = tabs.map((tab) => tab.to)

// Built once in setup: it creates a request, which a computed would recreate on every recompute.
const accountMenu = useAccountMenu()

// The sheet is one flat list per section: a parent row (Analytics) is a
// disclosure rather than a destination, so its reports stand in for it.
const moreSections = computed(() => [
  ...sections
    .map((section) => ({
      id: section.id,
      label: section.label,
      items: section.items
        .filter((item) => item.to !== '/quotes' || b2bEnabled.value)
        .flatMap((item) => item.children ?? [item])
        .filter((item) => !tabTargets.includes(item.to)),
    }))
    .filter((section) => section.items.length),
  // A phone never renders the sidebar, so its store menu has no other way in.
  { id: 'account', label: __('Account'), items: accountMenu },
])

const rowClass =
  'flex min-h-12 w-full items-center gap-3 rounded px-3 text-base text-ink-gray-8 active:bg-surface-gray-2'

const route = useRoute()
const activeTarget = computed(() => activeNavTarget(route.path))

// "More" stays lit for anything that has no tab of its own.
const moreIsActive = computed(() => Boolean(activeTarget.value) && !tabTargets.includes(activeTarget.value))

const moreOpen = ref(false)

// Both a link tap and an action row close the sheet: whatever it opens is about
// to replace what sits under it.
function closeMore(item) {
  moreOpen.value = false
  item?.onClick?.()
}
</script>

<template>
  <MobileShell>
    <slot />

    <template #nav>
      <MobileNav>
        <MobileNavItem
          v-for="tab in tabs"
          :key="tab.to"
          :label="tab.label"
          :icon="tab.icon"
          :route="tab.to"
          :active="tab.to === activeTarget"
        />
        <MobileNavItem :label="__('More')" icon="lucide-ellipsis" :active="moreIsActive" @click="moreOpen = true" />
      </MobileNav>
    </template>
  </MobileShell>

  <BottomSheet v-model:open="moreOpen" :title="__('More')">
    <div class="px-2 pb-8">
      <!-- A phone has no sidebar, so the trial card heads the sheet that stands in for it. -->
      <TrialCard class="mx-1 mb-2" @open="moreOpen = false" />
      <div v-for="section in moreSections" :key="section.id" class="pt-2 first:pt-0">
        <p v-if="section.label" class="px-3 pb-1 pt-2 text-xs-medium text-ink-gray-5">{{ section.label }}</p>

        <template v-for="item in section.items" :key="item.to ?? item.label">
          <RouterLink
            v-if="item.to"
            :to="item.to"
            :class="[rowClass, item.to === activeTarget ? 'bg-surface-gray-2' : '']"
            @click="closeMore()"
          >
            <Icon :name="item.icon" class="size-5 text-ink-gray-7" />
            {{ item.label }}
          </RouterLink>

          <!-- An item without `to` is an action row (Search): it opens an
               overlay rather than routing, so it never takes active state. -->
          <button v-else type="button" :class="rowClass" @click="closeMore(item)">
            <Icon :name="item.icon" class="size-5 text-ink-gray-7" />
            {{ item.label }}
          </button>
        </template>
      </div>
    </div>
  </BottomSheet>
</template>
