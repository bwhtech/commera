import { LINKS } from './landing.ts';

export const SCREENS = {
	editor: {
		path: '/assets/landing/shots/editor',
		height: 1222,
		alt: 'A clothing collection in the theme editor with filters, sorting, and four products per row.',
	},
	builder: {
		path: '/assets/landing/shots/builder',
		height: 1214,
		alt: 'The theme builder with an AI prompt beside the editable Linen Coast homepage.',
	},
	studio: {
		path: '/assets/customisations/studio',
		height: 730,
		alt: 'A tailor’s queue in Studio with the “Mark as ready” button selected and its settings open.',
	},
	alterations: {
		path: '/assets/customisations/alterations',
		height: 1160,
		alt: 'Seven alterations listed by due date beside Maya’s order. A diagram marks the new hem 3 cm above the original.',
	},
};

export const TOUR = [
	{
		screen: 'editor',
		icon: 'panels-top-left',
		label: 'Theme editor',
		title: 'Go beyond the default look',
		copy: 'Start with a theme you like. Change the colours, rearrange sections, and choose how shoppers browse your products. Preview your store on desktop and mobile before you publish.',
	},
	{
		screen: 'builder',
		icon: 'sparkles',
		label: 'Theme builder',
		title: 'Design a page or a whole new theme',
		copy: 'Describe the look you want to your AI agent, or start with a blank canvas. Use the built-in theme builder to arrange your content, try different layouts, and publish the one you like.',
	},
	{
		screen: 'studio',
		icon: 'layers',
		label: 'Studio',
		title: 'Build the tool your team is missing',
		copy: 'Ask your agent to turn a spreadsheet into an app, or build it visually in Studio. Decide what to track, add your own fields, and link new records to orders or customers.',
		example: 'Here’s an alterations queue for a clothing shop. The tailor can see exactly where to shorten Maya’s trousers by 3 cm.',
	},
	{
		screen: 'alterations',
		icon: 'layout-dashboard',
		label: 'Custom plugin',
		title: 'Put your app where your team works',
		copy: 'Publish your app as a plugin in the Commera dashboard. Your team can open it alongside orders and customers, without switching tools or copying data between them.',
		example: 'The tailor can check the instructions and mark an order ready for pickup without losing their place in the queue.',
	},
] as const;

export const AUTOMATIONS = {
	title: 'Automate everyday tasks',
	copy: 'Send reminders, request reviews, and flag orders for your team. Start with a template or build your own workflow with delays and if/else rules.',
	images: '/assets/customisations/automations/',
	tabs: [
		{
			id: 'workflow',
			label: 'Workflow builder',
			icon: 'workflow',
			alt: 'A workflow that waits five days after delivery, then branches on whether the order total is at least 500.',
			caption: 'Five days after delivery, this store emails customers to ask for a review. For orders of ₹500 or more, the workflow reminds the team to follow up personally instead.',
		},
		{
			id: 'templates',
			label: 'Templates',
			icon: 'layers',
			alt: 'The New automation dialog with six templates for customer follow-ups, order alerts, reviews, and wholesale quotes.',
			caption: 'This store started with the post-delivery review request template. Each template opens as a draft, so you can change the timing, messages, and conditions before you turn it on.',
		},
	],
} as const;

export const CODE = {
	title: 'Connect the tools you already use',
	copy: 'Tell your AI agent which apps you want to connect, what they should share, and how often. Ask it to build a plugin that keeps them in sync.',
	detail: 'You control the server code, too. Define a new type of record, and Frappe Framework creates the database table and API. You or your agent can add custom rules, API endpoints, and scheduled jobs.',
	example: 'A clothing shop could send new alterations to its tailor’s app every hour and get a pickup update as soon as a job is ready.',
};

export const CODE_EXAMPLES = [
	{
		file: 'api.py',
		label: 'Mark a job ready',
		lang: 'python',
		code: `import frappe

@frappe.whitelist(methods=["POST"])
def ready(job_id: str):
    job = frappe.get_doc(
        "Alteration", job_id
    )
    job.check_permission("write")
    job.stage = "Ready"
    job.save()
    return job.stage`,
	},
	{
		file: 'alteration.json',
		label: 'Store a job',
		lang: 'json',
		code: `{
  "name": "Alteration",
  "fields": [
    { "fieldname": "order_ref",
      "fieldtype": "Link",
      "options": "Sales Order",
      "label": "Order" },
    { "fieldname": "stage",
      "fieldtype": "Data",
      "label": "Status" }
  ]
}`,
	},
	{
		file: 'hooks.py',
		label: 'Sync every hour',
		lang: 'python',
		code: `scheduler_events = {
    "hourly": [
        "workshop.sync.send_new_jobs"
    ]
}`,
	},
] as const;

export const AGENT_GUIDE = LINKS.aiAgents + '#connect';
export const SKILLS = 'Use the AI assistant in Commera or connect your own agent. Commera includes skills that show agents how to build themes and dashboard plugins. Ask for a draft, try it out, and tell your agent what to change.';

export const MARKDOWN_STORIES = [
	...TOUR.map(step => ({
		title: step.title,
		copy: [
			step.copy,
			...('example' in step ? [step.example] : []),
			...(step.screen === 'builder' ? [`[Build a theme](${LINKS.themeGuide})`] : []),
		].join('\n\n'),
		...SCREENS[step.screen],
	})),
	{ title: 'Work with your own AI agent', copy: `${SKILLS}\n\n[Connect your agent](${new URL(AGENT_GUIDE, LINKS.site)})` },
	...AUTOMATIONS.tabs.map(({ id, label, alt, caption }) => ({
		title: id === 'workflow' ? AUTOMATIONS.title : label,
		copy: id === 'workflow' ? `${AUTOMATIONS.copy}\n\n${caption}` : caption,
		path: AUTOMATIONS.images + id,
		alt,
	})),
	{
		title: CODE.title,
		copy: [
			CODE.copy,
			CODE.detail,
			CODE.example,
			`[Explore Frappe Framework](${LINKS.framework})`,
			...CODE_EXAMPLES.map(({ file, label, lang, code }) =>
				[`### ${label} (${file})`, '', '```' + lang, code, '```'].join('\n')
			),
		].join('\n\n'),
	},
];
