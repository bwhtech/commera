// Behaviours for Commera theme pages built in Frappe Builder, wired by data-commera-* attributes.
// The storefront SDK (window.commera) is already on the page.
(() => {
	const ADDED_LABEL_MS = 2000;
	// The look of the states that blocks mark. :where() has no specificity, so a theme's own rule wins.
	const STATE_STYLES = `
:where([data-commera-active="true" i], [data-commera-active="1"]) { font-weight: 600; text-decoration: underline; text-underline-offset: 4px; }
:where([data-commera-size][aria-pressed="true"]) { outline: 2px solid currentColor; outline-offset: 2px; }
:where([data-commera-size]:disabled) { text-decoration: line-through; }
`;
	let selected_variant_id = null;
	const added_timers = new WeakMap();

	// The SDK's t() translates into the page's language; the raw text is the fallback.
	function t(text) {
		return window.commera?.t ? window.commera.t(text) : text;
	}

	// Builder renders a bound flag as "True", or as an empty value when it is false.
	function is_false(value) {
		return ['', 'false', '0', 'no'].includes(
			(value ?? '').trim().toLowerCase(),
		);
	}

	function is_sold_out(button) {
		return (
			button.disabled ||
			(button.hasAttribute('data-available') &&
				is_false(button.dataset.available))
		);
	}

	function set_message(text) {
		for (const element of document.querySelectorAll(
			'[data-commera-cart-message]',
		)) {
			element.textContent = text;
		}
	}

	function show_cart_count(cart) {
		const count = cart?.total_quantity ?? 0;
		for (const element of document.querySelectorAll(
			'[data-commera-cart-count]',
		)) {
			element.textContent = count;
			element.dataset.count = count;
		}
	}

	function select_size(button) {
		if (is_sold_out(button)) return;
		selected_variant_id = button.getAttribute('data-commera-size');
		for (const size of document.querySelectorAll('[data-commera-size]')) {
			size.setAttribute('aria-pressed', String(size === button));
		}
		set_message('');
	}

	// A chosen size wins; a product sold in one size binds its variant onto the button itself.
	function get_variant_id(button) {
		return (
			selected_variant_id ||
			button.getAttribute('data-commera-add-to-cart') ||
			button.getAttribute('data-commera-buy-now') ||
			null
		);
	}

	function has_sizes() {
		return Boolean(document.querySelector('[data-commera-size]'));
	}

	function get_quantity() {
		const input = document.querySelector('[data-commera-quantity]');
		return Math.max(Number(input?.value) || 1, 1);
	}

	async function add_to_cart(button, then_checkout) {
		const variant_id = get_variant_id(button);
		if (!variant_id) {
			set_message(
				has_sizes()
					? t('Choose a size first.')
					: t('This product is not available.'),
			);
			return;
		}
		button.dataset.busy = '1';
		button.disabled = true;
		try {
			const cart = await window.commera.cart.add_lines([
				{ item_code: variant_id, qty: get_quantity() },
			]);
			if (then_checkout) {
				await go_to_checkout();
				return;
			}
			show_added(button);
			// A theme's cart drawer opens on this.
			window.dispatchEvent(
				new CustomEvent('commera:cart-added', { detail: cart }),
			);
		} catch (error) {
			set_message(error?.message || t('Could not add this to your cart.'));
		} finally {
			button.disabled = false;
			button.removeAttribute('data-busy');
		}
	}

	async function go_to_checkout() {
		try {
			await window.commera.cart.go_to_checkout();
		} catch (error) {
			set_message(error?.message || t('Could not open checkout.'));
		}
	}

	// A second add within the label's time keeps the first label, not "Added to cart".
	function show_added(button) {
		if (!('originalLabel' in button.dataset)) {
			button.dataset.originalLabel = button.textContent;
		}
		clearTimeout(added_timers.get(button));
		button.textContent = t('Added to cart');
		set_message(t('Added to cart.'));
		added_timers.set(
			button,
			setTimeout(() => {
				button.textContent = button.dataset.originalLabel;
				button.removeAttribute('data-original-label');
				added_timers.delete(button);
			}, ADDED_LABEL_MS),
		);
	}

	document.addEventListener('click', (event) => {
		const target = event.target.closest(
			'[data-commera-size], [data-commera-add-to-cart], [data-commera-buy-now], [data-commera-checkout]',
		);
		if (!target) return;
		event.preventDefault();
		if (target.dataset.busy === '1') return;
		if (target.hasAttribute('data-commera-size')) select_size(target);
		else if (target.hasAttribute('data-commera-add-to-cart'))
			add_to_cart(target, false);
		else if (target.hasAttribute('data-commera-buy-now'))
			add_to_cart(target, true);
		else go_to_checkout();
	});

	window.addEventListener('commera:cart-updated', (event) =>
		show_cart_count(event.detail),
	);

	function mark_states() {
		const style = document.createElement('style');
		style.textContent = STATE_STYLES;
		document.head.prepend(style);
		for (const size of document.querySelectorAll('[data-commera-size]')) {
			size.setAttribute('aria-pressed', 'false');
			if (is_sold_out(size)) size.disabled = true;
		}
		for (const item of document.querySelectorAll('[data-commera-active]')) {
			if (!is_false(item.dataset.commeraActive))
				item.setAttribute('aria-current', 'true');
		}
	}

	document.addEventListener('DOMContentLoaded', () => {
		mark_states();
		window.commera?.cart
			.get()
			.then(show_cart_count)
			.catch(() => {});
	});
})();
