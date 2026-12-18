export default {
	reporter: [
		['list'],
		['html', { open: 'never', outputFolder: 'playwright-report' }],
		['json', { outputFile: 'results.json' }],
	],
};
