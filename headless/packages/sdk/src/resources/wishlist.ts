import type { CommeraTransport, RequestContext } from "../transport.js";
import type { Wishlist } from "../types/account.js";

export interface WishlistResource {
	get(context?: RequestContext): Promise<Wishlist>;
	add(product: string, context?: RequestContext): Promise<Wishlist>;
	remove(product: string, context?: RequestContext): Promise<Wishlist>;
}

export function create_wishlist_resource(transport: CommeraTransport): WishlistResource {
	return {
		get(context) {
			return transport.get<Wishlist>("wishlist.get_wishlist", undefined, context);
		},
		add(product, context) {
			return transport.post<Wishlist>("wishlist.add_to_wishlist", { product }, context);
		},
		remove(product, context) {
			return transport.post<Wishlist>("wishlist.remove_from_wishlist", { product }, context);
		},
	};
}
