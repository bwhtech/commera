import { blockTemplates, lucideIcon } from 'builder';
import { shallowRef } from 'vue';
import { getBlockTemplates } from './api';
import TEMPLATES from './blockTemplates.json';
import { openPageType } from './themePage';

// shallow: a block stays plain data, which structuredClone can copy
const blocks = shallowRef({});

/**
 * Commera's store blocks in the editor's Block Templates panel, on the theme pages they fit. They register
 * during install, so Builder removes them with the plugin; each shows once its block has loaded.
 */
export function registerBlockTemplates() {
	for (const template of TEMPLATES) {
		blockTemplates.register({
			name: `commera-${template.name}`,
			label: template.label,
			category: 'Commera',
			icon: lucideIcon(template.icon),
			// a copy each time, so two inserts never share a block
			getBlock: () => structuredClone(blocks.value[template.name]),
			condition: () =>
				Boolean(blocks.value[template.name]) &&
				template.page_types.includes(openPageType.value),
		});
	}
	loadBlocks();
}

async function loadBlocks() {
	const loaded = await getBlockTemplates().catch((error) => {
		console.error('[commera-builder] failed to load block templates:', error);
		return [];
	});
	blocks.value = Object.fromEntries(
		loaded.map((template) => [template.name, template.block]),
	);
}
