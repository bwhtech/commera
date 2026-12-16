import { post } from './request.js';

export function apply({ company_name, notes }) {
	return post('wholesale.apply_for_b2b', { company_name, notes });
}

export function set_po_number(po_no) {
	return post('wholesale.set_checkout_po_number', { po_no });
}
