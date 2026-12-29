<script setup>
import { computed } from 'vue'
import { useRoute } from 'vue-router'
import { MobileNav, MobileNavItem, MobileShell } from 'frappe-ui'
import { activeNavTarget } from '../ia/nav'
import { phoneTabs } from '../ia/phoneTabs'
import { __ } from '../data/translation'

const MENU_PATH = '/menu'

const route = useRoute()
const activeTarget = computed(() => activeNavTarget(route.path))

// Menu stays lit for any page that has no tab of its own.
const isMenuActive = computed(
  () =>
    route.path === MENU_PATH ||
    (Boolean(activeTarget.value) && !phoneTabs.some((tab) => tab.to === activeTarget.value)),
)
</script>

<template>
  <MobileShell>
    <slot />

    <template #nav>
      <MobileNav>
        <!-- A tab without `to` is an action (Search): it opens an overlay, so it never takes active state. -->
        <MobileNavItem
          v-for="tab in phoneTabs"
          :key="tab.to ?? tab.label"
          :label="tab.label"
          :icon="tab.icon"
          :route="tab.to"
          :active="Boolean(tab.to) && tab.to === activeTarget"
          @click="tab.onClick?.()"
        />
        <MobileNavItem :label="__('Menu')" icon="lucide-menu" :route="MENU_PATH" :active="isMenuActive" />
      </MobileNav>
    </template>
  </MobileShell>
</template>
