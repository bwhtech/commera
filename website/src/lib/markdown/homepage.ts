import {
	BUILT_IN_ESSENTIALS,
	DASHBOARD_SCREENS,
	DISCOUNT_SCREEN,
	DISCOUNT_TAGS,
	HELPDESK_SCREEN,
	LINKS,
	PAYMENT_PARTNERS,
	PRODUCT_SCREENS,
	SHIPPING_PARTNERS,
	STOREFRONT_SCREENS,
	type ScreenItem,
} from '../../data/landing';

const SUMMARY =
	'Launch your online store with Commera. Take payments, ship orders, and keep inventory and accounting up to date with every sale. ' +
	'An open-source, all-in-one ecommerce platform: free to self-host, with no per-user fees.';

const SELF_HOST_REQUIREMENTS = `${LINKS.github}/blob/HEAD/pyproject.toml#L15-L18`;
const ERPNEXT_REPO = 'https://github.com/frappe/erpnext';

/** Renders the homepage as clean, agent-friendly Markdown. */
export function renderHomepageMarkdown(site: URL): string {
	const sections = [
		renderHeader(),
		renderKeyLinks(site),
		renderStorefront(),
		renderPaymentsAndShipping(),
		renderAgents(),
		renderDashboard(),
		renderFeatures(),
		renderEcosystem(),
		renderPricing(),
		renderGetStarted(),
	];
	return `${sections.join('\n\n')}\n`;
}

function renderHeader(): string {
	return [
		'# Commera',
		`> ${SUMMARY}`,
		'Build your storefront and take orders in one place. Every sale updates your stock and books, so you can skip the spreadsheets.',
	].join('\n\n');
}

function renderKeyLinks(site: URL): string {
	return section('Key links', [
		bullets([
			`Canonical URL: ${new URL('/', site)}`,
			`Docs: ${LINKS.docs}`,
			`GitHub: ${LINKS.github}`,
			`Live storefront demo: ${LINKS.storefront}`,
			`Live dashboard demo: ${LINKS.dashboard}`,
			`Order fulfilment: ${new URL(LINKS.fulfilment, site)}`,
			`AI agents: ${new URL(LINKS.aiAgents, site)}`,
			`Accounting & tax: ${new URL(LINKS.accounting, site)}`,
			`Inventory management: ${new URL(LINKS.inventory, site)}`,
			`Customisations: ${new URL(LINKS.customisations, site)}`,
			`Gift cards: ${new URL(LINKS.giftCards, site)}`,
			`Changelog (Markdown): ${new URL('/changelog.md', site)}`,
			`Sign up: ${LINKS.signup}`,
			`Onboarding call: ${LINKS.onboarding}`,
		]),
	]);
}

function renderStorefront(): string {
	return section('Storefront & Themes', [
		'Spend less time listing. More time selling.',
		screenBullets(PRODUCT_SCREENS),
		'Make your store your own.',
		screenBullets(STOREFRONT_SCREENS),
		`Build your own theme: ${LINKS.themeGuide}`,
	]);
}

function renderPaymentsAndShipping(): string {
	const payments = PAYMENT_PARTNERS.map((partner) => partner.alt).join(', ');
	const shipping = SHIPPING_PARTNERS.map((partner) => `${partner.alt} (${partner.tag.toLowerCase()})`);
	return section('Payments & Shipping', [
		'Get paid and ship with local providers. Shoppers see delivery costs at checkout and pay with a card, a wallet, or a local payment method.',
		bullets([
			`**Built-in payments:** ${payments}. Accept cards, UPI, M-Pesa, digital wallets, and four-part instalments with Tabby.`,
			`**Built-in shipping:** ${shipping.join(', ')}. Show live carrier rates at checkout, print labels, and track every package.`,
			`**Custom integrations:** connect your local bank or regional courier. Build your own plugin: ${LINKS.pluginGuide}`,
		]),
	]);
}

function renderAgents(): string {
	return section('AI Agents & Store Builder', [
		'Built for the agentic era.',
		bullets([
			'**Flow, the agent in your dashboard:** ask in plain words. Flow reads your stock, orders, and sales and shows each step. It asks for your approval before it changes anything. Example tasks: create a discount, list orders to ship, plan a reorder.',
			'**MCP server, out of the box:** connect Claude, ChatGPT, or any other MCP client to your store. Your agent can look up products, orders, and stock in Commera.',
			'**First-class WebMCP support:** a shopper’s AI assistant in the browser can find a size that is in stock and add it to the cart.',
			`**AI store builder:** ${STOREFRONT_SCREENS[0].copy}`,
		]),
	]);
}

function renderDashboard(): string {
	return section('Merchant Dashboard', [
		'Know what to ship next. See what’s paid, what’s packed, and what’s still waiting to go. When a customer asks “Where’s my order?” you can track each parcel right from the order.',
		screenBullets(DASHBOARD_SCREENS),
	]);
}

function renderFeatures(): string {
	return section('Features & Essentials', [
		'Included with every store: promotions, global markets, analytics, reviews, and automated emails. You can skip the extra plugin subscriptions.',
		bullets([
			`**Promotions:** ${DISCOUNT_TAGS.join(', ')}. Set usage limits on coupons, automatic discounts, and free shipping, and try each offer in the Test Cart before it goes live. ${DISCOUNT_SCREEN.copy}`,
			'**Global selling:** markets, currencies, and native RTL. Price per country, serve translated URLs, and switch layouts right to left with a built-in translation manager.',
			'**Analytics:** first-party funnels show where shoppers come from and where they leave checkout. Track AI referrals in Commera or connect GA4 and Meta Pixel.',
			'**Customer notifications:** customise and test twelve built-in emails, including back-in-stock alerts.',
			'**Product reviews:** collect star ratings on every product and approve them in one click.',
		]),
		'### Built-in essentials',
		'Everything else you’d normally pay extra apps for, at no extra cost:',
		bullets(BUILT_IN_ESSENTIALS.map((item) => `**${item.title}:** ${item.copy}`)),
	]);
}

function renderEcosystem(): string {
	return section('Open-Source & Frappe Ecosystem', [
		'More power, right when you need it. Accounting and inventory come built in. Add apps from the Frappe ecosystem as your business grows.',
		`**Powered by ERPNext:** Commera runs on a battle-tested open source ERP with 42,000+ stars on GitHub (${ERPNEXT_REPO}), so stock and books stay in step.`,
		bullets([
			'**Accounting and tax:** close the books without retyping orders. Your accountant can trace each invoice, tax amount, and payment.',
			'**Inventory:** see what’s on hand at each warehouse and trace every delivery, return, and transfer in the stock ledger.',
			'**Financial reports:** see what you keep after costs. Trace a figure in your profit and loss report back to the ledger.',
			'**Manufacturing:** plan materials and track work orders in ERPNext without moving your store.',
		]),
		`**Helpdesk:** powerful customer support, just a click away. When a shopper asks about a missing item, your team can see which parcel it’s in and share the right tracking link in one reply. Example: ${HELPDESK_SCREEN.copy} Learn more: ${LINKS.helpdesk}`,
	]);
}

function renderPricing(): string {
	return section('Pricing', [
		'Free software. No per-user fees. Commera is open source. You pay for hosting and any fees your payment and shipping providers charge.',
		bullets([
			`**Managed hosting:** plans start at $25/mo. Compare plans: ${LINKS.plans}`,
			`**Self-host:** run Commera on your own infrastructure. Code: ${LINKS.github} · Requirements: ${SELF_HOST_REQUIREMENTS}`,
		]),
		'**What’s included?** Your storefront, order management, inventory, accounting, and customer records. Give each teammate their own login at no extra cost.',
		'**Do I need to manage a server?** No. Choose managed hosting and the hosting provider takes care of server maintenance and backups. You can also run Commera on your own server.',
	]);
}

function renderGetStarted(): string {
	return section('Get Started', [
		'Start building with Commera or book a call to plan your move from another platform.',
		bullets([
			`Start your store: ${LINKS.signup}`,
			`Book a setup call: ${LINKS.onboarding}`,
			`View the demo store: ${LINKS.storefront}`,
		]),
	]);
}

function section(title: string, blocks: string[]): string {
	return [`## ${title}`, ...blocks].join('\n\n');
}

function bullets(items: readonly string[]): string {
	return items.map((item) => `- ${item}`).join('\n');
}

function screenBullets(screens: readonly ScreenItem[]): string {
	return bullets(screens.map((screen) => `**${screen.title}:** ${screen.copy}`));
}
