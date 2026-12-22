export const INTRO = 'Ready for the new way of working. Commera ships with an inbuilt AI assistant or you can connect your store to your agent of choice via MCP.';

export const FLOW_SECTIONS = [
	{
		id: 'explore-agents',
		title: 'You just have to ask.',
		copy: 'Flow, the assistant in your dashboard, checks orders, payments, stock, and sales together. Ask a question and see what needs your attention first.',
		examples: [
			{
				id: 'ship',
				icon: 'package',
				title: 'Which orders are falling behind?',
				copy: 'Priya’s been waiting longest. Send her two remaining bowls first. Three more orders are ready to ship, and Noah’s cash order needs a call.',
				alt: 'Flow lists five orders, oldest first, and recommends sending Priya her remaining bowls first.',
				typingEnd: 2.8,
			},
			{
				id: 'reorder',
				icon: 'warehouse',
				title: 'What will sell out this week?',
				copy: 'At this pace, cups and bowls will sell out in two days. Based on the last 14 days of sales, Flow recommends 21 cups and 19 bowls to cover the next four weeks.',
				alt: 'Flow suggests 21 cups, 19 bowls, 11 casseroles, and 11 jugs for a total of 62 units.',
				typingEnd: 4.3,
			},
		],
	},
	{
		id: 'take-action',
		title: 'Hand off the busywork.',
		copy: 'Tell Flow what you want done. It finds the right products, shows you what will change, and asks before it updates your store.',
		examples: [
			{
				id: 'collection',
				icon: 'layers',
				title: 'Build a collection in bulk',
				copy: 'Find slow sellers without checking every product. Flow picks out six styles with plenty of stock and no sales in 30 days. Add them to Last Chance in one go.',
			},
			{
				id: 'discount',
				icon: 'tag',
				title: 'Schedule a weekend sale',
				copy: 'Ask for 15% off tableware before you leave on Friday. Check the products and dates, then approve the offer. It starts on Saturday and ends on Sunday.',
				alt: 'Flow shows the proposed offer, waits for approval, and confirms that the discount is scheduled.',
				typingEnd: 4.8,
			},
		],
	},
] as const;

export const BUILDER_SHOWCASE = {
	title: 'Design your storefront with AI.',
	copy: 'Describe the store you want in Frappe Builder. Generate your homepage, product pages, and mobile layout side by side on one canvas, ready to tweak by hand or publish.',
	images: '/assets/ai-agents/bob/',
	height: 1190,
	pages: [
		{
			id: 'home',
			label: 'Home page',
			icon: 'store',
			alt: 'Frappe Builder with the AI assistant open beside Desktop and Mobile canvases for the Forma headphones launch homepage.',
		},
		{
			id: 'product',
			label: 'Product page',
			icon: 'shopping-bag',
			alt: 'Frappe Builder with the AI assistant open beside Desktop and Mobile canvases for the Arc 01 headphone product page.',
		},
	],
} as const;

export const CHAT_EXAMPLES = [
	{
		label: 'Sales',
		prompt: 'How did we do this week?',
		answer: 'Sales reached $12,480 across 94 orders, up 18% from last week. Sunday was your best day.',
	},
	{
		label: 'Orders',
		prompt: 'Who’s been waiting the longest?',
		answer: 'Priya’s order is the oldest. Part of it shipped, but she’s still waiting for two bowls.',
		rows: [['Priya Raman', '2 bowls to send'], ['Daniel Okafor', 'Ready to pack'], ['Lucas Moreau', 'Ready to pack']],
	},
	{
		label: 'Stock',
		prompt: 'What should I reorder first?',
		answer: 'Start with the jade cups and medium bowls. You have one of each left. Here’s what to buy for four weeks.',
		rows: [['Jade cup · 250 ml', '21 units'], ['Medium bowl', '19 units'], ['Delft jug · 1.5 L', '11 units']],
	},
];

export const STORIES = {
	chat: {
		title: 'Connect your own agent.',
		copy: 'Ask Claude or ChatGPT how the week went. Follow up about a late order or low stock, all in the same conversation. You can skip the spreadsheet export.',
	},
	shop: {
		title: 'Shoppers get the AI edge too!',
		copy: 'More and more people are shopping with their AI assistants. Commera uses the WebMCP protocol to make your storefront agent friendly.',
	},
};

export const QUESTIONS: [string, string][] = [
	['Can I see what will change before I approve it?', 'Yes. For example, Flow asks before it creates a collection, then asks again before adding the products. You can approve each step, ask for changes, or decline.'],
	['Can my team use their own AI assistants?', 'Yes. Enable MCP in Settings → AI agents, then connect a compatible assistant with your store’s server URL. Each teammate signs in with their own account and keeps their existing permissions.'],
	['Can I give my assistant store-specific instructions?', 'Yes. Add instructions in Settings → AI agents. For example, tell your assistant when the courier collects parcels or which brands you exclude from promotions.'],
	['Can a shopper’s assistant place an order on its own?', 'In a browser that supports WebMCP, an assistant can check availability and prepare checkout. Commera asks the shopper to review and confirm the order before payment.'],
];

export const MARKDOWN_STORIES = [
	...FLOW_SECTIONS.flatMap(({ title, copy, examples }) => [{ title, copy }, ...examples]),
	{ title: BUILDER_SHOWCASE.title, copy: BUILDER_SHOWCASE.copy },
	STORIES.chat,
	{ title: 'Connect your assistant', copy: QUESTIONS[1][1] },
	STORIES.shop,
];
