import { faq, featureGroups, type FeatureCell, type RichText } from '../../data/comparison.ts';
import { LINKS } from '../../data/landing.ts';
import { estimate, example, formatMoney, markets, plans, policy, usExample } from '../../data/shopify.ts';

/** Renders the Shopify comparison as Markdown, with the India and US examples side by side. */
export function renderComparisonMarkdown(site: URL): string {
	return [
		'# Commera vs Shopify',
		'> Commerce without a landlord. Everything you need to run your store, and the freedom to change it.',
		'Themes, plugins, and automations on the front. Full accounting and inventory behind them. All open source, on a server you control.',
		`Canonical URL: ${new URL('/vs-shopify/', site)}`,
		...renderCosts(),
		'## It’s not just about the cost',
		'Paying less doesn’t mean settling for less. You get custom checkout, POS, abandoned checkout emails, and unlimited staff, with full inventory and accounting included. And the store is yours to keep.',
		'## Change hosts. Keep your store',
		'If you move to another server, you can take your code, database, and files with you. Your products, customers, orders, and accounts live in one database on your server. You can open it, back it up, and export it.',
		`Commera is open source under AGPL-3.0. You can change the code and run it with any host. Every Frappe Hosting plan gives you full access to your own VM. [View the code on GitHub](${LINKS.github}) · [See Frappe Hosting plans](${policy.hosting})`,
		'## Does Shopify charge you for using your own payment gateway?',
		`Yes. Shopify adds 0.2% to 2% per prepaid order on top of your gateway’s processing charges ([India pricing](${policy.india}), [US pricing](${policy.us})). Commera adds 0%.`,
		`In India, that includes UPI. Manual cash on delivery is exempt from Shopify’s fee. In the US, Shopify drops this fee on orders paid through Shopify Payments. [Read Shopify’s fee policy](${policy.fees})`,
		'## Feature by feature',
		'Where Shopify needs a higher plan, we name it. Where Commera needs another app or falls short, we say so. ✓ marks a Commera advantage.',
		...featureGroups.flatMap(({ short, rest, rows }) => [
			`### ${short}${rest}`,
			table(['Feature', 'Commera', 'Shopify'], rows.map(([name, ours, theirs]) => [name, cell(ours, site), cell(theirs, site)])),
		]),
		'## Before you decide',
		...faq.map(([question, answer]) => `### ${question}\n\n${richText(answer, site)}`),
		`[Start your store](${LINKS.signup}) · [Talk through your migration](${LINKS.onboarding})`,
	].join('\n\n') + '\n';
}

function renderCosts(): string[] {
	const quotes = [
		{ place: 'India', gateway: 'your own payment gateway', bill: estimate(example) },
		{ place: 'US', gateway: 'Shopify Payments', bill: estimate(usExample) },
	];
	const price = (country: keyof typeof markets, index: number) =>
		(['annual', 'monthly'] as const).map((billing) => formatMoney(country, markets[country][billing][index])).join(' / ');
	return [
		'## Monthly cost',
		table(
			['Example', 'Shopify plan', 'Shopify transaction fee', 'Shopify total', 'Commera hosting', 'Commera transaction fee', 'Difference'],
			quotes.map(({ place, gateway, bill }) => [
				`${place}: ${bill.volume} in prepaid sales, ${bill.staff} staff, ${gateway}`,
				`${bill.plan}, ${bill.base}`, `${bill.rate}, ${bill.fee}`, bill.total,
				`${bill.host}, ${bill.hosting}`, `0%, ${bill.zero}`, `${bill.gapLabel} ${bill.gap}`,
			]),
		),
		'Shopify is billed annually in both examples. Estimates exclude payment processing, taxes on fees, apps, setup, and maintenance.',
		'### Shopify plans',
		table(
			['Plan', 'India (annual / monthly billing)', 'US (annual / monthly billing)', 'Additional staff', 'Third-party gateway fee'],
			plans.map(({ name, staff, rate }, index) => {
				const isPlus = name === 'Plus';
				return [
					name,
					isPlus ? `From ${formatMoney('IN', markets.IN.annual[index])}` : price('IN', index),
					isPlus ? `From ${formatMoney('US', markets.US.annual[index])}` : price('US', index),
					staff === Infinity ? 'Unlimited' : String(staff),
					`${rate}%`,
				];
			}),
		),
		'Prices are per month. Plus is the starting price on a three-year contract. Rates are from December 2026.',
	];
}

function cell({ value, note, tiers, tone }: FeatureCell, site: URL): string {
	const main = tiers ? tiers.map((tier) => `${tier.label}: ${tier.value}`).join('; ') : value ? richText(value, site) : '';
	return `${tone === 'win' ? '✓ ' : ''}${main}${note ? ` (${richText(note, site).replace(/\.$/, '')})` : ''}`;
}

function richText(text: RichText, site: URL): string {
	if (typeof text === 'string') return text;
	return text.map((part) => {
		if (typeof part === 'string') return part;
		if ('nowrap' in part) return part.nowrap;
		// The meter repeats the plan name beside it as a price symbol.
		if ('meter' in part) return '';
		return `[${part.text}](${new URL(part.href, site)})`;
	}).join('').replace(/ {2,}/g, ' ');
}

function table(head: string[], rows: string[][]): string {
	return [head, head.map(() => '---'), ...rows].map((row) => `| ${row.join(' | ')} |`).join('\n');
}
