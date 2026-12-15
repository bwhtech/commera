import { defineCollection } from 'astro:content';
import { glob } from 'astro/loaders';
import { z } from 'astro/zod';

const media = z.discriminatedUnion('type', [
	z.object({
		type: z.literal('image'),
		src: z.string(),
		alt: z.string().min(1),
		width: z.int().positive(),
		height: z.int().positive(),
		srcset: z.string().optional(),
	}),
	z.object({
		type: z.literal('video'),
		src: z.string(),
		title: z.string().min(1),
		poster: z.string().optional(),
	}),
	z.object({
		type: z.literal('youtube'),
		id: z.string().regex(/^[\w-]{11}$/),
		title: z.string().min(1),
		poster: z.string(),
	}),
]);

export const collections = {
	releases: defineCollection({
		loader: glob({ pattern: '*.md', base: './src/content/releases' }),
		schema: z.object({
			version: z.string().min(1),
			tag: z.string().optional(),
			date: z.iso.date(),
			title: z.string().min(1),
			summary: z.string().min(1),
			media: z.array(media).default([]),
		}),
	}),
};
