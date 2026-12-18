import { StorefrontError } from '../request.js';
import { checkout_tools } from './checkout_tools.js';
import { page_tools } from './page_tools.js';
import { storefront_tools } from './storefront_tools.js';

export function is_checkout_page() {
	return /\/cart\/checkout\/?$/.test(globalThis.location.pathname);
}

export function get_tools() {
	return [
		...(is_checkout_page() ? checkout_tools : storefront_tools),
		...page_tools,
	];
}

export async function register_tools(
	model_context = globalThis.document?.modelContext,
) {
	if (!model_context) {
		return [];
	}
	const tools = get_tools();
	await Promise.all(
		tools.map(({ run, ...tool }) =>
			model_context.registerTool({
				...tool,
				execute: (input, options) => run_tool(run, input ?? {}, options),
			}),
		),
	);
	return tools.map((tool) => tool.name);
}

async function run_tool(run, input, options) {
	try {
		const data = await run(input, options);
		return {
			content: [{ type: 'text', text: JSON.stringify(data) }],
			structuredContent: data,
		};
	} catch (error) {
		if (!(error instanceof StorefrontError)) {
			throw error;
		}
		return { isError: true, content: [{ type: 'text', text: error.message }] };
	}
}
