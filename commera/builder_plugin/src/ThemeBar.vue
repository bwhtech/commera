<template>
	<Popover v-if="bar" v-model:open="isOpen" side="bottom" align="center" :offset="8">
		<template #trigger>
			<Button
				variant="subtle"
				:icon-left="StoreIcon"
				:icon-right="ChevronIcon"
				:title="`${bar.theme} · ${currentPage?.label ?? ''}`">
				<span class="flex min-w-0 items-center gap-1">
					<span class="max-w-40 truncate">{{ bar.theme }}</span>
					<span class="text-ink-gray-4">·</span>
					<span class="shrink-0">{{ currentPage?.label }}</span>
				</span>
			</Button>
		</template>
		<ThemePanel :bar="bar" :is-stale="barPage !== pageId" @changed="load" />
	</Popover>
</template>

<script setup>
import { lucideIcon, usePageStore } from 'builder';
import { Button, Popover } from 'frappe-ui';
import { computed, onUnmounted, ref, watch } from 'vue';
import { getThemeBar } from './api';
import ThemePanel from './ThemePanel.vue';
import { openPageType } from './themePage';

const StoreIcon = lucideIcon('lucide-store');
const ChevronIcon = lucideIcon('lucide-chevron-down');

const pageStore = usePageStore();
const isOpen = ref(false);
const bar = ref(null);
// the page `bar` was loaded for; until the new page's bar arrives, the panel is disabled
const barPage = ref(null);
const pageId = computed(() => pageStore.activePage?.name);
const currentPage = computed(() => bar.value?.pages.find((page) => page.page_type === bar.value.page_type));

let latest = 0;
async function load() {
	const request = ++latest;
	const page = pageId.value;
	// a page change hides the last page's blocks at once, not when the new bar arrives
	if (page !== barPage.value) openPageType.value = null;
	const result = page
		? await getThemeBar(page).catch((error) => {
				console.error('[commera-builder] failed to load theme bar:', error);
				return null;
			})
		: null;
	// a slow reply must not replace a newer one, or show for a page the editor has left
	if (request !== latest || page !== pageId.value) return;
	bar.value = result;
	barPage.value = page;
	openPageType.value = result?.page_type ?? null;
}
watch(pageId, load, { immediate: true });

onUnmounted(() => {
	openPageType.value = null;
});

// the editor's own saves and Publish button change the page statuses
watch(isOpen, (open) => open && load());
</script>
