export const INTRO = 'Commera gives you everything you need to manage your orders. Multiple shipments per order, tracking, customer notifications, and much more.';

export const ORDER_NUMBER = '180300';
export const ORDER_IMAGES = `/assets/fulfilment/${ORDER_NUMBER}/`;

export const STORIES = {
	received: {
		step: 'Order Received',
		icon: 'receipt-text',
		title: 'Let\'s start processing!',
		copy: 'Orders show up in your dashboard and you can start packing. You get the complete picture of the order at a glance.',
		alt: `Mira’s paid order #${ORDER_NUMBER} with three items ready to pack.`,
		height: 1302,
		mobileHeight: 1634,
	},
	pack: {
		step: 'Packing started',
		icon: 'package',
		title: 'Time to ship.',
		copy: 'Easily split an order into different packages including different quantities of the same product.',
		alt: 'The camera selected for the first package, with two items left to ship.',
		height: 1074,
		mobileHeight: 1178,
	},
	thermal: {
		step: 'Ready to ship',
		icon: 'tag',
		title: 'Stick the labels.',
		copy: 'Easily generate shipping labels, add tracking IDs, and you are sorted. You don\'t need yet another app to do it.',
		alt: `The printed UPS shipping label for package 2 of order #${ORDER_NUMBER}.`,
		height: 2200,
	},
	email: {
		step: 'Shipped',
		icon: 'mail',
		title: 'It is on the way.',
		copy: 'Commera takes care of notifying the user about their order\'s status each step of the way.',
		alt: 'Mira’s shipping email showing the headphones and their UPS tracking link.',
		height: 2428,
	},
	parcels: {
		step: 'Delivered',
		icon: 'truck',
		title: 'Happiness is delivered.',
		copy: 'You can either manually mark an order delivered or integrate with a shipping provider for automatic updates.',
		alt: `Order #${ORDER_NUMBER} showing the camera delivered, the headphones shipped, and the speaker being packed.`,
		height: 1198,
		mobileHeight: 1792,
	},
};

export const QUESTIONS = [
	['Can I split a quantity across two boxes?', 'Yes. If a customer orders six mugs, you can select four for the first package. The other two stay on the order for the next shipment.'],
	['What if I need to repack a box?', 'While you’re packing, you can move items into a new package or return them to “To ship”. If you already printed a label, print it again after changing the contents.'],
	['Can I pause a shipment?', 'Yes. Put a package on hold and record why, such as a missing apartment number or a delayed pickup. Release it when you’re ready to continue.'],
	['Can I use my usual courier?', 'You can add a courier, tracking number, and tracking link to a parcel. For live rates and label booking, connect a supported shipping provider.'],
];
