<script setup>
import { computed } from 'vue'
import { imp, pickSource } from '../../../data/importFlow'
import { __ } from '../../../data/translation'

// Shown only when ERPNext has items to bring in (see ImportDialog), so every card is a real choice.
const sources = computed(() => [
  ...(imp.erpnext.totalCount > imp.erpnext.webshopCount
    ? [
        {
          source: 'erpnext',
          catalog: 'erpnext',
          title: 'ERPNext',
          body: __('Turn the items you already sell in ERPNext into products.'),
          icon: 'lucide-database',
        },
      ]
    : []),
  {
    source: 'csv',
    title: __('Spreadsheet'),
    body: __('A CSV or Excel file, exported from anywhere or filled in from our template.'),
    icon: 'lucide-file-spreadsheet',
  },
  ...(imp.erpnext.webshopCount
    ? [
        {
          source: 'erpnext',
          catalog: 'webshop',
          title: 'Webshop',
          body: __('The items on your Webshop, with their photos and links.'),
          icon: 'lucide-store',
        },
      ]
    : []),
])

const isPicked = ({ source, catalog }) => imp.source === source && (!catalog || imp.erpnext.catalog === catalog)
</script>

<template>
  <div class="space-y-6">
    <div>
      <h2 class="text-lg-semibold text-ink-gray-9">{{ __('Where are your products right now?') }}</h2>
      <p class="mt-1.5 text-p-base text-ink-gray-6">{{ __('You can import again later from another one.') }}</p>
    </div>

    <!-- The grid stretches the cards to one height, and a button centers its content vertically;
         flex-col puts each card's text at the top, so the titles share a baseline. -->
    <div class="grid gap-4 sm:grid-cols-2" :class="{ 'lg:grid-cols-3': sources.length > 2 }">
      <button
        v-for="source in sources"
        :key="source.title"
        type="button"
        class="flex flex-col rounded-5 border p-5 text-start transition hover:bg-surface-gray-1"
        :class="isPicked(source) ? 'border-outline-gray-4 bg-surface-gray-1' : 'border-outline-gray-1'"
        :aria-pressed="isPicked(source)"
        @click="pickSource(source.source, source.catalog)"
      >
        <div class="flex items-start gap-3">
          <span :class="[source.icon, 'size-5 shrink-0 text-ink-gray-7']" aria-hidden="true" />
          <div class="min-w-0 flex-1">
            <div class="text-base-semibold text-ink-gray-8">{{ source.title }}</div>
            <p class="mt-1 text-p-sm text-ink-gray-6">{{ source.body }}</p>
          </div>
          <!-- Always in the layout, so selecting a card never reflows its text. -->
          <span
            class="lucide-circle-check size-4 shrink-0 text-ink-green-5"
            :class="isPicked(source) ? '' : 'invisible'"
            aria-hidden="true"
          />
        </div>
      </button>
    </div>
  </div>
</template>
