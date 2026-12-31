import type { APIRoute } from 'astro';
import { LINKS } from '../data/landing';

export const GET: APIRoute = ({ site }) => {
	const base = site ?? new URL(LINKS.site);
	const page = (path: string) => new URL(path, base).href;

	const body = `# Commera

> Commera is an open-source, all-in-one ecommerce platform built on Frappe and ERPNext. It covers storefront themes, payments, shipping, inventory, accounting, helpdesk, and AI agents in one system.

Each page listed below also answers \`Accept: text/markdown\` with a Markdown version, and has a \`.md\` twin at the same path.

## Pages

- [Home](${page('/index.md')}): Product overview, storefront & themes, payments & shipping integrations, AI agents, merchant dashboard, features, Frappe/ERPNext ecosystem, and pricing.
- [Features](${page('/features.md')}): Browse all Commera features and open individual feature guides.
- [Order fulfilment](${page('/features/order-fulfilment.md')}): Split shipments, parcel tracking, shipping labels, and customer emails.
- [Work with AI agents](${page('/features/ai-agents.md')}): Prioritise shipments, plan reorders, build collections in bulk, schedule promotions, and check sales from chat.
- [Accounting and tax](${page('/features/accounting.md')}): Automatic double-entry ERPNext ledger, Profit & Loss, Balance Sheet, Trial Balance, global tax rules, and India GST compliance.
- [Inventory management](${page('/features/inventory-management.md')}): Live variant stock, Committed vs. Available counts, multi-warehouse pickup, ERPNext Stock Ledger, Stock Balance, Projected Qty, Stock Ageing, and back-in-stock alerts.
- [Gift cards](${page('/features/gift-cards.md')}): Sell digital gift cards, schedule delivery, and track balances.
- [Sell to businesses](${page('/features/sell-to-businesses.md')}): Business accounts, customer price lists, quotes, and purchase order numbers.
- [Customisations](${page('/features/customisations.md')}): Edit themes, build dashboard apps in Studio, automate everyday tasks, and connect other systems with plugins.
- [Ecommerce for India](${page('/india.md')}): GST setup, tax invoices, e-Invoicing, GSTR-1, purchase reconciliation, GSTR-3B, UPI, cash on delivery, and Shiprocket.
- [Commera vs Shopify](${page('/vs-shopify.md')}): Monthly costs in India and the US, ownership, payment gateway fees, a feature-by-feature table, and migration questions.
- [Changelog](${page('/changelog.md')}): Full release history with features, improvements, and fixes on a single page.
- [Full Site Markdown](${page('/llms-full.txt')}): Combined single-file Markdown containing the homepage, feature pages, India page, Shopify comparison, and complete changelog.

## Documentation & Code

- [Documentation](${LINKS.docs})
- [Theme Guide](${LINKS.themeGuide})
- [Plugin Guide](${LINKS.pluginGuide})
- [GitHub Repository](${LINKS.github})
- [GitHub Releases](${LINKS.github}/releases)

## Demos & Getting Started

- [Live Storefront Demo](${LINKS.storefront})
- [Live Merchant Dashboard Demo](${LINKS.dashboard})
- [Start a Store](${LINKS.signup})
- [Book an Onboarding Call](${LINKS.onboarding})
- [Frappe Cloud Pricing](${LINKS.plans})
`;

	return new Response(body, {
		headers: { 'Content-Type': 'text/markdown; charset=utf-8' },
	});
};
