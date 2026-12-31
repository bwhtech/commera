const images = '/assets/gift-cards/';

export const STORIES = [
	{
		id: 'example',
		label: 'Sending a gift',
		title: 'Make it personal',
		copy: 'Shoppers choose an amount and write a note. Commera emails the gift card right away or on the day they pick.',
		path: images + 'send',
		previewPath: images + 'previews/send',
		alt: 'A shopper chooses a $100 gift card for Maya, adds a note, and picks a delivery date.',
		height: 2290,
		mobileHeight: 1663,
	},
	{
		id: 'balance',
		label: 'Spending a gift card',
		title: 'Give them a reason to come back',
		copy: 'Customers can spend some now and save the rest for later. One click from their email shows what’s left.',
		path: images + 'balance',
		previewPath: images + 'previews/balance',
		alt: 'Maya’s gift card shows her personal message and $65 left to spend.',
		height: 1954,
		mobileHeight: 1663,
	},
	{
		id: 'checkout',
		label: 'Paying at checkout',
		title: 'Pay just the difference',
		copy: 'Shoppers enter their gift card code at checkout and see exactly what’s left to pay.',
		path: images + 'checkout',
		previewPath: images + 'previews/checkout',
		alt: 'A $65 gift card payment brings the amount due on a $90 order down to $25.',
		height: 2684,
		mobileHeight: 1380,
	},
	{
		id: 'dashboard',
		label: 'Gift cards dashboard',
		wide: true,
		title: 'See where the money goes',
		copy: 'Check how much customers have spent and what’s left on their cards. Commera updates your accounts as they shop.',
		path: images + 'overview',
		previewPath: images + 'previews/overview',
		alt: 'The Gift cards dashboard shows active cards, the total unspent balance, and the amount left on each card.',
		height: 1466,
		mobileHeight: 1663,
	},
];

export const QUESTIONS = [
	['Do I need a separate app?', 'No. Gift cards are built into Commera. Turn them on in Settings, choose the amounts you want to sell, and publish the gift card in your store.'],
	['What if the order costs more than the gift card?', 'The customer can use the full balance and pay the rest with another payment method at checkout.'],
	['Can I refund a purchase to a gift card?', 'Yes. You can put money back on the card used for the order or issue a new gift card for the refund.'],
	['Can I send gift cards myself?', 'Yes. Send a single card from your dashboard, or create a batch and download the codes together.'],
	['What if someone loses their gift card?', 'Resend the email from your dashboard. If someone else may have the code, you can freeze the card while you check.'],
] as const;
