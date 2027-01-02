frappe.ui.form.on('Shop Theme', {
	refresh(frm) {
		frm.set_df_property(
			'is_standard',
			'read_only',
			frappe.boot.developer_mode ? 0 : 1,
		);
		if (frm.is_new()) {
			return;
		}
		if (frm.doc.__onload?.is_in_desk) {
			frm.add_custom_button(__('Theme Files'), () =>
				open_theme_files(frm.doc.name),
			);
		}
		frm.sidebar.clear_user_actions();
		frm.add_web_link(`/${frm.doc.route}`, __('Open in Commera'));
		if (frm.doc.theme_settings) {
			return;
		}

		const settings_doctype = `${frm.doc.theme_name} Settings`;
		add_scaffold_button(frm, settings_doctype);
	},
});

function open_theme_files(theme) {
	const treeview = frappe.views.trees['Shop Theme File'];
	if (treeview) treeview.page.fields_dict.theme.set_value(theme);
	frappe.route_options = { theme };
	frappe.set_route('Tree', 'Shop Theme File');
}

async function add_scaffold_button(frm, settings_doctype) {
	const doctype_label = frappe.utils.escape_html(settings_doctype);
	const exists = await frappe.db.exists('DocType', settings_doctype);
	if (exists) {
		frm.dashboard.add_comment(
			__('DocType {0} already exists. Link it in the Theme Settings field.', [
				doctype_label,
			]),
			'yellow',
			true,
		);
		return;
	}

	frm.add_custom_button(__('Scaffold Theme Settings'), () => {
		frappe.confirm(
			__('This will create a new DocType named {0}. Continue?', [
				doctype_label,
			]),
			async () => {
				await frm.call('scaffold_theme_settings');
				frappe.show_alert({
					message: __('Creating {0}. This form refreshes when it is ready.', [
						doctype_label,
					]),
					indicator: 'blue',
				});
			},
		);
	});
}
