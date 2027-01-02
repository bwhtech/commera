frappe.ui.form.on('Shipment', {
	refresh(frm) {
		const provider = frm.doc.custom_shipping_provider;
		if (frm.doc.__islocal || !provider || frm.doc.docstatus === 2) return;

		if (!frm.doc.awb_number) {
			const resuming = Boolean(frm.doc.custom_order_ref);
			frm.add_custom_button(
				resuming ? __('Resume Booking') : __('Buy Label'),
				() =>
					confirm_and_run(
						frm,
						resuming
							? __('Finish the booking already open at {0}?', [
									frappe.utils.escape_html(provider),
							  ])
							: __('Book this parcel with {0}? This buys a real label.', [
									frappe.utils.escape_html(provider),
							  ]),
						'book',
					),
			);
		}

		if (frm.doc.awb_number) {
			frm.add_custom_button(__('Sync Status'), () => run(frm, 'sync_status'));

			if (frm.doc.custom_label_url) {
				frm.add_custom_button(__('Print Label'), () =>
					open_carrier_link(frm.doc.custom_label_url),
				);
			}

			frm.add_custom_button(__('Schedule Pickup'), () =>
				confirm_and_run(
					frm,
					__('Ask the carrier to collect this parcel? A courier will be sent.'),
					'schedule_pickup',
				),
			);

			frm.add_custom_button(__('Generate Manifest'), () =>
				run(frm, 'generate_manifest'),
			);

			if (frm.doc.custom_manifest_url) {
				frm.add_custom_button(__('Print Manifest'), () =>
					open_carrier_link(frm.doc.custom_manifest_url),
				);
			}
		}

		if (
			frm.doc.custom_order_ref &&
			['Draft', 'Ready To Ship', 'Pickup Scheduled'].includes(
				frm.doc.custom_shipment_status,
			)
		) {
			frm.add_custom_button(__('Cancel With Carrier'), () =>
				confirm_and_run(
					frm,
					__('Cancel this shipment with {0}?', [
						frappe.utils.escape_html(provider),
					]),
					'cancel_booking',
				),
			);
		}
	},
});

function open_carrier_link(link) {
	const url = get_web_url(link);
	if (!url) {
		frappe.throw(__('This link from the carrier is not a web address.'));
	}
	window.open(url, '_blank', 'noopener,noreferrer');
}

function get_web_url(link) {
	try {
		const url = new URL(link, window.location.origin);
		return ['http:', 'https:'].includes(url.protocol) ? url.href : null;
	} catch {
		return null;
	}
}

function confirm_and_run(frm, message, method) {
	frappe.confirm(message, () => run(frm, method));
}

async function run(frm, method) {
	await frappe.call({
		method: `commera.shipping.shipment.${method}`,
		args: { shipment: frm.doc.name },
		freeze: true,
		freeze_message: __('Talking to the carrier...'),
	});
	await frm.reload_doc();
}
