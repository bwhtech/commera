import type { CommeraTransport, RequestContext } from "../transport.js";
import type {
	AddressFormat,
	ContentPage,
	ContentPageLink,
	Country,
	Localization,
	MarketCountries,
	ShopDetails,
	Sitemap,
	SitemapParams,
} from "../types/shop.js";

export interface ShopResource {
	get(context?: RequestContext): Promise<ShopDetails>;
	get_localization(context?: RequestContext): Promise<Localization>;
	get_page(handle: string, context?: RequestContext): Promise<ContentPage>;
	list_pages(context?: RequestContext): Promise<ContentPageLink[]>;
	get_sitemap(params?: SitemapParams, context?: RequestContext): Promise<Sitemap>;
	list_countries(context?: RequestContext): Promise<Country[]>;
	get_address_format(country: string, context?: RequestContext): Promise<AddressFormat>;
	list_other_market_countries(context?: RequestContext): Promise<MarketCountries[]>;
	get_translations(lang: string, context?: RequestContext): Promise<Record<string, string>>;
	subscribe_to_newsletter(email: string, context?: RequestContext): Promise<void>;
}

export function create_shop_resource(transport: CommeraTransport): ShopResource {
	return {
		get(context) {
			return transport.get<ShopDetails>("shop.get_shop", undefined, context);
		},
		get_localization(context) {
			return transport.get<Localization>("shop.get_localization", undefined, context);
		},
		get_page(handle, context) {
			return transport.get<ContentPage>("shop.get_page", { handle }, context);
		},
		list_pages(context) {
			return transport.get<ContentPageLink[]>("shop.list_pages", undefined, context);
		},
		get_sitemap(params, context) {
			return transport.get<Sitemap>(
				"shop.get_sitemap",
				params ? { kind: params.kind, page: params.page } : undefined,
				context,
			);
		},
		list_countries(context) {
			return transport.get<Country[]>("shop.list_countries", undefined, context);
		},
		get_address_format(country, context) {
			return transport.get<AddressFormat>("shop.get_address_format", { country }, context);
		},
		list_other_market_countries(context) {
			return transport.get<MarketCountries[]>("shop.list_other_market_countries", undefined, context);
		},
		get_translations(lang, context) {
			return transport.get<Record<string, string>>(
				"translations.get_translations",
				{ lang },
				context,
			);
		},
		async subscribe_to_newsletter(email, context) {
			await transport.post<null>("shop.subscribe_to_newsletter", { email }, context);
		},
	};
}
