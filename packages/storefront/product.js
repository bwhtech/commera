import { post } from './request.js';

export function get_variant_options(product) {
	return (product?.options ?? []).filter(
		(option) => !option.values.some((value) => value.handle),
	);
}

export function has_options(variant, selected_options) {
	return Object.entries(selected_options).every(([name, value]) =>
		(variant.options ?? []).some(
			(option) => option.name === name && option.value === value,
		),
	);
}

// `selected_options` maps an option name to a value's source `value`, never its translated label.
export function select_variant(product, selected_options = {}) {
	const variants = product?.variants ?? [];
	if (variants.length === 1) {
		return variants[0];
	}
	const options = get_variant_options(product);
	if (!options.length) {
		return null;
	}
	const wanted = Object.fromEntries(
		options.map((option) => [option.name, selected_options[option.name]]),
	);
	return variants.find((variant) => has_options(variant, wanted)) ?? null;
}

export async function notify_when_in_stock(item_code) {
	return post('products.notify_when_in_stock', { item_code });
}
