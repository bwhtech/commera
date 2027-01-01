<script setup>
import { computed } from 'vue'
import { RouterLink } from 'vue-router'
import { Icon, SidebarHeader } from 'frappe-ui'
import logoUrl from '../assets/commera.svg'
import ReleaseNotice from '../components/whatsNew/ReleaseNotice.vue'
import TrialCard from '../components/TrialCard.vue'
import { useAccountMenu } from '../data/account'
import { storeName } from '../data/boot'
import { __ } from '../data/translation'
import { productName, visibleSections } from '../ia/nav'
import { getPhoneMenuSections } from '../ia/phoneMenu'
import { phoneTabs } from '../ia/phoneTabs'

const ROW_CLASS =
  'flex min-h-11 min-w-0 items-center gap-3 rounded px-3 text-start text-base text-ink-gray-8 active:bg-surface-gray-2'

const accountMenu = useAccountMenu()

const menuSections = computed(() => [
  ...getPhoneMenuSections(visibleSections.value, phoneTabs),
  // A phone never renders the sidebar, so its store menu has no other way in.
  { id: 'account', label: __('Account'), items: accountMenu },
])
</script>

<template>
  <div class="space-y-4 px-2 pb-8 pt-2">
    <SidebarHeader :title="productName" :subtitle="storeName">
      <template #prefix>
        <img :src="logoUrl" alt="" class="h-full w-full object-cover" />
      </template>
    </SidebarHeader>
    <TrialCard />
    <ReleaseNotice />

    <section v-for="section in menuSections" :key="section.id">
      <h2 v-if="section.label" class="flex h-6 items-center px-3 text-sm text-ink-gray-5">{{ section.label }}</h2>
      <div class="grid grid-cols-2">
        <template v-for="item in section.items" :key="item.to ?? item.label">
          <RouterLink v-if="item.to" :to="item.to" :class="ROW_CLASS">
            <Icon :name="item.icon" class="size-5 shrink-0 text-ink-gray-6" />
            <span class="truncate">{{ item.label }}</span>
          </RouterLink>
          <!-- An item without `to` is an action, such as Flow or Log out. -->
          <button v-else type="button" :class="ROW_CLASS" @click="item.onClick()">
            <Icon :name="item.icon" class="size-5 shrink-0 text-ink-gray-6" />
            <span class="truncate">{{ item.label }}</span>
          </button>
        </template>
      </div>
    </section>
  </div>
</template>
