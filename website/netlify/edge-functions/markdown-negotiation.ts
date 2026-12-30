// Serves the static Markdown twin of a page when the client prefers text/markdown (RFC 9110 content negotiation).
// Runs on Netlify Edge (Deno), so it uses only Web-standard Request and Response types.

interface EdgeContext {
	next: () => Promise<Response>;
}

const MARKDOWN_ROUTES: Record<string, { canonical: string; mdPath: string }> = {
	'/': { canonical: '/', mdPath: '/index.md' },
	'/changelog': { canonical: '/changelog/', mdPath: '/changelog.md' },
	'/changelog/': { canonical: '/changelog/', mdPath: '/changelog.md' },
	'/features': { canonical: '/features/', mdPath: '/features.md' },
	'/features/': { canonical: '/features/', mdPath: '/features.md' },
	'/features/order-fulfilment': { canonical: '/features/order-fulfilment/', mdPath: '/features/order-fulfilment.md' },
	'/features/order-fulfilment/': { canonical: '/features/order-fulfilment/', mdPath: '/features/order-fulfilment.md' },
	'/features/ai-agents': { canonical: '/features/ai-agents/', mdPath: '/features/ai-agents.md' },
	'/features/ai-agents/': { canonical: '/features/ai-agents/', mdPath: '/features/ai-agents.md' },
	'/features/accounting': { canonical: '/features/accounting/', mdPath: '/features/accounting.md' },
	'/features/accounting/': { canonical: '/features/accounting/', mdPath: '/features/accounting.md' },
	'/features/inventory-management': { canonical: '/features/inventory-management/', mdPath: '/features/inventory-management.md' },
	'/features/inventory-management/': { canonical: '/features/inventory-management/', mdPath: '/features/inventory-management.md' },
	'/features/gift-cards': { canonical: '/features/gift-cards/', mdPath: '/features/gift-cards.md' },
	'/features/gift-cards/': { canonical: '/features/gift-cards/', mdPath: '/features/gift-cards.md' },
	'/features/sell-to-businesses': { canonical: '/features/sell-to-businesses/', mdPath: '/features/sell-to-businesses.md' },
	'/features/sell-to-businesses/': { canonical: '/features/sell-to-businesses/', mdPath: '/features/sell-to-businesses.md' },
	'/features/customisations': { canonical: '/features/customisations/', mdPath: '/features/customisations.md' },
	'/features/customisations/': { canonical: '/features/customisations/', mdPath: '/features/customisations.md' },
	'/india': { canonical: '/india/', mdPath: '/india.md' },
	'/india/': { canonical: '/india/', mdPath: '/india.md' },
	'/vs-shopify': { canonical: '/vs-shopify/', mdPath: '/vs-shopify.md' },
	'/vs-shopify/': { canonical: '/vs-shopify/', mdPath: '/vs-shopify.md' },
};

const CONTENT_SIGNAL = 'ai-train=yes, search=yes, ai-input=yes';

export default async function markdownNegotiation(request: Request, context: EdgeContext): Promise<Response> {
	if (request.method !== 'GET' && request.method !== 'HEAD') return context.next();

	const route = MARKDOWN_ROUTES[new URL(request.url).pathname];
	if (!route || !acceptsMarkdown(request.headers.get('accept'))) return context.next();

	// Static Markdown files bypass this function, so fetching them cannot recurse.
	const markdown = await fetch(new URL(route.mdPath, request.url), { headers: { Accept: 'text/markdown' } }).catch(() => null);
	if (!markdown?.ok) return context.next();

	const body = await markdown.text();
	return new Response(request.method === 'HEAD' ? null : body, {
		status: 200,
		headers: {
			'Content-Type': 'text/markdown; charset=utf-8',
			Vary: 'Accept',
			'X-Markdown-Tokens': String(Math.ceil(body.length / 4)),
			'Content-Signal': CONTENT_SIGNAL,
			Link: `<${route.canonical}>; rel="canonical", <${route.mdPath}>; rel="alternate"; type="text/markdown", </llms.txt>; rel="describedby"; type="text/markdown"`,
		},
	});
}

/**
 * True only when text/markdown is named explicitly with q > 0 and ranks at least as high as text/html.
 * Wildcards such as `*\/*` or `text/*` never count, so browsers keep getting HTML.
 */
export function acceptsMarkdown(acceptHeader: string | null): boolean {
	if (!acceptHeader) return false;

	const qualities = parseAccept(acceptHeader);
	const markdown = qualities.get('text/markdown');
	if (markdown === undefined || markdown <= 0) return false;

	const html = qualities.get('text/html');
	return html === undefined || markdown >= html;
}

function parseAccept(acceptHeader: string): Map<string, number> {
	const qualities = new Map<string, number>();

	for (const range of acceptHeader.split(',')) {
		const [type, ...params] = range.split(';').map((part) => part.trim());
		if (!type) continue;

		const mediaType = type.toLowerCase();
		const quality = parseQuality(params);
		// A media range listed twice keeps its highest quality.
		qualities.set(mediaType, Math.max(quality, qualities.get(mediaType) ?? 0));
	}

	return qualities;
}

function parseQuality(params: string[]): number {
	for (const param of params) {
		const [name, value] = param.split('=').map((part) => part.trim());
		if (name?.toLowerCase() !== 'q') continue;

		const quality = Number(value);
		// RFC 9110 limits q to 0..1 with at most three decimals; treat anything malformed as not acceptable.
		return /^(0(\.\d{0,3})?|1(\.0{0,3})?)$/.test(value ?? '') && quality >= 0 && quality <= 1 ? quality : 0;
	}
	return 1;
}
