export const INTRO = 'Give business customers their own prices, respond to quote requests, and manage retail and business orders together.';

export const PRICING = {
	title: 'One catalogue, different prices.',
	copy: 'List each product once. Retail customers see your regular price. When business buyers sign in, they see the price you’ve agreed on.',
};

export const STEPS = [
	{
		label: 'Business accounts',
		title: 'Choose who gets business pricing',
		copy: 'Customers can apply for a business account right from your store. Review each request in your dashboard, choose a price list, and approve the account.',
		path: '/assets/business/account',
		desktop: { width: 1210, height: 432 },
		phone: { width: 780, height: 606 },
		alt: 'June Café’s application in the Commera dashboard with the Cafés & restaurants price list selected.',
	},
	{
		label: 'Quotes',
		title: 'Offer a better price on a bulk order',
		copy: 'Buyers can request a quote from their cart. Adjust item prices or offer free shipping for that order without changing the buyer’s price list.',
		path: '/assets/business/quote',
		desktop: { width: 1210, height: 560 },
		phone: { width: 780, height: 618 },
		alt: 'A quote for 40 bags of House Blend at ₹900 each, with free delivery and a saving of ₹4,000.',
	},
	{
		label: 'Checkout',
		title: 'Go from quote to checkout',
		copy: 'Send a link by email so the buyer can review the quote and pay online. You can also require a purchase order number at checkout.',
		path: '/assets/business/payment',
		desktop: { width: 1330, height: 832 },
		phone: { width: 798, height: 920 },
		alt: 'June Café’s buyer reviews the delivery address, payment method, and PO number before paying ₹36,000.',
	},
	{
		label: 'Orders',
		title: 'All your orders in one place',
		copy: 'Retail and business orders appear side by side in your dashboard. See who’s paid, what’s ready to ship, and what’s already on its way.',
		path: '/assets/business/orders',
		wide: true,
		desktop: { width: 2110, height: 600 },
		phone: { width: 828, height: 904 },
		alt: 'The Orders dashboard shows June Café’s ₹10,000 order, Ananya’s ₹1,250 order, and the café’s earlier ₹36,000 order.',
	},
];

export const QUESTIONS = [
	['Do I need a separate B2B store?', 'No. You can sell to retail and business customers from the same store. Approved buyers see their business prices when they sign in.'],
	['How do I set up business accounts?', 'Turn on Wholesale in your dashboard. Customers can apply from your storefront. Open the customer’s record to review the application and choose a price list.'],
	['Can I give different businesses different prices?', 'Yes. Set a default wholesale price list and assign a different list to individual customers when you agree on special rates.'],
	['Does every business order need a quote?', 'No. Buyers can check out at their assigned prices. If you enable quote requests, they can also ask for a price from the cart. A quote applies only to that order.'],
	['Can I require a purchase order number?', 'Yes. You can require approved business buyers to enter a PO number at checkout.'],
] as const;
