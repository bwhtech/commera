import { getCollection, type CollectionEntry } from 'astro:content';
import { LINKS } from '../../data/landing';

type Release = CollectionEntry<'releases'>;
type Media = Release['data']['media'][number];

export async function getSortedReleases(): Promise<Release[]> {
	return (await getCollection('releases')).sort(
		(a, b) =>
			b.data.date.localeCompare(a.data.date) ||
			b.data.version.localeCompare(a.data.version, 'en', { numeric: true })
	);
}

export async function renderChangelogMarkdown(site: URL): Promise<string> {
	const releases = await getSortedReleases();
	const header = [
		'# Commera Changelog',
		'> New features, improvements, and fixes in Commera, newest first.',
		[
			`- Canonical HTML page: ${new URL('/changelog/', site)}`,
			`- Homepage Markdown: ${new URL('/index.md', site)}`,
			`- GitHub Releases: ${LINKS.github}/releases`,
		].join('\n'),
	];
	const sections = releases.map((release, i) => renderRelease(release, i === 0, site));
	return [header.join('\n\n'), ...sections].join('\n\n---\n\n') + '\n';
}

function renderRelease(release: Release, latest: boolean, site: URL): string {
	const { version, tag, date, title, summary, media } = release.data;
	const github = `${LINKS.github}/releases/tag/${encodeURIComponent(tag ?? version)}`;
	const videos = media.flatMap((item) => mediaLink(item, site) ?? []);
	return [
		`## ${version} — ${title}${latest ? ' (Latest)' : ''}`,
		`Released: ${date} | GitHub release: ${github}`,
		summary,
		videos.length ? videos.join('\n') : '',
		release.body?.trim() ?? '',
	]
		.filter(Boolean)
		.join('\n\n');
}

function mediaLink(item: Media, site: URL): string | undefined {
	if (item.type === 'youtube') return `- Video: [${item.title}](https://www.youtube.com/watch?v=${item.id})`;
	if (item.type === 'video') return `- Video: [${item.title}](${new URL(item.src, site)})`;
}
