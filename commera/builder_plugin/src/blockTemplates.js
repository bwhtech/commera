import { blockTemplates, lucideIcon } from 'builder';
import { getBlockTemplates } from './api';
import { openPageType } from './themePage';

/** Commera's store blocks in the editor's Block Templates panel, on the theme pages they fit. */
export async function registerBlockTemplates() {
	const templates = await getBlockTemplates().catch(() => []);
	for (const template of templates) {
		blockTemplates.register({
			name: `commera-${template.name}`,
			label: template.label,
			category: 'Commera',
			icon: lucideIcon(template.icon),
			// a copy each time, so two inserts never share a block
			getBlock: () => structuredClone(template.block),
			condition: () => template.page_types.includes(openPageType.value),
		});
	}
}
