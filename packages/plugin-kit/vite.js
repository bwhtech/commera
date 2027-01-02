import { createHash } from 'node:crypto';
import { existsSync, readFileSync, readdirSync, realpathSync } from 'node:fs';
import { createRequire } from 'node:module';
import { basename, dirname, join, relative, resolve, sep } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const API_VERSION = 1;
const KIT_VERSION = JSON.parse(
	readFileSync(new URL('./package.json', import.meta.url), 'utf8'),
).version;
const GRAMMAR = JSON.parse(
	readFileSync(new URL('./places.json', import.meta.url), 'utf8'),
);
const BANNER = `/* commera-plugin-api: ${API_VERSION} */`;
const SHARED = [
	'vue',
	'frappe-ui',
	'frappe-ui/list',
	'frappe-ui/charts',
	'@commera/admin',
];
const SHARED_ROOTS = ['vue', 'frappe-ui', '@commera/admin'];
const STYLESHEET = /\.(css|scss|sass|less|styl|stylus|pcss|postcss)(\?|$)/;
const NAME = /^[a-z0-9][a-z0-9-]{0,39}$/;
const DOTTED_PATH = /^[A-Za-z_]\w*(\.[A-Za-z_]\w*)+$/;
const EMPTY_ENTRY = '\0commera-empty-entry';
const EMPTY_ENTRY_PATH = '__commera_empty_entry__';
const PAGE_ENTRY = '\0commera-page:';
const PAGE_ENTRY_PATH = '__commera_page__/';
const DYNAMIC_FILE = /^\[(\.\.\.)?([^\]]*)\]\.vue$/;
const PARAM = /^[a-z][A-Za-z0-9]{0,39}$/;
const SKIPPED_DIRS = new Set(['node_modules', 'dist']);
const ICON_FILE = 'plugin-icon.svg';
// Contributions that draw nothing (sidebar actions) are declared here; anything that draws UI is a folder.
const CONFIG_FILES = ['plugin.config.ts', 'plugin.config.js'];
const CONFIG_ENTRY = 'plugin.config';
const KIT_ENTRY = fileURLToPath(new URL('./index.js', import.meta.url));
const ICON_LIMIT = 20 * 1024;

const FRAPPE_V1 = new Set([
	'createResource',
	'createListResource',
	'createDocumentResource',
	'useCall',
	'useList',
	'useDoc',
	'useDoctype',
	'useNewDoc',
	'frappeRequest',
	'call',
]);

const FIELD_TYPES = {
	label: 'text',
	icon: 'icon',
	keywords: 'texts',
	requires: 'text',
	condition: 'dotted',
	method: 'dotted',
	confirm: 'text',
	doctype: 'text',
	sidebar: 'boolean',
	fullscreen: 'fullscreen',
	collapseSidebar: 'boolean',
	order: 'number',
};

const SLUG_HINT = '<name>';

function placementTable() {
	return Object.keys(GRAMMAR.places)
		.filter((place) => !GRAMMAR.places[place].config)
		.map((place) =>
			GRAMMAR.places[place].single
				? `  ${place}/index.vue`
				: `  ${place}/${SLUG_HINT}/index.vue`,
		)
		.join('\n');
}

function toPosix(path) {
	return path.split(sep).join('/');
}

function walk(dir, found = []) {
	for (const entry of readdirSync(dir, { withFileTypes: true })) {
		const path = join(dir, entry.name);
		if (entry.isDirectory()) {
			if (!SKIPPED_DIRS.has(entry.name) && !entry.name.startsWith('.'))
				walk(path, found);
		} else if (entry.name.endsWith('.vue')) {
			found.push(path);
		}
	}
	return found;
}

// A `single` place is one slot named after itself; every other place takes one `<name>` folder.
function matchPlacement(folder) {
	if (GRAMMAR.places[folder]?.single) return { place: folder, name: folder };
	const cut = folder.lastIndexOf('/');
	if (cut < 0) return null;
	const place = folder.slice(0, cut);
	if (!GRAMMAR.places[place] || GRAMMAR.places[place].single) return null;
	return { place, name: folder.slice(cut + 1) };
}

function placeOf(folder) {
	const cut = folder.lastIndexOf('/');
	return cut < 0 ? folder : folder.slice(0, cut);
}

function isReserved(folder) {
	return GRAMMAR.reserved.some(
		(reserved) => folder === reserved || folder.startsWith(`${reserved}/`),
	);
}

function levenshtein(left, right) {
	const row = Array.from({ length: right.length + 1 }, (_, index) => index);
	for (let i = 1; i <= left.length; i++) {
		let diagonal = row[0];
		row[0] = i;
		for (let j = 1; j <= right.length; j++) {
			const above = row[j];
			row[j] = Math.min(
				row[j] + 1,
				row[j - 1] + 1,
				diagonal + (left[i - 1] === right[j - 1] ? 0 : 1),
			);
			diagonal = above;
		}
	}
	return row[right.length];
}

function suggest(word, candidates) {
	const [best] = candidates
		.map((candidate) => [candidate, levenshtein(word, candidate)])
		.sort((a, b) => a[1] - b[1]);
	return best && best[1] <= 2 ? ` (did you mean '${best[0]}'?)` : '';
}

class LiteralError extends Error {
	constructor(node, message) {
		super(message);
		this.node = node;
	}
}

function propertyKey(property) {
	if (property.computed) return null;
	if (property.key.type === 'Identifier') return property.key.name;
	if (property.key.type === 'StringLiteral') return property.key.value;
	return null;
}

function evaluateLiteral(node, path) {
	const fail = () => new LiteralError(node, `${path} must be a literal`);
	switch (node.type) {
		case 'StringLiteral':
		case 'NumericLiteral':
		case 'BooleanLiteral':
			return node.value;
		case 'NullLiteral':
			return null;
		case 'TemplateLiteral':
			if (node.expressions.length) throw fail();
			return node.quasis.map((quasi) => quasi.value.cooked).join('');
		case 'UnaryExpression':
			if (node.operator === '-' && node.argument.type === 'NumericLiteral')
				return -node.argument.value;
			throw fail();
		case 'ArrayExpression':
			return node.elements.map((element, index) => {
				if (!element || element.type === 'SpreadElement') throw fail();
				return evaluateLiteral(element, `${path}[${index}]`);
			});
		case 'ObjectExpression': {
			const value = {};
			for (const property of node.properties) {
				if (property.type !== 'ObjectProperty') throw fail();
				const key = propertyKey(property);
				if (key === null)
					throw new LiteralError(property, `${path} keys must be plain names`);
				value[key] = evaluateLiteral(property.value, `${path}.${key}`);
			}
			return value;
		}
		default:
			throw fail();
	}
}

function scriptPosition(script, node) {
	const { line, column } = node.loc.start;
	return line === 1
		? `${script.loc.start.line}:${script.loc.start.column + column}`
		: `${script.loc.start.line + line - 1}:${column + 1}`;
}

function parseScript(compiler, script) {
	const plugins = script.lang === 'ts' ? ['typescript'] : [];
	return compiler.babelParse(script.content, {
		sourceType: 'module',
		plugins,
	}).program.body;
}

function declaresPlugin(statement) {
	return (
		statement.type === 'ExportNamedDeclaration' &&
		statement.declaration?.type === 'VariableDeclaration' &&
		statement.declaration.declarations.some(
			(declarator) => declarator.id.name === 'plugin',
		)
	);
}

// Returns null when the SFC has no plain <script>, or a plain one that never mentions `plugin`.
function readPluginBlock(compiler, file, display) {
	const { descriptor, errors } = compiler.parse(readFileSync(file, 'utf8'), {
		filename: file,
	});
	if (errors.length)
		return {
			errors: errors.map((error) => `${display}: ${error.message}`),
			descriptor,
		};
	const script = descriptor.script;
	if (!script) return { descriptor, plugin: null, errors: [] };
	let body;
	try {
		body = parseScript(compiler, script);
	} catch (error) {
		return { descriptor, errors: [`${display}: ${error.message}`] };
	}
	if (!body.some(declaresPlugin))
		return { descriptor, plugin: null, errors: [] };
	const at = (node) => `${display}:${scriptPosition(script, node)}`;
	const strays = body.filter((statement) => !declaresPlugin(statement));
	const errorsFound = strays.map(
		(statement) =>
			`${at(
				statement,
			)} the plain <script> may only hold \`export const plugin = { … }\`; move other code to <script setup>`,
	);
	const statement = body.find(declaresPlugin);
	const { declaration } = statement;
	const [declarator] = declaration.declarations;
	if (
		declaration.kind !== 'const' ||
		declaration.declarations.length !== 1 ||
		declarator.init?.type !== 'ObjectExpression'
	) {
		errorsFound.push(
			`${at(statement)} write the block as \`export const plugin = { … }\``,
		);
		return { descriptor, plugin: null, errors: errorsFound, declared: true };
	}
	try {
		const plugin = evaluateLiteral(declarator.init, 'plugin');
		return { descriptor, plugin, errors: errorsFound, declared: true };
	} catch (error) {
		if (!(error instanceof LiteralError)) throw error;
		errorsFound.push(`${at(error.node)} ${error.message}`);
		return { descriptor, plugin: null, errors: errorsFound, declared: true };
	}
}

function checkField(key, value, { app, icons }) {
	switch (FIELD_TYPES[key]) {
		case 'text':
			return typeof value === 'string' && value.trim()
				? null
				: `must be non-empty text, got ${JSON.stringify(value)}`;
		case 'texts':
			return Array.isArray(value) &&
				value.length &&
				value.every((text) => typeof text === 'string' && text.trim())
				? null
				: `must be a list of non-empty text, got ${JSON.stringify(value)}`;
		case 'boolean':
			return typeof value === 'boolean'
				? null
				: `must be true or false, got ${JSON.stringify(value)}`;
		case 'fullscreen':
			return typeof value === 'boolean' || value === 'mobile'
				? null
				: `must be true, false, or 'mobile', got ${JSON.stringify(value)}`;
		case 'number':
			return typeof value === 'number' && Number.isFinite(value)
				? null
				: `must be a number, got ${JSON.stringify(value)}`;
		case 'icon':
			if (typeof value !== 'string')
				return `must be an icon name, got ${JSON.stringify(value)}`;
			if (icons && !icons.includes(value))
				return `'${value}' is not a Commera icon${suggest(value, icons)}`;
			return null;
		case 'dotted':
			if (typeof value !== 'string' || !DOTTED_PATH.test(value))
				return `must be a dotted path like my_app.module.function, got ${JSON.stringify(
					value,
				)}`;
			return value.startsWith(`${app}.`)
				? null
				: `'${value}' must start with '${app}.'`;
		default:
			return null;
	}
}

function checkPlugin(plugin, place, hasModule, context) {
	const spec = GRAMMAR.places[place];
	const problems = [];
	for (const [key, value] of Object.entries(plugin)) {
		if (!spec.fields.includes(key)) {
			problems.push(
				`plugin.${key} is not allowed on ${place}${suggest(key, spec.fields)}`,
			);
			continue;
		}
		const problem = checkField(key, value, context);
		if (problem) problems.push(`plugin.${key} ${problem}`);
	}
	for (const key of spec.required) {
		if (!(key in plugin)) problems.push(`plugin.${key} is required`);
	}
	const { declarative } = spec;
	if (spec.module === 'required' && !hasModule)
		problems.push('needs a <template> or <script setup>');
	if (spec.module === 'none' && hasModule)
		problems.push(
			`can't have a <template> or <script setup>; ${place} is declared by the plugin block alone`,
		);
	if (spec.module === 'optional') {
		const declared = declarative in plugin;
		if (hasModule && declared)
			problems.push(
				`has both a template and plugin.${declarative}; keep exactly one`,
			);
		if (!hasModule && !declared)
			problems.push(
				`needs either a template or plugin.${declarative}; it has neither`,
			);
	}
	return problems;
}

export function discoverPlugins(
	sourceDir,
	{ app, compiler, icons = null, warn = () => {} },
) {
	const errors = [];
	const entries = [];
	const seen = new Map();
	const details = new Map();
	for (const file of walk(sourceDir).sort()) {
		const display = toPosix(relative(sourceDir, file));
		const isIndex = basename(file) === 'index.vue';
		const folder = toPosix(dirname(display));
		const placement = isIndex ? matchPlacement(folder) : null;
		const dynamic = basename(file).match(DYNAMIC_FILE);
		if (dynamic) {
			const [, rest, param] = dynamic;
			const problem = getDetailProblem(folder, rest, param, details);
			if (problem === 'reserved') {
				warn(
					`${display} is reserved for a later Commera; it was not built. Name it [...${param}].vue to get the rest of the URL`,
				);
				continue;
			}
			if (problem) errors.push(`${display}: ${problem}`);
			else details.set(folder, { file, param, display });
		}
		const block = readPluginBlock(compiler, file, display);

		if (!placement) {
			if (!block.declared) continue;
			if (isIndex && isReserved(folder)) {
				warn(`${display} is reserved for a later Commera; it was not built`);
				continue;
			}
			const folderPlace = placeOf(folder);
			const validFolderPlaces = Object.keys(GRAMMAR.places).filter(
				(place) => !GRAMMAR.places[place].config,
			);
			if (isIndex && GRAMMAR.places[folderPlace]?.single) {
				errors.push(
					`${display}: '${folderPlace}' is a single placement; move this file to ${folderPlace}/index.vue (no '${basename(
						folder,
					)}' subfolder)`,
				);
			} else {
				errors.push(
					isIndex
						? `${display} declares a plugin block, but '${folderPlace}' isn't a Commera placement${suggest(
								folderPlace,
								validFolderPlaces,
						  )}; valid places:\n${placementTable()}`
						: `${display} declares a plugin block, but only a placement's index.vue may; valid places:\n${placementTable()}`,
				);
			}
			continue;
		}

		if (GRAMMAR.places[placement.place].config) {
			errors.push(
				`${display}: ${placement.place} entries draw nothing, so they go in commera/${CONFIG_FILES[0]}, not in a folder`,
			);
			continue;
		}

		errors.push(...block.errors);
		if (!block.declared) {
			errors.push(
				`${display}: add \`<script>export const plugin = { label: '…' }</script>\``,
			);
			continue;
		}
		if (!NAME.test(placement.name)) {
			errors.push(
				`${display}: '${placement.name}' must be lowercase letters, digits and hyphens (at most 40)`,
			);
			continue;
		}
		if (!block.plugin) continue;

		const { descriptor, plugin } = block;
		const hasModule = Boolean(descriptor.template || descriptor.scriptSetup);
		const problems = checkPlugin(plugin, placement.place, hasModule, {
			app,
			icons,
		});
		errors.push(...problems.map((problem) => `${display}: ${problem}`));
		if (problems.length) continue;

		const key = `${placement.place}/${placement.name}`;
		if (seen.has(key)) {
			errors.push(`${display}: ${key} is already declared by ${seen.get(key)}`);
			continue;
		}
		seen.set(key, display);
		entries.push({
			place: placement.place,
			name: placement.name,
			file,
			entryName: hasModule
				? GRAMMAR.places[placement.place].single
					? placement.place
					: key
				: null,
			plugin,
		});
	}
	for (const [folder, detail] of details) {
		const entry = entries.find(
			(entry) => entry.place === 'pages' && `pages/${entry.name}` === folder,
		);
		if (entry) entry.detail = detail;
		else if (!existsSync(join(sourceDir, folder, 'index.vue')))
			errors.push(
				`${detail.display}: add ${folder}/index.vue; a detail page needs its list page`,
			);
	}
	return { entries, errors };
}

function getDetailProblem(folder, rest, param, details) {
	if (matchPlacement(folder)?.place !== 'pages')
		return 'only a page folder (pages/<name>/) may hold a [...param].vue';
	if (!rest) return 'reserved';
	if (!PARAM.test(param))
		return `'${param}' must be a camelCase prop name, such as [...id].vue`;
	if (details.has(folder))
		return `${folder} already has ${details.get(folder).display}`;
}

// The page stays mounted while its URL changes, so the detail is keyed by its id to load each record fresh.
export function pageEntryCode(entry) {
	const { file, param } = entry.detail;
	return [
		"import { defineComponent, h } from 'vue';",
		"import { usePlugin } from '@commera/admin';",
		`import Page from ${JSON.stringify(entry.file)};`,
		`import Detail from ${JSON.stringify(file)};`,
		'export default defineComponent({',
		'\tsetup() {',
		'\t\tconst { path } = usePlugin();',
		`\t\treturn () => (path.value ? h(Detail, { key: path.value, ${param}: path.value }) : h(Page));`,
		'\t},',
		'});',
	].join('\n');
}

function readHostFile(hostDir, name) {
	const path = join(hostDir, name);
	return existsSync(path) ? JSON.parse(readFileSync(path, 'utf8')) : null;
}

// Bound :class values are left to review: the dashboard's style law already forbids string-built class names.
function staticClasses(source) {
	const template = source.match(/<template>([\s\S]*)<\/template>/)?.[1] ?? '';
	return [...template.matchAll(/\sclass="([^"]*)"/g)]
		.flatMap((match) => match[1].split(/\s+/))
		.filter(Boolean);
}

function stripPlainScript(compiler, code, id) {
	const { descriptor } = compiler.parse(code, { filename: id });
	const script = descriptor.script;
	if (!script) return null;
	const start = code.lastIndexOf('<script', script.loc.start.offset);
	const end = code.indexOf('</script>', script.loc.end.offset) + 9;
	return code.slice(0, start) + code.slice(end);
}

function guard({
	hostDir,
	sourceDir,
	strictHost = false,
	compiler,
	pluginFiles,
	pageEntries,
}) {
	const knownClasses = readHostFile(hostDir, 'classes.json');
	const sharedExports = readHostFile(hostDir, 'shared-exports.json');
	const knownClassSet = knownClasses ? new Set(knownClasses) : null;
	const displayOf = (id) =>
		sourceDir && id && !id.startsWith('\0')
			? toPosix(relative(sourceDir, id.split('?')[0]))
			: id;
	return {
		name: 'commera-plugin-guard',
		enforce: 'pre',
		buildStart() {
			if (!knownClassSet || !sharedExports) {
				const message = `no dashboard build at ${hostDir}; class and import checks skipped (build commera first)`;
				if (strictHost) this.error(message);
				else this.warn(message);
			}
		},
		resolveId(source, importer) {
			if (source.endsWith(EMPTY_ENTRY_PATH)) return EMPTY_ENTRY;
			const pageEntry = source.split(PAGE_ENTRY_PATH)[1];
			if (pageEntries.has(pageEntry)) return `${PAGE_ENTRY}${pageEntry}`;
			const sharesRoot = SHARED_ROOTS.some((name) =>
				source.startsWith(`${name}/`),
			);
			if (sharesRoot && !SHARED.includes(source)) {
				const from = importer ? `${displayOf(importer)}: ` : '';
				this.error(
					`${from}import '${source}' is not shared with app pages${suggest(
						source,
						SHARED,
					)}; use one of ${SHARED.join(', ')}`,
				);
			}
		},
		load(id) {
			if (id === EMPTY_ENTRY) return 'export {};';
			if (id.startsWith(PAGE_ENTRY))
				return pageEntries.get(id.slice(PAGE_ENTRY.length));
		},
		transform(code, id) {
			if (id.includes('/node_modules/')) return;
			if (id.includes('?vue&type=style') || STYLESHEET.test(id)) {
				this.error(
					`${displayOf(
						id,
					)}: app pages ship no CSS; use frappe-ui components and Tailwind classes`,
				);
			}
			if (!id.endsWith('.vue')) return;
			if (knownClassSet) {
				const unknown = [...new Set(staticClasses(code))].filter(
					(name) => !knownClassSet.has(name),
				);
				if (unknown.length) {
					this.warn(
						`${displayOf(
							id,
						)}: classes not in the dashboard's stylesheet yet: ${unknown.join(
							', ',
						)}; run bench build --app commera to add them`,
					);
				}
			}
			// The manifest is the only copy of the block, so dotted paths never reach the browser.
			if (pluginFiles.has(id)) {
				const stripped = stripPlainScript(compiler, code, id);
				if (stripped !== null) return { code: stripped, map: null };
			}
		},
		// The browser would otherwise refuse the module at runtime with "does not provide an export named …".
		generateBundle(_options, bundle) {
			const problems = [];
			for (const chunk of Object.values(bundle)) {
				if (chunk.type !== 'chunk') continue;
				const where = chunk.facadeModuleId
					? displayOf(chunk.facadeModuleId)
					: chunk.fileName;
				for (const [specifier, names] of Object.entries(
					chunk.importedBindings ?? importedBindings(this.parse(chunk.code)),
				)) {
					const callsV1 = (name) =>
						specifier === 'frappe-ui' && FRAPPE_V1.has(name);
					for (const name of names.filter(callsV1)) {
						problems.push(
							`${where}: ${name} calls Frappe's v1 API, which this dashboard reads as null. Use useMethodRead / useMethodAction with a whitelisted method in your app's api.py.`,
						);
					}
					if (!sharedExports || !SHARED.includes(specifier)) continue;
					const available = sharedExports[specifier] ?? [];
					const missing = names.filter(
						(name) =>
							name !== '*' && !callsV1(name) && !available.includes(name),
					);
					if (missing.length) {
						const detail = missing
							.map((name) => `${name}${suggest(name, available)}`)
							.join(', ');
						problems.push(
							`${where}: '${specifier}' does not share ${detail} with app pages${
								specifier === '@commera/admin'
									? ` (or ${hostDir} is from an older Commera: rebuild it with \`bench build --app commera\`)`
									: ''
							}`,
						);
					}
				}
			}
			if (problems.length) this.error(problems.join('\n'));
		},
	};
}

// Rolldown (Vite 8) has no `chunk.importedBindings`, so read the same map off the chunk's own imports.
function importedBindings(program) {
	const bindings = {};
	const add = (source, name) => {
		bindings[source] ??= [];
		if (!bindings[source].includes(name)) bindings[source].push(name);
	};
	const nameOf = (node) => node.name ?? node.value;
	for (const node of program.body) {
		if (!node.source) continue;
		const source = node.source.value;
		bindings[source] ??= [];
		if (node.type === 'ExportAllDeclaration') add(source, '*');
		for (const specifier of node.specifiers ?? []) {
			if (specifier.type === 'ImportDefaultSpecifier') add(source, 'default');
			else if (specifier.type === 'ImportNamespaceSpecifier') add(source, '*');
			else add(source, nameOf(specifier.imported ?? specifier.local));
		}
	}
	return bindings;
}

export function findPluginConfig(sourceDir) {
	return (
		CONFIG_FILES.map((name) => join(sourceDir, name)).find((path) =>
			existsSync(path),
		) ?? null
	);
}

// Bundles the config for Node so the build can read its static fields. Only @commera/plugin-kit may be imported by name:
// `run` gets everything else from its context, and the dashboard's shared modules do not exist outside the browser.
async function evaluateConfig(file, appRoot) {
	const code = await bundleConfig(file, appRoot);
	const module = await import(
		`data:text/javascript;base64,${Buffer.from(code).toString('base64')}`
	);
	return module.default;
}

function bareImportError(source) {
	return `${CONFIG_FILES[0]} may import only definePlugin from @commera/plugin-kit, not '${source}'; run() gets openSettings, navigate, openUrl and toast in its context`;
}

// Vite 8 bundles with Rolldown and ships no esbuild; Vite 5 to 7 ship esbuild and no Rolldown.
async function bundleConfig(file, appRoot) {
	const rolldown = await importOptional(appRoot, 'rolldown');
	if (rolldown) return bundleWithRolldown(rolldown, file);
	return bundleWithEsbuild(requireFromApp(appRoot)('esbuild'), file);
}

async function bundleWithRolldown({ rolldown }, file) {
	const problems = [];
	const bundle = await rolldown({
		input: file,
		platform: 'neutral',
		logLevel: 'silent',
		plugins: [
			{
				name: 'commera-plugin-config',
				resolveId(source) {
					if (source === '@commera/plugin-kit') return KIT_ENTRY;
					if (!/^[^./]/.test(source)) return null;
					problems.push(bareImportError(source));
					return { id: source, external: true };
				},
			},
		],
	});
	// Rolldown resolves only when it generates, so the problems are known after this.
	try {
		const { output } = await bundle.generate({ format: 'esm' });
		if (problems.length) throw new Error(problems.join('; '));
		return output[0].code;
	} finally {
		await bundle.close();
	}
}

async function bundleWithEsbuild(esbuild, file) {
	const result = await esbuild.build({
		entryPoints: [file],
		bundle: true,
		write: false,
		format: 'esm',
		platform: 'neutral',
		logLevel: 'silent',
		plugins: [
			{
				name: 'commera-plugin-config',
				setup(build) {
					build.onResolve({ filter: /^@commera\/plugin-kit$/ }, () => ({
						path: KIT_ENTRY,
					}));
					build.onResolve({ filter: /^[^./]/ }, (args) => ({
						errors: [{ text: bareImportError(args.path) }],
					}));
				},
			},
		],
	});
	return result.outputFiles[0].text;
}

export async function readPluginConfig(sourceDir, { app, appRoot, icons }) {
	const file = findPluginConfig(sourceDir);
	if (!file) return { entries: [], errors: [] };
	const display = basename(file);
	let config;
	try {
		config = await evaluateConfig(file, appRoot);
	} catch (error) {
		const detail =
			error.errors?.map((problem) => problem.text).join('; ') ?? error.message;
		return { entries: [], errors: [`${display}: ${detail}`] };
	}
	if (!config || typeof config !== 'object')
		return {
			entries: [],
			errors: [`${display}: export default definePlugin({ … })`],
		};

	const errors = [];
	const entries = [];
	const places = Object.keys(GRAMMAR.places).filter(
		(place) => GRAMMAR.places[place].config,
	);
	for (const key of Object.keys(config)) {
		if (!places.includes(key))
			errors.push(`${display}: ${key} is not allowed${suggest(key, places)}`);
	}
	for (const place of places) {
		const items = config[place] ?? [];
		if (!Array.isArray(items)) {
			errors.push(`${display}: ${place} must be a list`);
			continue;
		}
		const seen = new Set();
		for (const [index, item] of items.entries()) {
			const where = `${display}: ${place}[${index}]`;
			if (!item || typeof item !== 'object') {
				errors.push(
					`${where}: expected an object, got ${JSON.stringify(item)}`,
				);
				continue;
			}
			const { name, run, ...plugin } = item;
			let validName = true;
			if (!NAME.test(name ?? '')) {
				errors.push(
					`${where}: name ${JSON.stringify(
						name,
					)} must be 1 to 40 lowercase letters, digits, and hyphens`,
				);
				validName = false;
			} else if (seen.has(name)) {
				errors.push(`${where}: '${name}' is already in ${place}`);
				validName = false;
			} else {
				seen.add(name);
			}
			if (typeof run !== 'function')
				errors.push(`${where}: run must be a function`);
			const problems = checkPlugin(plugin, place, true, { app, icons });
			errors.push(...problems.map((problem) => `${where}: ${problem}`));
			if (!validName || problems.length || typeof run !== 'function') continue;
			entries.push({
				place,
				name,
				file,
				entryName: CONFIG_ENTRY,
				plugin,
				fromConfig: true,
			});
		}
	}
	return { entries, errors };
}

function manifestEntry(entry, hashes) {
	const fields = Object.fromEntries(
		GRAMMAR.places[entry.place].fields
			.filter((field) => field in entry.plugin)
			.map((field) => [field, entry.plugin[field]]),
	);
	const module = entry.entryName ? `${entry.entryName}.js` : null;
	return {
		place: entry.place,
		name: entry.name,
		module,
		hash: module ? hashes[module] : null,
		...fields,
	};
}

// The registry reads line 1, so the banner goes on after minification, which would strip or move a plain comment.
function finish({ app, entries, icon }) {
	return {
		name: 'commera-plugin-manifest',
		enforce: 'post',
		generateBundle(_options, bundle) {
			const hashes = {};
			for (const [fileName, chunk] of Object.entries(bundle)) {
				if (chunk.type !== 'chunk' || !chunk.isEntry) continue;
				if (chunk.facadeModuleId === EMPTY_ENTRY) {
					delete bundle[fileName];
					continue;
				}
				chunk.code = `${BANNER}\n${chunk.code}`;
				hashes[fileName] = createHash('sha1')
					.update(chunk.code)
					.digest('hex')
					.slice(0, 8);
			}
			if (icon)
				this.emitFile({ type: 'asset', fileName: ICON_FILE, source: icon });
			const manifest = {
				api_version: API_VERSION,
				kit_version: KIT_VERSION,
				app,
				...(icon ? { icon: ICON_FILE } : {}),
				entries: entries.map((entry) => manifestEntry(entry, hashes)),
			};
			this.emitFile({
				type: 'asset',
				fileName: 'manifest.json',
				source: `${JSON.stringify(manifest, null, '\t')}\n`,
			});
		},
	};
}

// Served as-is under /assets and shown with <img>, so it must also be safe to open directly.
function readAppIcon(sourceDir) {
	const path = join(sourceDir, ICON_FILE);
	if (!existsSync(path)) return { icon: null, errors: [] };
	const source = readFileSync(path, 'utf8');
	const outer = source
		.replace(/<\?xml[\s\S]*?\?>|<!--[\s\S]*?-->|<!DOCTYPE[^>]*>/gi, '')
		.trim();
	const problems = [];
	if (Buffer.byteLength(source) > ICON_LIMIT)
		problems.push(
			`is ${Math.ceil(
				Buffer.byteLength(source) / 1024,
			)} kB; keep it under 20 kB`,
		);
	if (!/^<svg[\s>]/i.test(outer) || !/<\/svg>$/i.test(outer))
		problems.push('must be a single <svg> element');
	if (/<script[\s>]/i.test(source)) problems.push('may not contain <script>');
	if (/\son[a-z]+\s*=/i.test(source))
		problems.push('may not use on* event attributes');
	if (/\s(?:xlink:)?href\s*=\s*(?:"(?!\s*#)|'(?!\s*#)|(?!["'#]))/i.test(source))
		problems.push('may only link to its own #ids');
	return {
		icon: problems.length ? null : source,
		errors: problems.map((problem) => `${ICON_FILE} ${problem}`),
	};
}

function requireFromApp(appRoot) {
	return createRequire(join(appRoot, 'package.json'));
}

function isMissingModule(error) {
	return (
		error?.code === 'MODULE_NOT_FOUND' || error?.code === 'ERR_MODULE_NOT_FOUND'
	);
}

// A package the app may lack: Rolldown sits beside Vite 8, or inside Vite's own node_modules.
async function importOptional(appRoot, name) {
	try {
		return await importFromApp(appRoot, name);
	} catch (error) {
		if (!isMissingModule(error)) throw error;
		try {
			const viteDir = dirname(
				requireFromApp(appRoot).resolve('vite/package.json'),
			);
			return await importFromApp(viteDir, name);
		} catch (nested) {
			if (!isMissingModule(nested)) throw nested;
			return null;
		}
	}
}

// A `link:`ed kit resolves its own imports from apps/commera, where nothing is installed, so this resolves from the app.
// It imports the ESM entry because plugin-vue's CJS build requires Vite's deprecated CJS API.
async function importFromApp(appRoot, name) {
	let packageDir = dirname(requireFromApp(appRoot).resolve(name));
	while (!existsSync(join(packageDir, 'package.json')))
		packageDir = dirname(packageDir);
	const { exports } = JSON.parse(
		readFileSync(join(packageDir, 'package.json'), 'utf8'),
	);
	return import(pathToFileURL(join(packageDir, esmEntry(exports['.']))).href);
}

// plugin-vue 5 maps `.` to `{ import, require }`; plugin-vue 6 ships ESM only and maps it to a plain path.
function esmEntry(entry) {
	return typeof entry === 'string'
		? entry
		: esmEntry(entry.import ?? entry.default);
}

export async function validatePlugin({
	root = process.cwd(),
	app = basename(resolve(root)),
	hostDir,
	sourceDir: sourceDirOption,
	strictHost = false,
} = {}) {
	const appRoot = realpathSync(resolve(root));
	const candidateSource = sourceDirOption
		? resolve(sourceDirOption)
		: join(appRoot, 'commera');
	if (!existsSync(candidateSource)) {
		throw new Error(
			`commera: ${candidateSource} does not exist. Run \`bench commera init\` in ${appRoot} or pass sourceDir.`,
		);
	}
	const sourceDir = realpathSync(candidateSource);
	const resolvedHostDir =
		hostDir ?? resolve(appRoot, '../commera/commera/public/plugin-host');
	let compiler;
	try {
		compiler = requireFromApp(appRoot)('vue/compiler-sfc');
	} catch (error) {
		if (isMissingModule(error)) {
			throw new Error(
				`commera: missing 'vue' in ${appRoot}. Run \`yarn install\` in ${appRoot}.`,
			);
		}
		throw error;
	}
	const icons = readHostFile(resolvedHostDir, 'icons.json');
	const warnings = [];
	const errors = [];
	if (strictHost && !icons) {
		errors.push(
			`no dashboard build at ${resolvedHostDir}; run \`bench build --app commera\` first`,
		);
	}
	const discovered = discoverPlugins(sourceDir, {
		app,
		compiler,
		icons,
		warn: (message) => warnings.push(message),
	});
	const config = await readPluginConfig(sourceDir, { app, appRoot, icons });
	const appIcon = readAppIcon(sourceDir);
	if (existsSync(join(sourceDir, 'icon.svg')))
		warnings.push(
			`commera/icon.svg is not used; rename it to commera/${ICON_FILE}`,
		);
	return {
		appRoot,
		sourceDir,
		resolvedHostDir,
		compiler,
		icons,
		entries: [...discovered.entries, ...config.entries],
		icon: appIcon.icon,
		errors: [
			...errors,
			...discovered.errors,
			...config.errors,
			...appIcon.errors,
		],
		warnings,
	};
}

export default async function commeraPlugin({
	root = process.cwd(),
	app = basename(resolve(root)),
	hostDir,
	sourceDir: sourceDirOption,
	outDir,
	strictHost = false,
} = {}) {
	const validated = await validatePlugin({
		root,
		app,
		hostDir,
		sourceDir: sourceDirOption,
		strictHost,
	});
	const {
		appRoot,
		sourceDir,
		resolvedHostDir,
		compiler,
		icons,
		entries,
		icon,
		errors,
		warnings,
	} = validated;
	let vue;
	try {
		({ default: vue } = await importFromApp(appRoot, '@vitejs/plugin-vue'));
	} catch (error) {
		if (isMissingModule(error)) {
			throw new Error(
				`commera: missing '@vitejs/plugin-vue' in ${appRoot}. Run \`yarn install\` in ${appRoot}.`,
			);
		}
		throw error;
	}
	if (errors.length) {
		throw new Error(
			`commera: ${errors.length} problem${
				errors.length === 1 ? '' : 's'
			} in ${app}/commera\n\n${errors
				.map((error) => `- ${error}`)
				.join('\n')}\n`,
		);
	}
	const pageEntries = new Map(
		entries
			.filter((entry) => entry.detail)
			.map((entry) => [entry.entryName, pageEntryCode(entry)]),
	);
	const moduleEntries = Object.fromEntries(
		entries
			.filter((entry) => entry.entryName)
			.map((entry) => [
				entry.entryName,
				pageEntries.has(entry.entryName)
					? `${PAGE_ENTRY_PATH}${entry.entryName}`
					: entry.file,
			]),
	);
	const pluginFiles = new Set(
		entries.filter((entry) => !entry.fromConfig).map((entry) => entry.file),
	);
	return [
		guard({
			hostDir: resolvedHostDir,
			sourceDir,
			strictHost,
			compiler,
			pluginFiles,
			pageEntries,
		}),
		vue(),
		finish({ app, entries, icon }),
		{
			name: 'commera-plugin-build',
			// plugin.config imports definePlugin; the kit's own index.js is browser-safe, so it is bundled from here.
			resolveId: (source) =>
				source === '@commera/plugin-kit' ? KIT_ENTRY : null,
			buildStart() {
				if (!icons)
					this.warn(`no icons.json at ${resolvedHostDir}; icon check skipped`);
				for (const warning of warnings) this.warn(warning);
			},
			config: () => ({
				root: sourceDir,
				publicDir: false,
				define: { 'process.env.NODE_ENV': JSON.stringify('production') },
				build: {
					outDir: outDir ?? join(appRoot, app, 'public', 'commera'),
					emptyOutDir: true,
					target: 'es2022',
					minify: true,
					sourcemap: false,
					lib: {
						entry: Object.keys(moduleEntries).length
							? moduleEntries
							: { __empty: EMPTY_ENTRY_PATH },
						formats: ['es'],
						fileName: (_format, name) => `${name}.js`,
					},
					rollupOptions: {
						external: SHARED,
						// Vite 8 keeps whitespace in ES libraries, and Rolldown then writes each module's path as a comment.
						output: { chunkFileNames: 'chunks/[name]-[hash].js', minify: true },
					},
				},
			}),
		},
	];
}
