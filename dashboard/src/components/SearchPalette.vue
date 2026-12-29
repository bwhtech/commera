<script setup>
import { computed, nextTick, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { refDebounced } from '@vueuse/core'
import { Icon, KeyboardShortcut, useKeyboardShortcut } from 'frappe-ui'
import {
  CommandPalette,
  CommandPaletteEmpty,
  CommandPaletteFooter,
  CommandPaletteGroup,
  CommandPaletteInput,
  CommandPaletteItem,
  CommandPaletteList,
} from 'frappe-ui/experimental'
import EmptyState from './EmptyState.vue'
import { useAdminRead } from '../data/api'
import { money, priceRange } from '../data/format'
import { openAppearancePicker } from '../ia/appearancePicker'
import { SETTINGS_TABS, openSettings } from '../ia/settings'
import { search } from '../ia/search'
import { sections } from '../ia/nav'
import { CREATE_COMMANDS, navigationCommands } from '../ia/commands'
import { pluginCommands, pluginPageCommands } from '../ia/plugins'
import { customerRoute, orderRoute, productRoute } from '../ia/routes'
import { openImport } from '../data/importFlow'
import { b2bEnabled, isAdmin } from '../data/boot'
import { usePluginRun } from '../data/recordPlugins'
import { __ } from '../data/translation'

const LIMIT = 5

const router = useRouter()
const query = ref('')

useKeyboardShortcut({
  combo: 'Mod+K',
  description: __('Search'),
  handler: () => (search.open = !search.open),
  allowInInput: true,
})

const needle = computed(() => query.value.trim())
const settledNeedle = refDebounced(needle, 200)

// Four reads per search, so they wait for typing to pause. Clearing the box keeps the last term,
// so an empty query sends nothing: it shows no records anyway.
const searchTerm = ref('')
watch(settledNeedle, (term) => {
  if (term) searchTerm.value = term
})

// `immediate: false`: the palette is always in the DOM, so an eager fetch would hit the backend
// on every page load.
const searchParams = () => ({ search: searchTerm.value, page_length: LIMIT })
const productsRequest = useAdminRead('catalog.get_products', { params: searchParams, immediate: false, refetch: true })
const ordersRequest = useAdminRead('orders.get_orders', { params: searchParams, immediate: false, refetch: true })
const customersRequest = useAdminRead('customers.get_customers', { params: searchParams, immediate: false, refetch: true })
const collectionsRequest = useAdminRead('catalog.list_collections', { params: searchParams, immediate: false, refetch: true })

// Records only appear once there is something to match; with an empty query the
// palette is a short list of what you most likely came for.
const productHits = computed(() => (needle.value ? (productsRequest.data?.products ?? []) : []))
const orderHits = computed(() => (needle.value ? (ordersRequest.data?.orders ?? []) : []))
const customerHits = computed(() => (needle.value ? (customersRequest.data?.customers ?? []) : []))
const collectionHits = computed(() => (needle.value ? (collectionsRequest.data?.collections ?? []) : []))

// A hit list that is briefly empty mid-flight is not a miss: without this the palette flashes
// "nothing matches" between letters.
const searching = computed(
  () =>
    needle.value !== settledNeedle.value ||
    productsRequest.loading ||
    ordersRequest.loading ||
    customersRequest.loading ||
    collectionsRequest.loading,
)

const noRecordHits = computed(
  () =>
    Boolean(needle.value) &&
    !searching.value &&
    !productHits.value.length &&
    !orderHits.value.length &&
    !customerHits.value.length &&
    !collectionHits.value.length,
)

// The miss reads the same wherever it lands — inside the list above a group of matching
// commands, or in the palette's own empty slot — so both sites bind this one set.
const noMatchState = computed(() => ({
  compact: true,
  icon: 'lucide-search',
  title: __('Nothing matches “{0}”', [needle.value]),
  description: __('Try a product name, an order number, or a customer.'),
}))

function withRun(command) {
  return { ...command, run: command.run ?? (() => router.push(command.to)) }
}

// Quotes is a destination only while B2B is on, as in the sidebar.
const GO_TO = computed(() =>
  [...navigationCommands(sections), ...pluginPageCommands()]
    .filter((command) => command.to !== '/quotes' || b2bEnabled.value)
    .map(withRun),
)

const CREATE = [
  ...(isAdmin ? CREATE_COMMANDS.map(withRun) : []),
  { id: 'import', label: __('Import products from CSV'), icon: 'lucide-upload', keywords: ['csv', 'bulk', 'shopify', 'migrate'], run: openImport },
  { id: 'receive', label: __('Add stock'), icon: 'lucide-package-plus', keywords: ['inward', 'grn', 'receive'], run: () => router.push('/inventory') },
]

const SETTINGS = [
  { id: 'settings', label: __('Open settings'), icon: 'lucide-settings', keywords: ['preferences', 'config'], run: () => openSettings() },
  {
    id: 'appearance',
    label: __('Appearance'),
    icon: 'lucide-sun-moon',
    keywords: ['theme', 'dark', 'light', 'colour', 'color', 'mode', 'settings'],
    run: openAppearancePicker,
  },
  ...SETTINGS_TABS.map((tab) => ({
    id: `settings-${tab.value}`,
    label: tab.label,
    icon: tab.icon,
    keywords: ['settings', ...tab.keywords],
    run: () => openSettings(tab.value),
  })),
]

const runPluginCommand = usePluginRun('plugins.run_command', (entry) => ({ key: entry.key }))

// The palette closes only after its select handler returns, so a confirm opened straight away would sit on a
// dialog that is about to close and lose focus with it.
async function startPlugin(entry) {
  await nextTick()
  return runPluginCommand(entry)
}

const PLUGINS = pluginCommands().map((command) => ({ ...command, suffix: command.appTitle, run: () => startPlugin(command.entry) }))

const ALL = computed(() => [
  { label: __('Go to'), commands: GO_TO.value },
  { label: __('Create'), commands: CREATE },
  { label: __('Settings'), commands: SETTINGS },
  { label: __('Plugins'), commands: PLUGINS },
])

// Before you type, the palette is a short menu — the five destinations worth a
// shortcut. Dumping every command into an empty query is what made it a wall.
const SUGGESTED_SETTING_IDS = ['settings', 'appearance', 'settings-payments']

const SUGGESTED_GO_TO = ['/', '/orders', '/customers', '/products', '/inventory']
const SUGGESTED_CREATE_IDS = ['new-product', 'import']

const SUGGESTED = computed(() =>
  [
    { label: __('Jump to'), commands: SUGGESTED_GO_TO.map((to) => GO_TO.value.find((command) => command.to === to)).filter(Boolean) },
    { label: __('Create'), commands: CREATE.filter((command) => SUGGESTED_CREATE_IDS.includes(command.id)) },
    { label: __('Settings'), commands: SETTINGS.filter((command) => SUGGESTED_SETTING_IDS.includes(command.id)) },
  ].filter((group) => group.commands.length),
)

// The palette's own filter is off so the record rows can be ranked by hand;
// the command rows therefore have to filter here.
const commandGroups = computed(() => {
  if (!needle.value) return SUGGESTED.value
  // `needle` itself must stay as typed: it is the `search` param on four API calls
  // and the words quoted back in the empty state.
  const lowerNeedle = needle.value.toLowerCase()
  return ALL.value.map((group) => ({
    label: group.label,
    commands: group.commands.filter((command) =>
      [command.label, command.suffix ?? '', ...command.keywords].some((text) => text.toLowerCase().includes(lowerNeedle)),
    ),
  })).filter((group) => group.commands.length)
})

// Every id here is a real record name straight off the admin API — item_template, the Sales
// Order name, the Customer name — never a display string.
function onSelect(value) {
  if (value.kind === 'product') return router.push(productRoute(value.id))
  if (value.kind === 'order') return router.push(orderRoute(value.id))
  if (value.kind === 'customer') return router.push(customerRoute(value.id))
  if (value.kind === 'collection') return router.push({ name: 'CollectionDetail', params: { id: value.id } })
  ALL.value.flatMap((group) => group.commands).find((command) => command.id === value.id)?.run()
}
</script>

<template>
  <CommandPalette
    v-model:open="search.open"
    v-model:query="query"
    class="palette"
    :filterable="false"
    :title="__('Search Commera')"
    @select="onSelect"
  >
    <CommandPaletteInput :placeholder="__('Search products, orders, and customers, or type a command…')" />

    <!-- One scroll region, capped: the list never grows past the fold. -->
    <CommandPaletteList class="max-h-[21rem] py-1.5">
      <CommandPaletteGroup v-if="productHits.length" :label="__('Products')">
        <CommandPaletteItem
          v-for="product in productHits"
          :key="product.name"
          :value="{ kind: 'product', id: product.name }"
        >
          <template #prefix>
            <span class="lucide-package me-2.5 size-4 shrink-0 text-ink-gray-5" aria-hidden="true" />
          </template>
          {{ product.title }}
          <template #suffix>
            <span class="text-sm text-ink-gray-5">{{ priceRange(product.price_from, product.price_to) }}</span>
          </template>
        </CommandPaletteItem>
      </CommandPaletteGroup>

      <CommandPaletteGroup v-if="orderHits.length" :label="__('Orders')">
        <CommandPaletteItem
          v-for="order in orderHits"
          :key="order.name"
          :value="{ kind: 'order', id: order.name }"
        >
          <template #prefix>
            <span class="lucide-shopping-bag me-2.5 size-4 shrink-0 text-ink-gray-5" aria-hidden="true" />
          </template>
          {{ order.name }} · {{ order.customer }}
          <template #suffix>
            <span class="text-sm text-ink-gray-5 tabular-nums">{{ money(order.total) }}</span>
          </template>
        </CommandPaletteItem>
      </CommandPaletteGroup>

      <CommandPaletteGroup v-if="customerHits.length" :label="__('Customers')">
        <CommandPaletteItem
          v-for="customer in customerHits"
          :key="customer.id"
          :value="{ kind: 'customer', id: customer.id }"
        >
          <template #prefix>
            <span class="lucide-user me-2.5 size-4 shrink-0 text-ink-gray-5" aria-hidden="true" />
          </template>
          {{ customer.name }}
          <template #suffix>
            <span class="text-sm text-ink-gray-5">{{ customer.city }}</span>
          </template>
        </CommandPaletteItem>
      </CommandPaletteGroup>

      <CommandPaletteGroup v-if="collectionHits.length" :label="__('Collections')">
        <CommandPaletteItem
          v-for="collection in collectionHits"
          :key="collection.name"
          :value="{ kind: 'collection', id: collection.name }"
        >
          <template #prefix>
            <span class="lucide-layers me-2.5 size-4 shrink-0 text-ink-gray-5" aria-hidden="true" />
          </template>
          {{ collection.title }}
          <template #suffix>
            <span class="text-sm text-ink-gray-5">{{ __('{0} products', [collection.count]) }}</span>
          </template>
        </CommandPaletteItem>
      </CommandPaletteGroup>

      <!-- Waits for a command group to sit under: with nothing at all, the palette reports
           empty itself through CommandPaletteEmpty below. -->
      <EmptyState v-if="noRecordHits && commandGroups.length" v-bind="noMatchState" />

      <CommandPaletteGroup v-for="group in commandGroups" :key="group.label" :label="group.label">
        <CommandPaletteItem
          v-for="command in group.commands"
          :key="command.id"
          :value="{ kind: 'command', id: command.id }"
        >
          <template #prefix>
            <Icon :name="command.icon" class="me-2.5 size-4 shrink-0 text-ink-gray-5" />
          </template>
          {{ command.label }}
          <template v-if="command.suffix" #suffix>
            <span class="text-sm text-ink-gray-5">{{ command.suffix }}</span>
          </template>
        </CommandPaletteItem>
      </CommandPaletteGroup>
    </CommandPaletteList>

    <CommandPaletteEmpty>
      <EmptyState v-bind="noMatchState" />
    </CommandPaletteEmpty>

    <CommandPaletteFooter class="max-md:hidden">
      <span class="flex items-center gap-1.5 text-sm text-ink-gray-5">
        <KeyboardShortcut combo="ArrowUp" /><KeyboardShortcut combo="ArrowDown" /> {{ __('Navigate') }}
      </span>
      <span class="flex items-center gap-1.5 text-sm text-ink-gray-5">
        <KeyboardShortcut combo="Enter" /> {{ __('Open') }}
      </span>
      <span class="ms-auto flex items-center gap-1.5 text-sm text-ink-gray-5">
        <KeyboardShortcut combo="Esc" /> {{ __('Close') }}
      </span>
    </CommandPaletteFooter>
  </CommandPalette>
</template>

<style scoped>
/* Styled through `data-slot`, per the library's contract: there are no class props to pass. */
.palette :deep([data-slot='command-palette-group']) {
  margin-top: 0.75rem;
  margin-bottom: 0.25rem;
}

.palette :deep([data-slot='command-palette-group-label']) {
  margin-bottom: 0.25rem;
  font-size: 0.75rem;
  line-height: 1rem;
}
</style>

