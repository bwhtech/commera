export const policy = {
	india: 'https://www.shopify.com/in/pricing',
	plus: 'https://help.shopify.com/en/manual/intro-to-shopify/pricing-plans/plans-features/shopify-plus-plan',
	countries: 'https://help.shopify.com/en/manual/payments/shopify-payments/supported-countries',
	fees: 'https://help.shopify.com/en/manual/your-account/manage-billing/billing-charges/types-of-charges/third-party-charges/third-party-transaction-fees',
	razorpay: 'https://razorpay.com/pricing/',
	manual: 'https://help.shopify.com/en/manual/payments/manual-payments',
	hosting: 'https://frappe.io/cloud/new/pricing',
	erpnextInventory: 'https://frappe.io/erpnext/open-source-inventory-management-system',
};

export const formatInr = (value: number) =>
	'₹' + value.toLocaleString('en-IN', {
		minimumFractionDigits: Number.isInteger(value) ? 0 : 2,
		maximumFractionDigits: 2,
	});

function compactPlanPrice(country: keyof typeof markets, amount: number) {
	const { symbol } = markets[country];
	if (country === 'IN' && amount >= 100000) return `${symbol}${Number((amount / 100000).toFixed(2))}L`;
	if (amount >= 1000) return `${symbol}${Number((amount / 1000).toFixed(1))}k`;
	return `${symbol}${amount}`;
}

export function planScale(country: keyof typeof markets) {
	const market = markets[country];
	const floors = market.annual.map((amount) => compactPlanPrice(country, amount));
	const tooltips = market.annual.map((amount, index) => {
		const exact = `${market.symbol}${amount.toLocaleString(market.locale)}/mo`;
		return index === 3 ? `From ${exact} (3-year term)` : `From ${exact} (annual)`;
	});
	return {
		symbol: market.symbol,
		floors,
		tooltips,
		basicToAdvanced: `${floors[0]}–${floors[2]}`,
		plusFloor: `${floors[3]}+/mo`,
	};
}

// Plan limits and third-party fee rates (December 2026).
export const plans = [
	{ name: 'Basic', staff: 0, rate: 2 },
	{ name: 'Grow', staff: 5, rate: 1 },
	{ name: 'Advanced', staff: 15, rate: 0.6 },
	{ name: 'Plus', staff: Infinity, rate: 0.2 },
];
export const servers = [
	{ name: 'Starter', specs: '0.5 vCPU · 2 GB' },
	{ name: 'Standard', specs: '1 vCPU · 4 GB' },
	{ name: 'Growth', specs: '2 vCPU · 8 GB' },
	{ name: 'Pro', specs: '4 vCPU · 16 GB' },
	{ name: 'Business', specs: '8 vCPU · 32 GB' },
];
export const markets = {
	IN: {
		locale: 'en-IN', symbol: '₹', monthly: [1994, 7447, 30164, 175000],
		annual: [1499, 5599, 22680, 175000], hosting: [2500, 5000, 10000, 20000, 40000],
		step: 10000, max: 15000000, sales: 5000000,
		tiers: [1000000, 3000000, 10000000],
	},
	US: {
		locale: 'en-US', symbol: '$', monthly: [39, 105, 399, 2300],
		annual: [29, 79, 299, 2300], hosting: [25, 50, 100, 200, 400],
		step: 500, max: 250000, sales: 50000,
		tiers: [10000, 50000, 150000],
	},
};

export interface Scenario {
	country: keyof typeof markets;
	sales: number;
	staff: number;
	billing: 'monthly' | 'annual';
	native: boolean;
	server: number;
}

// Suggest a Frappe Hosting tier by store volume and team size; users can override with any plan.
export function suggestServer(country: keyof typeof markets, sales: number, staff: number) {
	const [starterMax, standardMax, growthMax] = markets[country].tiers;
	if (sales <= starterMax && staff <= 2) return 0;
	if (sales <= standardMax && staff <= 10) return 1;
	if (sales <= growthMax && staff <= 18) return 2;
	return 3;
}

export const example: Scenario = {
	country: 'IN', sales: markets.IN.sales, staff: 10, billing: 'annual', native: false,
	server: suggestServer('IN', markets.IN.sales, 10),
};

export function estimate({ country, staff, sales, billing, native, server }: Scenario) {
	const market = markets[country];
	const money = (value: number) => market.symbol + value.toLocaleString(market.locale, { minimumFractionDigits: Number.isInteger(value) ? 0 : 2 });
	const useShopifyPayments = country === 'US' && native;
	const eligible = plans.map((plan, index) => {
		const base = market[billing][index];
		const rate = useShopifyPayments ? 0 : plan.rate;
		const fee = Math.round(sales * rate) / 100;
		return { ...plan, base, rate, fee, total: base + fee };
	}).filter((plan) => plan.staff >= staff);
	const best = eligible.reduce((a, b) => a.total <= b.total ? a : b);
	const hosting = market.hosting[server];
	const chosen = servers[server];
	const difference = Math.round((best.total - hosting) * 100) / 100;
	const gateway = country === 'IN' ? 'Razorpay' : native ? 'Shopify Payments' : 'a third-party gateway';
	const term = best.name === 'Plus' ? 'Starting price on a three-year Plus contract.'
		: billing === 'annual' ? 'Shopify billed annually, shown per month.' : 'Monthly Shopify billing.';
	const cycle = best.name === 'Plus' ? '3-year term' : billing === 'annual' ? 'Billed yearly' : 'Billed monthly';
	const volume = country === 'IN' && sales >= 10000000 && sales % 100000 === 0
		? '₹' + sales / 10000000 + ' crore'
		: country === 'IN' && sales >= 100000 && sales < 10000000 && sales % 1000 === 0 ? '₹' + sales / 100000 + ' lakh' : money(sales);
	const story = !sales ? 'With no prepaid orders, only the plan and hosting costs remain.'
		: useShopifyPayments ? `On ${volume} through Shopify Payments, neither platform adds a third-party fee.`
		: `On ${volume} through ${gateway}, Shopify ${best.name} adds ${money(best.fee)} in transaction fees. Commera adds ${money(0)}.`;
	const fixed = best.base - hosting;
	let breakdown = 'Only the plan and hosting costs differ.';
	if (best.fee) {
		const gap = money(Math.abs(fixed));
		const fee = money(best.fee);
		if (difference < 0) breakdown = `Hosting costs ${gap} more than the Shopify plan, which also adds ${fee} in fees.`;
		else if (fixed < 0) breakdown = `Shopify adds ${fee} in fees, offset by a ${gap} lower subscription cost.`;
		else breakdown = `${fee} in Shopify transaction fees, plus ${gap} in extra subscription costs.`;
	}
	if (!difference) breakdown = 'The Shopify subscription and fees match the cost of hosting.';
	return {
		story, breakdown, cycle, staff: String(staff), sales: money(sales), people: staff ? staff + ' staff' : 'Owner only',
		plan: best.name, base: money(best.base), rate: sales ? best.rate + '%' : '', fee: money(best.fee),
		gap: money(Math.abs(difference)),
		gapLabel: difference === 0 ? 'Difference' : difference > 0 ? 'Commera saves' : 'Shopify saves',
		winner: (difference === 0 ? 'tie' : difference > 0 ? 'commera' : 'shopify') as 'commera' | 'shopify' | 'tie',
		total: money(best.total), hosting: money(hosting), host: chosen.name,
		hostSpecs: `Frappe Hosting · ${chosen.specs}`, zero: money(0), isPlus: best.name === 'Plus',
		method: country === 'IN' ? 'Via Razorpay' : native ? 'Shopify Payments' : 'Third-party gateway',
		options: [best.name === 'Plus' ? '3-year term' : billing === 'monthly' ? 'Monthly' : 'Annual',
			country === 'US' && !native ? 'Third party' : gateway, chosen.name].join(' · '),
		difference: difference === 0 ? 'Both monthly estimates are equal.'
			: `${difference > 0 ? 'Commera' : 'Shopify'} costs ${money(Math.abs(difference))} less per month.`,
		selection: best === eligible[0] ? `${best.name} is the lowest estimate for this team. ${term}`
			: `${best.name} costs less overall because its transaction rate is lower. ${term}`,
	};
}
