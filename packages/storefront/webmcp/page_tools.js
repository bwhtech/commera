import { url } from '../localization.js';
import * as shop from '../shop.js';
import { read_only_tool } from './shared.js';

export const page_tools = [
	{
		...read_only_tool('list_store_pages'),
		async run() {
			const pages = await shop.list_pages();
			return { pages: pages.map(add_page_url) };
		},
	},
	{
		...read_only_tool('get_store_page'),
		async run({ handle }) {
			return add_page_url(await shop.get_page(handle));
		},
	},
];

function add_page_url(page) {
	return {
		...page,
		url: url(`/page/${encodeURIComponent(page.handle)}`),
	};
}
