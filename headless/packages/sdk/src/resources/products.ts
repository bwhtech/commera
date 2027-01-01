import type { CommeraTransport, RequestContext } from "../transport.js";
import type {
	Product,
	ProductListParams,
	ProductOption,
	ProductPage,
	ProductVariant,
	WishlistPrice,
} from "../types/catalog.js";

export interface ProductsResource {
	get_list(filters?: ProductListParams, context?: RequestContext): Promise<ProductPage>;
	get(handle: string, context?: RequestContext): Promise<Product>;
	get_wishlist_prices(
		handles: readonly string[],
		context?: RequestContext,
	): Promise<WishlistPrice[]>;
	notify_when_in_stock(item_code: string, context?: RequestContext): Promise<void>;
}

export function create_products_resource(transport: CommeraTransport): ProductsResource {
	return {
		get_list(filters = {}, context) {
			return transport.get<ProductPage>(
				"products.get_products",
				{
					collection: filters.collection,
					query: filters.query,
					brands: filters.brands,
					colors: filters.colors,
					sizes: filters.sizes,
					min_price: filters.min_price,
					max_price: filters.max_price,
					// Frappe parses `on_sale` with cint(), where "true" evaluates to 0.
					on_sale: filters.on_sale ? 1 : undefined,
					sort: filters.sort,
					page: filters.page,
					page_size: filters.page_size,
				},
				context,
			);
		},
		get(handle, context) {
			return transport.get<Product>("products.get_product", { handle }, context);
		},
		get_wishlist_prices(handles, context) {
			return transport.get<WishlistPrice[]>(
				"products.get_wishlist_prices",
				{ handles: JSON.stringify(handles) },
				context,
			);
		},
		async notify_when_in_stock(item_code, context) {
			await transport.post<null>("products.notify_when_in_stock", { item_code }, context);
		},
	};
}

/** Options that pick a variant on this product, excluding sibling color links. */
export function get_variant_options(product: Pick<Product, "options">): ProductOption[] {
	return product.options.filter((option) => !option.values.some((value) => Boolean(value.handle)));
}

/** Match a variant by source option values (never translated display labels). */
export function select_variant(
	product: Pick<Product, "options" | "variants">,
	selected_options: Record<string, string | undefined> = {},
): ProductVariant | null {
	if (product.variants.length === 1) {
		return product.variants[0] ?? null;
	}
	const options = get_variant_options(product);
	if (options.length === 0) {
		return null;
	}
	return (
		product.variants.find((variant) =>
			options.every((option) => {
				const wanted = selected_options[option.name];
				return (
					wanted !== undefined &&
					variant.options.some((entry) => entry.name === option.name && entry.value === wanted)
				);
			}),
		) ?? null
	);
}
