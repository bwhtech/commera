import { type AccountResource, create_account_resource } from "./resources/account.js";
import { type CartResource, create_cart_resource } from "./resources/cart.js";
import { type CheckoutResource, create_checkout_resource } from "./resources/checkout.js";
import { type CollectionsResource, create_collections_resource } from "./resources/collections.js";
import { type GiftCardsResource, create_gift_cards_resource } from "./resources/gift_cards.js";
import { type OrdersResource, create_orders_resource } from "./resources/orders.js";
import { type ProductsResource, create_products_resource } from "./resources/products.js";
import { type ReviewsResource, create_reviews_resource } from "./resources/reviews.js";
import { type SearchResource, create_search_resource } from "./resources/search.js";
import { type ShopResource, create_shop_resource } from "./resources/shop.js";
import { type WholesaleResource, create_wholesale_resource } from "./resources/wholesale.js";
import { type WishlistResource, create_wishlist_resource } from "./resources/wishlist.js";
import {
	type CommeraConfig,
	CommeraTransport,
	type ImageUrlOptions,
	type RequestContext,
	type RequestOptions,
} from "./transport.js";

export interface CommeraClient {
	readonly base_url: string;
	readonly public_url: string;
	readonly shop: ShopResource;
	readonly products: ProductsResource;
	readonly collections: CollectionsResource;
	readonly search: SearchResource;
	readonly reviews: ReviewsResource;
	readonly cart: CartResource;
	readonly checkout: CheckoutResource;
	readonly account: AccountResource;
	readonly orders: OrdersResource;
	readonly wishlist: WishlistResource;
	readonly gift_cards: GiftCardsResource;
	readonly wholesale: WholesaleResource;
	/** Create a scoped client for one request without mutating the shared base client. */
	with_context(overrides: RequestContext): CommeraClient;
	/** Call any storefront endpoint under `commera.api.storefront.*`, including custom plugins. */
	request<T>(method: string, options?: RequestOptions): Promise<T>;
	/** Resolve a site-relative asset or page path against `public_url`. */
	asset_url(path: string): string;
	/** Build a resized image URL served by Commera's storefront image endpoint. */
	image_url(path: string, options: ImageUrlOptions): string;
}

function build_client(transport: CommeraTransport): CommeraClient {
	return {
		base_url: transport.base_url,
		public_url: transport.public_url,
		shop: create_shop_resource(transport),
		products: create_products_resource(transport),
		collections: create_collections_resource(transport),
		search: create_search_resource(transport),
		reviews: create_reviews_resource(transport),
		cart: create_cart_resource(transport),
		checkout: create_checkout_resource(transport),
		account: create_account_resource(transport),
		orders: create_orders_resource(transport),
		wishlist: create_wishlist_resource(transport),
		gift_cards: create_gift_cards_resource(transport),
		wholesale: create_wholesale_resource(transport),
		with_context(overrides) {
			return build_client(transport.with_context(overrides));
		},
		request<T>(method: string, options?: RequestOptions) {
			return transport.request<T>(method, options);
		},
		asset_url(path) {
			return transport.asset_url(path);
		},
		image_url(path, options) {
			return transport.image_url(path, options);
		},
	};
}

export function create_commera(config: CommeraConfig): CommeraClient {
	return build_client(new CommeraTransport(config));
}
