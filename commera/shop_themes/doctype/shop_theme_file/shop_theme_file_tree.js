frappe.treeview_settings['Shop Theme File'] = {
	title: __('Theme Files'),
	get_tree_nodes:
		'commera.shop_themes.doctype.shop_theme_file.shop_theme_file.get_children',
	get_tree_root: false,
	root_label: 'Shop Theme File',
	filters: [
		{
			fieldname: 'theme',
			fieldtype: 'Link',
			options: 'Shop Theme',
			label: __('Theme'),
			get_query: () => ({
				filters: { theme_type: 'Sections', is_standard: 0 },
			}),
		},
	],
	fields: [
		{
			fieldtype: 'Data',
			fieldname: 'file_name',
			label: __('Name'),
			description: __('For example hero.html'),
			reqd: 1,
		},
		{ fieldtype: 'Check', fieldname: 'is_group', label: __('Is Folder') },
	],
	ignore_fields: ['theme'],
	get_label(node) {
		const title = frappe.utils.escape_html(node.title || node.label);
		return node.data?.enabled === 0 ? `${title} (${__('off')})` : title;
	},
	async onload(treeview) {
		if (treeview.opts.filters[0].default) return;
		const [file] = await frappe.db.get_list('Shop Theme File', {
			fields: ['theme'],
			order_by: 'modified desc',
			limit: 1,
		});
		if (file) treeview.page.fields_dict.theme.set_value(file.theme);
	},
};
