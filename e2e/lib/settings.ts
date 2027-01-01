import type { Api } from './api';

const SETTINGS = 'Commera Settings';

type Settings = Record<string, string | number | null>;

function saveSettings(api: Api, values: Settings) {
	return api.post('frappe.client.set_value', {
		doctype: SETTINGS,
		name: SETTINGS,
		fieldname: values,
	});
}

export async function withSettings<T>(
	api: Api,
	values: Settings,
	run: () => Promise<T>,
) {
	const settings = await api.post<Settings>('frappe.client.get', {
		doctype: SETTINGS,
	});
	const before = Object.fromEntries(
		Object.keys(values).map((field) => [field, settings[field] ?? '']),
	);
	await saveSettings(api, values);
	try {
		return await run();
	} finally {
		await saveSettings(api, before);
	}
}
