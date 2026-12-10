<!-- Bob's chat about one theme. Its chats live at the theme's home, so each theme keeps its own. -->
<template>
	<aside class="flex h-full w-[380px] shrink-0 flex-col border-l border-outline-gray-2">
		<AIChatPanel
			:home="details.theme"
			:context="() => getThemeContext(details)"
			:suggestions="getSuggestions(details)"
			placeholder="Ask Bob to design, change or check this theme" />
	</aside>
</template>

<script setup>
import { AIChatPanel } from 'builder';
import { getSuggestions, getThemeContext } from './themeChat';

defineProps({ details: { type: Object, required: true } });
</script>
