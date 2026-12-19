import { expect } from '@playwright/test';
import type { Api } from './api';

type Doc = { name: string; doctype: string; docstatus: number };

type DeliveryNote = Doc & { items: { qty: number }[] };

export type SalesOrder = Doc & {
	status: string;
	custom_ecommerce_status: string;
	custom_ecommerce_payment_mode: string;
	per_delivered: number;
	total: number;
	discount_amount: number;
	grand_total: number;
	rounded_total: number;
	items: { item_code: string; qty: number; rate: number }[];
	taxes: {
		commera_cart_charge?: string;
		description: string;
		tax_amount: number;
	}[];
};

export function getOrder(api: Api, orderName: string) {
	return api.post<SalesOrder>('frappe.client.get', {
		doctype: 'Sales Order',
		name: orderName,
	});
}

export async function getNames(api: Api, doctype: string, filters: unknown) {
	const rows = await api.post<{ name: string }[]>('frappe.client.get_list', {
		doctype,
		filters,
		limit_page_length: 0,
	});
	return [...new Set(rows.map((row) => row.name))];
}

export async function submitDoc(api: Api, doctype: string, name: string) {
	const doc = await api.post<Doc>('frappe.client.get', { doctype, name });
	return api.post<Doc>('frappe.client.submit', { doc });
}

// ERPNext 17 moved the mappers to a sibling `mapper` module; ERPNext 16 keeps them on the doctype.
async function makeDeliveryNote(api: Api, orderName: string) {
	const args = { source_name: orderName };
	try {
		return await api.post<DeliveryNote>(
			'erpnext.selling.doctype.sales_order.mapper.make_delivery_note',
			args,
		);
	} catch (error) {
		if (!String(error).includes('Failed to get method')) throw error;
		return api.post<DeliveryNote>(
			'erpnext.selling.doctype.sales_order.sales_order.make_delivery_note',
			args,
		);
	}
}

export async function deliver(api: Api, orderName: string, qty?: number) {
	const note = await makeDeliveryNote(api, orderName);
	if (qty !== undefined) for (const item of note.items) item.qty = qty;
	const saved = await api.post<Doc>('frappe.client.insert', { doc: note });
	await api.post('frappe.client.submit', { doc: saved });
	return saved.name;
}

export function getDeliveryNotes(api: Api, orderName: string, isReturn: 0 | 1) {
	return getNames(api, 'Delivery Note', [
		['Delivery Note Item', 'against_sales_order', '=', orderName],
		['is_return', '=', isReturn],
		['docstatus', '<', 2],
	]);
}

export function getInvoices(api: Api, orderName: string, isReturn: 0 | 1) {
	return getNames(api, 'Sales Invoice', [
		['Sales Invoice Item', 'sales_order', '=', orderName],
		['is_return', '=', isReturn],
		['docstatus', '=', 1],
	]);
}

type PaymentEntry = {
	name: string;
	paid_amount: number;
	reference_no: string;
	party: string;
};

function getPaymentEntries(api: Api, filters: unknown) {
	return api.post<PaymentEntry[]>('frappe.client.get_list', {
		doctype: 'Payment Entry',
		filters,
		fields: ['name', 'paid_amount', 'reference_no', 'party'],
		limit_page_length: 0,
	});
}

// A refund carries no reference to the order; it is matched to the receipt the way get_refund_status does.
export async function getRefunds(api: Api, orderName: string) {
	const invoices = await getInvoices(api, orderName, 0);
	const receipts = await getPaymentEntries(api, [
		[
			'Payment Entry Reference',
			'reference_name',
			'in',
			[orderName, ...invoices],
		],
		['payment_type', '=', 'Receive'],
		['docstatus', '=', 1],
	]);
	const refunds = new Map<string, PaymentEntry>();
	for (const { reference_no, party } of receipts)
		for (const refund of await getPaymentEntries(api, {
			payment_type: 'Pay',
			docstatus: 1,
			reference_no,
			party,
		}))
			refunds.set(refund.name, refund);
	return [...refunds.values()];
}

// commera.utils.update_so_status_from_related_doc only enqueues the recompute, so the status lands later.
export async function waitForStatus(
	api: Api,
	orderName: string,
	status: string,
) {
	await expect
		.poll(
			async () => (await getOrder(api, orderName)).custom_ecommerce_status,
			{
				timeout: 60_000,
				message: `${orderName} never reached ${status}`,
			},
		)
		.toBe(status);
}

export async function waitForInvoice(api: Api, orderName: string) {
	await expect
		.poll(async () => (await getInvoices(api, orderName, 0)).length, {
			timeout: 60_000,
			message: `${orderName} was never invoiced`,
		})
		.toBe(1);
}

async function retireDocuments(api: Api, doctype: string, names: string[]) {
	for (const name of names) {
		const { docstatus } = await api.post<{ docstatus: number }>(
			'frappe.client.get_value',
			{
				doctype,
				filters: { name },
				fieldname: 'docstatus',
			},
		);
		if (docstatus === 1)
			await api.post('frappe.client.cancel', { doctype, name });
		else if (docstatus === 0)
			await api.post('frappe.client.delete', { doctype, name });
	}
}

export async function retireOrder(api: Api, orderName: string) {
	for (const doctype of ['Commera Event', 'Email Queue'])
		for (const name of await getNames(api, doctype, {
			reference_doctype: 'Sales Order',
			reference_name: orderName,
		}))
			await api.post('frappe.client.delete', { doctype, name });

	const invoiceFilter = (isReturn: number) => [
		['Sales Invoice Item', 'sales_order', '=', orderName],
		['is_return', '=', isReturn],
	];
	const noteFilter = (isReturn: number) => [
		['Delivery Note Item', 'against_sales_order', '=', orderName],
		['is_return', '=', isReturn],
	];
	const invoices = await getNames(api, 'Sales Invoice', invoiceFilter(0));
	const receipts = await getNames(api, 'Payment Entry', [
		[
			'Payment Entry Reference',
			'reference_name',
			'in',
			[orderName, ...invoices],
		],
	]);
	const refunds = (await getRefunds(api, orderName)).map((row) => row.name);

	await retireDocuments(
		api,
		'Sales Invoice',
		await getNames(api, 'Sales Invoice', invoiceFilter(1)),
	);
	await retireDocuments(api, 'Payment Entry', refunds);
	await retireDocuments(
		api,
		'Delivery Note',
		await getNames(api, 'Delivery Note', noteFilter(1)),
	);
	await retireDocuments(
		api,
		'Delivery Note',
		await getNames(api, 'Delivery Note', noteFilter(0)),
	);
	await retireDocuments(api, 'Payment Entry', receipts);
	await retireDocuments(api, 'Sales Invoice', invoices);
	await retireDocuments(api, 'Sales Order', [orderName]);
}
