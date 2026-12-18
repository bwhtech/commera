import fs from 'node:fs';
import { fileURLToPath } from 'node:url';
import { type Page, chromium } from '@playwright/test';

const BASE = process.env.COMMERA_BASE || 'http://dev.localhost:8000';
const PASSWORD = process.env.COMMERA_ADMIN_PASSWORD || 'admin';
const THEMES_DIR = fileURLToPath(
	new URL('../../commera/public/themes/', import.meta.url),
);
const SOURCES_DIR = fileURLToPath(
	new URL('../../commera/themes/', import.meta.url),
);
const FILES = { light: 'preview.webp', dark: 'preview-dark.webp' };

type Scheme = keyof typeof FILES;
type Theme = { name: string; is_standard: number; is_base: number };

const slug = (theme: string) => theme.toLowerCase().replaceAll(' ', '_');

async function shoot(page: Page, theme: string, scheme: Scheme) {
	await page.emulateMedia({ colorScheme: scheme });
	const params = new URLSearchParams({ theme, page: 'index' });
	await page.goto(`${BASE}/theme_editor_preview?${params}`, {
		waitUntil: 'networkidle',
		timeout: 120000,
	});
	const followsSystem = await page.evaluate(async () => {
		for (const element of document.querySelectorAll<HTMLElement>('.wow')) {
			element.classList.remove('wow');
			element.style.visibility = 'visible';
			element.style.animation = 'none';
		}
		const settled = Promise.all([
			document.fonts.ready,
			...[...document.images].map((image) => image.decode().catch(() => null)),
		]);
		await Promise.race([
			settled,
			new Promise((resolve) => setTimeout(resolve, 10000)),
		]);
		return document.documentElement.dataset.colorScheme === 'System';
	});
	const folder = THEMES_DIR + slug(theme);
	const file = `${folder}/${FILES[scheme]}`;
	if (scheme === 'dark' && !followsSystem) {
		fs.rmSync(file, { force: true });
		return null;
	}
	fs.mkdirSync(folder, { recursive: true });
	const png = await page.screenshot({ type: 'png' });
	const webp = await page.evaluate(async (base64) => {
		const bitmap = await createImageBitmap(
			await (await fetch(`data:image/png;base64,${base64}`)).blob(),
		);
		const canvas = new OffscreenCanvas(bitmap.width, bitmap.height);
		canvas.getContext('2d')?.drawImage(bitmap, 0, 0);
		const blob = await canvas.convertToBlob({
			type: 'image/webp',
			quality: 0.82,
		});
		return [...new Uint8Array(await blob.arrayBuffer())];
	}, png.toString('base64'));
	fs.writeFileSync(file, Buffer.from(webp));
	return file;
}

const browser = await chromium.launch();
try {
	const context = await browser.newContext({
		viewport: { width: 1280, height: 720 },
		deviceScaleFactor: 0.75,
	});
	const login = await context.request.post(`${BASE}/api/method/login`, {
		data: { usr: 'Administrator', pwd: PASSWORD },
	});
	if (!login.ok())
		throw new Error(`login failed at ${BASE}: HTTP ${login.status()}`);
	const reply = await context.request.get(
		`${BASE}/api/method/commera.api.admin.theme.get_editor_data`,
	);
	if (!reply.ok()) throw new Error(`get_editor_data: HTTP ${reply.status()}`);
	const { themes } = (await reply.json()).message as { themes: Theme[] };
	const requested = process.argv.slice(2);
	const shipped = themes.filter(
		(theme) =>
			theme.is_standard &&
			!theme.is_base &&
			fs.existsSync(SOURCES_DIR + slug(theme.name)),
	);
	const page = await context.newPage();
	for (const theme of requested.length
		? shipped.filter((theme) => requested.includes(theme.name))
		: shipped) {
		for (const scheme of Object.keys(FILES) as Scheme[]) {
			const file = await shoot(page, theme.name, scheme);
			if (file)
				console.log(
					`${theme.name} ${scheme}: ${(fs.statSync(file).size / 1024).toFixed(
						1,
					)} KB`,
				);
		}
	}
} finally {
	await browser.close();
}
