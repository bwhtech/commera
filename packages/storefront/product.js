import { post } from './request.js';

// `selected_options` maps an option name to a value's source `value`, never its translated label.
export function select_variant(product, selected_options = {}) {
	const variants = product?.variants ?? [];
	if (variants.length === 1) {
		return variants[0];
	}
	const size_option = product.options.find(
		(option) => !option.values.some((value) => value.handle),
	);
	const size = size_option && selected_options[size_option.name];
	return variants.find((variant) => variant.size === size) ?? null;
}

export async function notify_when_in_stock(item_code) {
	return post('products.notify_when_in_stock', { item_code });
}
