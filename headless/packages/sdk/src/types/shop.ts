import type { Seo } from "./common.js";

export interface MenuItem {
	title: string;
	type: string | null;
	target: string | null;
	url: string | null;
	items: MenuItem[];
}

export interface FooterLink {
	title: string;
	url: string;
}

export interface FooterSection {
	title: string;
	links: FooterLink[];
}

export interface Language {
	code: string;
	name: string;
	endonym: string;
	direction: "ltr" | "rtl" | (string & {});
}

export interface Market {
	handle: string;
	title: string;
	is_primary: boolean;
	default_language: string;
	languages: string[];
	countries: string[];
}

export interface Localization {
	language: Language;
	default_language: Language;
	available_languages: Language[];
	root_prefix: string;
	prefix_codes: string[];
	market: Market | null;
	available_markets: Market[];
	country: string | null;
}

export interface Shop {
	name: string;
	description: string;
	currency: string;
	country: string | null;
	logo: string;
	favicon: string;
	menu: MenuItem[];
	footer: FooterSection[];
}

export interface ShopDetails extends Shop {
	localization: Localization;
}

export interface Country {
	name: string;
	title: string;
}

export interface AddressFormat {
	states: string[];
	state_label: string;
	postcode_label: string;
}

export interface MarketCountries {
	market: string;
	title: string;
	currency: string;
	countries: Country[];
}

export interface ContentPage {
	handle: string;
	title: string;
	body_html: string;
	seo: Seo;
	updated_at: string;
}

export interface ContentPageLink {
	handle: string;
	title: string;
	updated_at: string;
}

export type SitemapKind = "products" | "collections" | "pages";

export interface SitemapEntry {
	handle: string;
	updated_at: string;
}

export interface SitemapParams {
	kind?: SitemapKind | undefined;
	page?: number | undefined;
}

export interface Sitemap {
	total: Partial<Record<SitemapKind, number>>;
	page: number;
	page_size: number;
	products?: SitemapEntry[];
	collections?: SitemapEntry[];
	pages?: SitemapEntry[];
}
