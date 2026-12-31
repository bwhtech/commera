import { dialog, toast } from 'frappe-ui';
import { ref } from 'vue';
import { errorMessage, makeThemeLive } from '../api';

/** Commera's Switch theme confirmation. `liveTheme` gives the active theme name. */
export function useSwitchTheme(liveTheme, onSwitched, isPublished) {
	const activating = ref('');

	function confirmActivate(target) {
		const { theme, pages } = target;
		const previous = liveTheme?.() ?? target.live_theme;
		const published = isPublished ? Boolean(isPublished()) : Boolean(target.storefront_published);
		const hasUnpublishedPages = (pages ?? []).some((page) => !page.is_published || page.is_empty);
		const base = published
			? previous
				? `Shoppers see ${theme} straight away. ${previous} moves to the theme library and keeps all its changes.`
				: `Shoppers see ${theme} straight away.`
			: previous
				? `${theme} becomes your current theme while your store stays private. ${previous} moves to the theme library and keeps all its changes.`
				: `${theme} becomes your current theme while your store stays private.`;
		const message = hasUnpublishedPages
			? `${base} Unpublished pages keep showing the starter theme until you publish them.`
			: base;
		dialog.confirm({
			title: `Switch to ${theme}?`,
			message,
			confirmLabel: 'Switch theme',
			onConfirm: async () => {
				activating.value = theme;
				try {
					await makeThemeLive(theme);
					toast.success(published ? `${theme} is now the live theme` : `${theme} is now the current theme`);
					await onSwitched();
				} catch (error) {
					toast.error(errorMessage(error, 'Could not switch theme'));
				} finally {
					activating.value = '';
				}
			},
		});
	}

	return { activating, confirmActivate };
}
