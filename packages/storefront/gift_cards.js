import { date as format_date_sdk } from './format.js';
import { get as get_request, post } from './request.js';
import { t as translate_sdk } from './translate.js';

export const MAX_RECIPIENT_NAME_LENGTH = 140;
export const MAX_RECIPIENT_MESSAGE_LENGTH = 250;
export const MAX_SCHEDULE_DAYS = 365;

const EMAIL_PATTERN = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
const ISO_DATE_PATTERN = /^(\d{4})-(\d{2})-(\d{2})$/;
const TRUTHY_FLAGS = new Set(['1', 'true', 'yes', 'on']);

export async function check_balance(code) {
	return post('gift_cards.check_balance', { code });
}

export async function list_my_gift_cards() {
	return get_request('gift_cards.list_my_gift_cards');
}

export async function get_card_view(token) {
	return get_request('gift_cards.get_card_view', { token });
}

export function is_truthy_flag(value) {
	if (typeof value === 'boolean') return value;
	if (typeof value === 'number') return value !== 0;
	return TRUTHY_FLAGS.has(
		String(value ?? '')
			.trim()
			.toLowerCase(),
	);
}

export function local_iso_date(offset_days = 0, now = new Date()) {
	const value = new Date(now.getFullYear(), now.getMonth(), now.getDate());
	value.setDate(value.getDate() + offset_days);
	const year = value.getFullYear();
	const month = String(value.getMonth() + 1).padStart(2, '0');
	const day = String(value.getDate()).padStart(2, '0');
	return `${year}-${month}-${day}`;
}

export function validate_recipient_draft(
	draft,
	{ now = new Date(), translate = translate_sdk } = {},
) {
	if (!draft || !is_truthy_flag(draft.send_to_recipient)) {
		return { ok: true, field: '', message: '' };
	}
	const email = String(draft.recipient_email ?? '').trim();
	if (!email) {
		return {
			ok: false,
			field: 'recipient_email',
			message: translate(
				'Enter a recipient email address to send this gift card as a gift.',
			),
		};
	}
	if (!EMAIL_PATTERN.test(email)) {
		return {
			ok: false,
			field: 'recipient_email',
			message: translate('Enter a valid recipient email address.'),
		};
	}
	const name = String(draft.recipient_name ?? '').trim();
	if (name.length > MAX_RECIPIENT_NAME_LENGTH) {
		return {
			ok: false,
			field: 'recipient_name',
			message: translate(
				'Recipient name cannot exceed {0} characters.',
				MAX_RECIPIENT_NAME_LENGTH,
			),
		};
	}
	const message = String(draft.recipient_message ?? '').trim();
	if (message.length > MAX_RECIPIENT_MESSAGE_LENGTH) {
		return {
			ok: false,
			field: 'recipient_message',
			message: translate(
				'Personal message cannot exceed {0} characters.',
				MAX_RECIPIENT_MESSAGE_LENGTH,
			),
		};
	}
	const send_on = String(draft.send_on ?? '').trim();
	if (send_on) {
		const date_error = validate_send_on(send_on, { now, translate });
		if (date_error) {
			return { ok: false, field: 'send_on', message: date_error };
		}
	}
	return { ok: true, field: '', message: '' };
}

export function build_recipient_attributes(
	draft,
	{ timezone_offset = new Date().getTimezoneOffset() } = {},
) {
	if (!draft || !is_truthy_flag(draft.send_to_recipient)) {
		return null;
	}
	const attributes = {
		send_to_recipient: '1',
		recipient_email: String(draft.recipient_email ?? '').trim(),
		timezone_offset: String(timezone_offset),
	};
	const name = String(draft.recipient_name ?? '').trim();
	const message = String(draft.recipient_message ?? '').trim();
	const send_on = String(draft.send_on ?? '').trim();
	if (name) attributes.recipient_name = name;
	if (message) attributes.recipient_message = message;
	if (send_on) attributes.send_on = send_on;
	return attributes;
}

export function format_recipient_summary(
	attributes,
	{
		translate = translate_sdk,
		format_date = (value) => format_date_sdk(value, 'medium') || value,
	} = {},
) {
	if (!attributes || typeof attributes !== 'object') return '';
	if (!is_truthy_flag(attributes.send_to_recipient)) return '';
	const name = String(attributes.recipient_name ?? '').trim();
	const email = String(attributes.recipient_email ?? '').trim();
	const send_on = String(attributes.send_on ?? '').trim();
	if (!name && !email) return '';
	const who = name && email ? `${name} (${email})` : name || email;
	const parts = [translate('Recipient: {0}', who)];
	if (send_on) {
		parts.push(translate('Sends on {0}', format_date(send_on) || send_on));
	}
	return parts.join(' · ');
}

function validate_send_on(raw_send_on, { now, translate }) {
	const match = ISO_DATE_PATTERN.exec(raw_send_on);
	if (!match) {
		return translate('Enter a valid send date in YYYY-MM-DD format.');
	}
	const year = Number(match[1]);
	const month = Number(match[2]);
	const day = Number(match[3]);
	const parsed = new Date(year, month - 1, day);
	if (
		parsed.getFullYear() !== year ||
		parsed.getMonth() !== month - 1 ||
		parsed.getDate() !== day
	) {
		return translate('Enter a valid send date in YYYY-MM-DD format.');
	}
	const local_today = new Date(
		now.getFullYear(),
		now.getMonth(),
		now.getDate(),
	);
	const max_date = new Date(local_today);
	max_date.setDate(max_date.getDate() + MAX_SCHEDULE_DAYS);
	if (parsed < local_today) {
		return translate('Send date cannot be in the past.');
	}
	if (parsed > max_date) {
		return translate(
			'Send date cannot be more than {0} days in the future.',
			MAX_SCHEDULE_DAYS,
		);
	}
	return '';
}
