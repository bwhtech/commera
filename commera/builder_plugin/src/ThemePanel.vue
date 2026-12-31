<template>
	<div
		class="flex w-80 flex-col gap-4 p-3 transition-opacity"
		:class="{ 'pointer-events-none opacity-60': isStale }"
		:inert="isStale">
		<div class="flex items-start justify-between gap-2">
			<div class="flex min-w-0 flex-col gap-1">
				<span class="truncate text-base font-medium text-ink-gray-9">{{ bar.theme }}</span>
				<span class="text-p-sm text-ink-gray-5">{{ statusNote }}</span>
			</div>
			<Badge
				v-if="bar.is_live"
				:label="bar.storefront_published ? 'Live theme' : 'Current theme'"
				:theme="bar.storefront_published ? 'green' : 'gray'" />
		</div>

		<PageTabs :bar="bar" />

		<div v-if="bar.preview" class="flex flex-col gap-1.5">
			<span class="text-sm font-medium text-ink-gray-7">Preview with {{ bar.preview.label.toLowerCase() }}</span>
			<ProductPicker v-if="bar.preview.variable === 'route'" :preview="bar.preview" />
			<CollectionPicker v-else :preview="bar.preview" />
		</div>

		<div class="grid grid-cols-2 gap-2 border-t border-outline-gray-1 pt-3">
			<Button
				label="Publish theme"
				:variant="bar.is_live ? 'solid' : 'subtle'"
				:loading="busy === 'publish'"
				:disabled="Boolean(busy) || Boolean(activating)"
				@click="publish" />
			<Button
				v-if="bar.is_live"
				:label="bar.storefront_published ? 'View on store' : 'Preview on store'"
				:icon-right="ExternalLinkIcon"
				@click="viewOnStore" />
			<Button
				v-else
				label="Switch theme"
				variant="solid"
				:loading="Boolean(activating)"
				:disabled="Boolean(busy) || Boolean(activating)"
				@click="confirmActivate(bar)" />
		</div>
	</div>
</template>

<script setup>
import { lucideIcon, usePageStore } from 'builder';
import { Badge, Button } from 'frappe-ui';
import { computed } from 'vue';
import CollectionPicker from './CollectionPicker.vue';
import PageTabs from './PageTabs.vue';
import ProductPicker from './ProductPicker.vue';
import { publishTheme } from './api';
import { useSwitchTheme } from './dashboard/useSwitchTheme';
import { publishedMessage, useActions } from './useActions';

const props = defineProps({
	bar: { type: Object, required: true },
	isStale: { type: Boolean, default: false },
});
const emit = defineEmits(['changed']);

const ExternalLinkIcon = lucideIcon('lucide-external-link');
const pageStore = usePageStore();
const { busy, run } = useActions(() => emit('changed'));
const { activating, confirmActivate } = useSwitchTheme(
	() => props.bar.live_theme,
	() => emit('changed'),
	() => props.bar.storefront_published,
);

const statusNote = computed(() => {
	if (props.bar.is_live) {
		return props.bar.storefront_published
			? 'Shoppers see this theme.'
			: 'Current theme. Your store is private.';
	}
	return props.bar.storefront_published
		? 'Shoppers do not see this theme yet.'
		: 'Not your current theme yet. Your store is private.';
});

const publish = () => {
	const { theme } = props.bar;
	const pageName = pageStore.selectedPage;
	const pageLoadToken = pageStore.pageLoadToken;
	return run(
		'publish',
		async () => {
			await pageStore.waitTillPageIsSaved();
			const result = await publishTheme(theme);
			// the editor's own status pill and Publish button read the page
			const page = await pageStore.fetchActivePage(pageName);
			// another page may have opened meanwhile, and its canvas autosaves to activePage
			if (pageLoadToken === pageStore.pageLoadToken && pageStore.selectedPage === pageName) {
				pageStore.activePage = page;
			}
			return publishedMessage(result);
		},
		'Could not publish the theme',
	);
};

function viewOnStore() {
	const { bar } = props;
	const variables = pageStore.routeVariables;
	let path = bar.storefront_path;
	if (bar.page_type === 'Product Detail') {
		path += encodeURIComponent(
			variables.route || bar.preview.options[0]?.value || '',
		);
	} else if (bar.page_type === 'Product Listing' && variables.category) {
		path += `?category=${encodeURIComponent(variables.category)}`;
	}
	window.open(path, '_blank');
}
</script>
