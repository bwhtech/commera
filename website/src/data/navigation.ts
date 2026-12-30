import { FEATURES } from './features';
import { INDIA } from './india';
import { LINKS } from './landing';

type Link = { label: string; href: string };
type MenuLink = Link & ({ icon: string } | { illustration: string; description: string });

interface Menu {
	label: string;
	groups: { title?: string; links: MenuLink[] }[];
}

export const navigation: (Menu | Link)[] = [
	{
		label: 'Product',
		groups: [
			{
				title: 'Explore features',
				links: [
					{ label: 'All features', href: LINKS.features, icon: 'panels-top-left' },
					FEATURES.aiAgents,
					FEATURES.customisations,
					FEATURES.giftCards,
				],
			},
			{
				title: 'Run your store',
				links: [
					FEATURES.fulfilment,
					FEATURES.inventory,
					FEATURES.accounting,
				],
			},
		],
	},
	{
		label: 'Who it’s for',
		groups: [{
			links: [
				{
					label: FEATURES.business.label,
					href: LINKS.business,
					illustration: FEATURES.business.og.illustration,
					description: 'Prices, quotes, and credit limits',
				},
				{
					label: INDIA.label,
					href: LINKS.india,
					illustration: INDIA.og.illustration,
					description: 'UPI, GST invoices, and delivery',
				},
			],
		}],
	},
	{ label: 'Pricing', href: '/#pricing' },
	{
		label: 'Resources',
		groups: [
			{
				title: 'Learn',
				links: [
					{ label: 'Documentation', href: LINKS.docs, icon: 'book-open' },
					{ label: 'Theme guide', href: LINKS.themeGuide, icon: 'panels-top-left' },
					{ label: 'Plugin guide', href: LINKS.pluginGuide, icon: 'layers' },
					{ label: 'Changelog', href: '/changelog/', icon: 'receipt-text' },
				],
			},
			{
				title: 'Explore',
				links: [
					{ label: 'Demo store', href: LINKS.storefront, icon: 'shopping-bag' },
					{ label: 'Demo dashboard', href: LINKS.dashboard, icon: 'layout-dashboard' },
					{ label: 'Commera vs Shopify', href: '/vs-shopify/', icon: 'chart-column' },
					{ label: 'GitHub', href: LINKS.github, icon: 'code-xml' },
				],
			},
		],
	},
];
