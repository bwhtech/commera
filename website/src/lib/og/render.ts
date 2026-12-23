import fsSync from 'node:fs';
import fs from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { Resvg } from '@resvg/resvg-js';
import satori from 'satori';
import sharp from 'sharp';
import type { OgArtSpec, OgCardSpec, OgVersusSpec } from '../../data/og';
import { OG_HEIGHT, OG_WIDTH, renderBackdropSvg } from './backdrop';
import { buildCardTree, buildVersusTree, type SatoriNode } from './layout';

const WEBSITE_ROOT = resolveWebsiteRoot();
const ASSETS_DIR = path.join(WEBSITE_ROOT, 'src/assets');

function resolveWebsiteRoot(): string {
	// Vite bundles SSR endpoints into a build folder, so fall back to cwd when bundled.
	const candidates = [
		path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../..'),
		process.cwd(),
		path.join(process.cwd(), 'website'),
	];
	const found = candidates.find((dir) => fsSync.existsSync(path.join(dir, 'src/assets')));
	if (!found) throw new Error(`Could not locate website root from ${process.cwd()}`);
	return found;
}

interface SharedResources {
	fonts: { name: string; data: Buffer; weight: 400 | 700; style: 'normal' }[];
	logoDataUrl: string;
	backdrops: Map<boolean, Buffer>;
}

let cachedResources: Promise<SharedResources> | undefined;

/** Renders a 1200x630 PNG OG card from a declarative card spec. */
export async function renderOgCard(card: OgCardSpec): Promise<Buffer> {
	const resources = await loadResources();
	const hasArt = Boolean(card.art);
	const backdrop = getBackdrop(resources, hasArt);

	const typographyPng = await renderTypography(buildCardTree(card, resources.logoDataUrl), resources);

	const layers: sharp.OverlayOptions[] = [{ input: typographyPng, left: 0, top: 0 }];
	if (card.art) {
		const artOverlay = await composeArtOverlay(card.art);
		if (artOverlay) layers.push(artOverlay);
	}

	return sharp(backdrop).composite(layers).png({ compressionLevel: 9, effort: 7 }).toBuffer();
}

/** Renders a 1200x630 PNG card that sets Commera beside another product. */
export async function renderVersusCard(card: OgVersusSpec): Promise<Buffer> {
	const [resources, scene, rivalLogo] = await Promise.all([
		loadResources(),
		fs.readFile(path.join(ASSETS_DIR, card.scene), 'utf8'),
		fs.readFile(path.join(WEBSITE_ROOT, 'public/assets', card.rival.logo)),
	]);
	const rivalLogoDataUrl = `data:image/svg+xml;base64,${rivalLogo.toString('base64')}`;
	const typography = await renderTypography(buildVersusTree(card, resources.logoDataUrl, rivalLogoDataUrl), resources);
	return sharp(rasterizeSvg(scene)).composite([{ input: typography }]).png({ compressionLevel: 9, effort: 7 }).toBuffer();
}

async function renderTypography(tree: SatoriNode, { fonts }: SharedResources): Promise<Buffer> {
	return rasterizeSvg(await satori(tree as never, { width: OG_WIDTH, height: OG_HEIGHT, fonts }));
}

function loadResources(): Promise<SharedResources> {
	cachedResources ??= (async () => {
		const fontDir = path.join(WEBSITE_ROOT, 'node_modules/@fontsource/dm-sans/files');
		const [regular, bold, logoSvg] = await Promise.all([
			fs.readFile(path.join(fontDir, 'dm-sans-latin-400-normal.woff')),
			fs.readFile(path.join(fontDir, 'dm-sans-latin-700-normal.woff')),
			fs.readFile(path.join(WEBSITE_ROOT, 'public/assets/commera.svg')),
		]);
		return {
			fonts: [
				{ name: 'DM Sans', data: regular, weight: 400, style: 'normal' },
				{ name: 'DM Sans', data: bold, weight: 700, style: 'normal' },
			],
			logoDataUrl: `data:image/svg+xml;base64,${logoSvg.toString('base64')}`,
			backdrops: new Map(),
		};
	})();
	return cachedResources;
}

function getBackdrop(resources: SharedResources, hasArt: boolean): Buffer {
	let cached = resources.backdrops.get(hasArt);
	if (!cached) {
		cached = rasterizeSvg(renderBackdropSvg(hasArt));
		resources.backdrops.set(hasArt, cached);
	}
	return cached;
}

function rasterizeSvg(svg: string): Buffer {
	const resvg = new Resvg(svg, { fitTo: { mode: 'width', value: OG_WIDTH } });
	return Buffer.from(resvg.render().asPng());
}

/** Composites one or more transparent asset layers and clips to card bounds. */
async function composeArtOverlay(art: OgArtSpec): Promise<sharp.OverlayOptions | undefined> {
	const [baseRel, ...restRel] = art.layers;
	if (!baseRel) return undefined;

	let pipeline = sharp(path.join(ASSETS_DIR, baseRel));
	if (restRel.length) {
		pipeline = pipeline.composite(restRel.map((rel) => ({ input: path.join(ASSETS_DIR, rel) })));
	}

	const { data, info } = await pipeline
		.png()
		.toBuffer()
		.then((buf) => sharp(buf).resize({ width: art.width }).ensureAlpha().png().toBuffer({ resolveWithObject: true }));

	// Sharp rejects overlays whose bounds exceed the base image, so crop overhanging transparent margin.
	const cropLeft = Math.max(0, -art.left);
	const cropTop = Math.max(0, -art.top);
	const dstLeft = Math.max(0, art.left);
	const dstTop = Math.max(0, art.top);
	const visibleW = Math.min(info.width - cropLeft, OG_WIDTH - dstLeft);
	const visibleH = Math.min(info.height - cropTop, OG_HEIGHT - dstTop);
	if (visibleW <= 0 || visibleH <= 0) return undefined;

	const cropped =
		cropLeft > 0 || cropTop > 0 || visibleW < info.width || visibleH < info.height
			? await sharp(data)
					.extract({ left: cropLeft, top: cropTop, width: visibleW, height: visibleH })
					.png()
					.toBuffer()
			: data;

	return { input: cropped, left: dstLeft, top: dstTop };
}
