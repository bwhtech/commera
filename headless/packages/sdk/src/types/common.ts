export interface Charge {
	description: string;
	amount: number;
	included?: boolean;
}

export interface TaxGroup {
	label: string;
	total: number;
	lines: Array<Record<string, unknown>>;
}

export interface TaxSummary {
	added: TaxGroup | null;
	included: TaxGroup | null;
}

export interface Stage {
	key: string;
	label: string;
}

export interface Address {
	name: string;
	address_title: string | null;
	address_line1: string;
	address_line2: string | null;
	city: string;
	state: string | null;
	pincode: string | null;
	country: string;
	phone: string | null;
}

export interface Rating {
	average: number;
	count: number;
}

export interface Seo {
	title: string | null;
	custom_title?: boolean;
	description: string | null;
	noindex: boolean;
}

export type SortKey =
	| "default"
	| "price_low"
	| "price_high"
	| "name"
	| "new_arrival"
	| "discount";
