// Behaviours for Commera theme pages built in Frappe Builder, wired by data-commera-* attributes.
// The storefront SDK (window.commera) is already on the page.
(() => {
	const ADDED_LABEL_MS = 2000;
	const MAX_RECIPIENT_NAME_LENGTH = 140;
	const MAX_RECIPIENT_MESSAGE_LENGTH = 250;
	const MAX_SCHEDULE_DAYS = 365;
	const EMAIL_PATTERN = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
	const ISO_DATE_PATTERN = /^(\d{4})-(\d{2})-(\d{2})$/;
	const RECIPIENT_SELECTORS = {
		send_to_recipient: '[data-commera-gift-recipient-send-to-recipient]',
		fields: '[data-commera-gift-recipient-fields]',
		recipient_email:
			'[data-commera-gift-recipient-recipient-email], [data-commera-gift-recipient-email]',
		recipient_name:
			'[data-commera-gift-recipient-recipient-name], [data-commera-gift-recipient-name]',
		recipient_message:
			'[data-commera-gift-recipient-recipient-message], [data-commera-gift-recipient-message]',
		send_on: '[data-commera-gift-recipient-send-on]',
	};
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

	function query_recipient_inputs() {
		return {
			toggle: document.querySelector(RECIPIENT_SELECTORS.send_to_recipient),
			fields: document.querySelector(RECIPIENT_SELECTORS.fields),
			email: document.querySelector(RECIPIENT_SELECTORS.recipient_email),
			name: document.querySelector(RECIPIENT_SELECTORS.recipient_name),
			message: document.querySelector(RECIPIENT_SELECTORS.recipient_message),
			send_on: document.querySelector(RECIPIENT_SELECTORS.send_on),
		};
	}

	function is_recipient_toggle_on(toggle) {
		if (!toggle) return false;
		if (toggle.type === 'checkbox') return Boolean(toggle.checked);
		if (toggle.tagName === 'DETAILS') return Boolean(toggle.open);
		return !is_false(toggle.value || toggle.getAttribute('aria-pressed'));
	}

	function sync_recipient_fields() {
		const { toggle, fields } = query_recipient_inputs();
		if (toggle && fields) fields.hidden = !is_recipient_toggle_on(toggle);
	}

	function validate_send_on(raw_send_on) {
		const match = ISO_DATE_PATTERN.exec(raw_send_on);
		if (!match) return 'Enter a valid send date in YYYY-MM-DD format.';
		const year = Number(match[1]);
		const month = Number(match[2]);
		const day = Number(match[3]);
		const parsed = new Date(year, month - 1, day);
		if (
			parsed.getFullYear() !== year ||
			parsed.getMonth() !== month - 1 ||
			parsed.getDate() !== day
		) {
			return 'Enter a valid send date in YYYY-MM-DD format.';
		}
		const now = new Date();
		const local_today = new Date(
			now.getFullYear(),
			now.getMonth(),
			now.getDate(),
		);
		const max_date = new Date(local_today);
		max_date.setDate(max_date.getDate() + MAX_SCHEDULE_DAYS);
		if (parsed < local_today) return 'Send date cannot be in the past.';
		if (parsed > max_date) {
			return `Send date cannot be more than ${MAX_SCHEDULE_DAYS} days in the future.`;
		}
		return null;
	}

	function collect_gift_recipient_attributes() {
		const inputs = query_recipient_inputs();
		const has_any = Boolean(
			inputs.toggle ||
				inputs.email ||
				inputs.name ||
				inputs.message ||
				inputs.send_on,
		);
		if (!has_any) return { attributes: null, error: null };

		const recipient_email = String(inputs.email?.value ?? '').trim();
		const recipient_name = String(inputs.name?.value ?? '').trim();
		const recipient_message = String(inputs.message?.value ?? '').trim();
		const send_on = String(inputs.send_on?.value ?? '').trim();

		const active = inputs.toggle
			? is_recipient_toggle_on(inputs.toggle)
			: Boolean(
					recipient_email || recipient_name || recipient_message || send_on,
			  );
		if (!active) return { attributes: null, error: null };

		if (!recipient_email) {
			return {
				attributes: null,
				error:
					'Enter a recipient email address to send this gift card as a gift.',
			};
		}
		if (!EMAIL_PATTERN.test(recipient_email)) {
			return {
				attributes: null,
				error: 'Enter a valid recipient email address.',
			};
		}
		if (recipient_name.length > MAX_RECIPIENT_NAME_LENGTH) {
			return {
				attributes: null,
				error: `Recipient name cannot exceed ${MAX_RECIPIENT_NAME_LENGTH} characters.`,
			};
		}
		if (recipient_message.length > MAX_RECIPIENT_MESSAGE_LENGTH) {
			return {
				attributes: null,
				error: `Personal message cannot exceed ${MAX_RECIPIENT_MESSAGE_LENGTH} characters.`,
			};
		}
		if (send_on) {
			const send_on_error = validate_send_on(send_on);
			if (send_on_error) return { attributes: null, error: send_on_error };
		}

		const attributes = {
			send_to_recipient: true,
			recipient_email,
			timezone_offset: new Date().getTimezoneOffset(),
		};
		if (recipient_name) attributes.recipient_name = recipient_name;
		if (recipient_message) attributes.recipient_message = recipient_message;
		if (send_on) attributes.send_on = send_on;
		return { attributes, error: null };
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
		const { attributes, error } = collect_gift_recipient_attributes();
		if (error) {
			set_message(error);
			return;
		}
		const line = { item_code: variant_id, qty: get_quantity() };
		if (attributes) line.attributes = attributes;
		button.dataset.busy = '1';
		button.disabled = true;
		try {
			const cart = await window.commera.cart.add_lines([line]);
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

	document.addEventListener('change', (event) => {
		if (
			event.target?.hasAttribute?.(
				'data-commera-gift-recipient-send-to-recipient',
			)
		) {
			sync_recipient_fields();
		}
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
		sync_recipient_fields();
	}

	document.addEventListener('DOMContentLoaded', () => {
		mark_states();
		window.commera?.cart
			.get()
			.then(show_cart_count)
			.catch(() => {});
	});
})();
