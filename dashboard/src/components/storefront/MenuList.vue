<script setup>
import { computed, ref } from 'vue'
import { Badge, Skeleton } from 'frappe-ui'
import SearchInput from '../SearchInput.vue'
import { MENU_TYPES } from '../../data/menuList'
import { __ } from '../../data/translation'
import { groupMenus } from '../../utils/menuGroups'

const props = defineProps({
  menus: { type: Array, required: true },
  loaded: { type: Boolean, default: false },
  selectedName: { type: String, default: '' },
})

// A short list is quicker to scan than to search.
const SEARCH_FROM = 8

const search = ref('')
const searchable = computed(() => props.menus.length >= SEARCH_FROM)
const groups = computed(() => groupMenus(props.menus, MENU_TYPES, searchable.value ? search.value : ''))

function menuRoute(menu) {
  return { name: 'StorefrontNavigationMenu', params: { menu: menu.name } }
}
</script>

<template>
  <nav :aria-label="__('Menus')" class="flex min-h-0 flex-col">
    <div v-if="searchable" class="shrink-0 px-3 pt-3 sm:max-lg:max-w-xl">
      <SearchInput
        v-model="search"
        type="search"
        :placeholder="__('Search menus')"
        :aria-label="__('Search menus')"
      />
    </div>

    <div class="min-h-0 flex-1 space-y-4 overflow-y-auto px-1 pb-6 pt-4 sm:px-3 sm:max-lg:max-w-xl">
      <div v-if="!loaded && !menus.length" class="space-y-0.5" role="status" :aria-label="__('Loading')">
        <div class="mb-1.5 flex h-4 items-center px-2"><Skeleton class="h-3 w-12 rounded-4" /></div>
        <div v-for="width in ['w-28', 'w-36', 'w-24', 'w-32']" :key="width" class="flex h-11 items-center px-2 lg:h-8 [@media(pointer:coarse)]:h-11">
          <Skeleton class="h-4 rounded-4" :class="width" />
        </div>
      </div>

      <p v-else-if="search && !groups.length" class="break-words px-2 text-p-sm text-ink-gray-6">
        {{ __('No menus match "{0}"', [search]) }}
      </p>

      <section v-for="group in groups" v-else :key="group.type" :aria-label="group.label">
        <h2 class="px-2 pb-1.5 text-xs font-medium text-ink-gray-6">{{ group.label }}</h2>
        <ul class="space-y-0.5">
          <li v-for="menu in group.menus" :key="menu.name">
            <RouterLink
              :to="menuRoute(menu)"
              class="flex h-11 items-center gap-2 rounded-4 px-2 transition-colors duration-150 focus-visible:outline focus-visible:outline-2 focus-visible:outline-outline-gray-5 lg:h-8 [@media(pointer:coarse)]:h-11"
              :class="menu.name === selectedName ? 'bg-surface-gray-3 text-base-medium text-ink-gray-9' : 'text-base text-ink-gray-8 hover:bg-surface-gray-2'"
              :aria-current="menu.name === selectedName ? 'page' : undefined"
            >
              <span class="min-w-0 truncate" :title="menu.title"><bdi>{{ menu.title }}</bdi></span>
              <Badge v-if="menu.in_use" class="shrink-0" variant="subtle" theme="green" :label="__('Live')" />
              <span class="lucide-chevron-right ms-auto size-4 shrink-0 text-ink-gray-5 rtl:rotate-180 lg:hidden" aria-hidden="true" />
            </RouterLink>
          </li>
        </ul>
      </section>
    </div>
  </nav>
</template>
