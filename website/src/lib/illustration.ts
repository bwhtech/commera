const illustrations = import.meta.glob<string>('../assets/og/*.svg', {
	eager: true,
	query: '?url&no-inline',
	import: 'default',
});

export function illustrationUrl(file: string) {
	return illustrations['../assets/og/' + file];
}
