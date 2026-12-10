import { pageStatus } from '../pageStatus';

// A description typed in New theme, offered as the new theme's first message. Lost on reload, as a draft is.
const descriptions = new Map();

export function keepDescription(theme, description) {
	if (description) descriptions.set(theme, description);
}

/** What Bob reads about the screen: the theme and its three pages, with the page ids he works on. */
export function getThemeContext(details) {
	return {
		commera_theme: {
			name: details.theme,
			is_live: details.is_live,
			pages: details.pages.map((page) => ({
				page_type: page.page_type,
				page_id: page.page,
				status: pageStatus(page),
			})),
		},
	};
}

/** What an empty chat offers: the description first, then a start that fits the theme's state. */
export function getSuggestions(details) {
	const description = descriptions.get(details.theme);
	const suggestions = description
		? [
				{
					label: 'Build it from my description',
					prompt: `Build all three pages of this theme. ${description}`,
				},
			]
		: [];
	if (details.pages.some((page) => page.is_empty)) {
		suggestions.push({
			label: 'Design this theme',
			prompt: 'Design all three pages of this theme. The store sells ',
		});
	} else {
		suggestions.push({
			label: 'Restyle this theme',
			prompt: 'Restyle all three pages of this theme: ',
		});
	}
	suggestions.push({
		label: 'Check this theme',
		prompt: 'Check all three pages of this theme for the store, and fix what fails.',
	});
	return suggestions;
}
