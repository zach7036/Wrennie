<script lang="ts">
	/**
	 * The top of each of Review's three pages: its name, a line saying what this page of it is for,
	 * whatever tools the page has for its right-hand end, and the way to the other two.
	 */
	import type { Snippet } from 'svelte';
	import { page } from '$app/state';
	import { number } from '$lib/format';
	import { station } from '$lib/station.svelte';

	let {
		lede,
		tools,
		under = false
	}: {
		lede?: Snippet;
		tools?: Snippet;
		/** On a phone the tools go under the sentence, on a line of their own (a search box), and not beside the name. */
		under?: boolean;
	} = $props();

	const parts = [
		{ href: '/review', label: 'To check' },
		{ href: '/review/answers', label: 'Your answers' },
		{ href: '/review/set-aside', label: 'Set aside' }
	];
</script>

<header class="page-top" class:under>
	<div class="words">
		<h1 class="page-title">Review</h1>
		{#if lede}<p class="lede">{@render lede()}</p>{/if}
	</div>
	{#if tools}<div class="page-tools">{@render tools()}</div>{/if}
</header>

<nav class="tabs" aria-label="Review">
	{#each parts as p (p.href)}
		{@const here = page.url.pathname === p.href}
		<a href={p.href} class:on={here} aria-current={here ? 'page' : undefined}>
			{p.label}
			<!-- (The birds asked about, as beside Review in the menu.) -->
			{#if p.href === '/review' && station.reviewCount > 0}<span class="n" aria-label="{number(station.reviewCount)} to check">{number(station.reviewCount)}</span>{/if}
		</a>
	{/each}
</nav>

<style>
	/* (Close above the question, so that a question about a new bird shows whole as the page opens
	   in an ordinary laptop's window.) */
	.page-top {
		padding-bottom: 10px;
	}
	.words {
		min-width: 0;
		flex: 1 1 420px;
	}
	/* One line where the window has the width, so the question under it keeps its place. */
	.page-top .lede {
		max-width: none;
	}
	.tabs {
		margin-bottom: 18px;
	}
	.tabs a {
		padding: 10px 0 10px;
	}
	.n {
		margin-left: 5px;
		font-weight: 500;
		font-variant-numeric: tabular-nums;
		color: var(--ink-3);
	}
	@media (max-width: 760px) {
		/* The name and the tools share the first line; the sentence has the next to itself. */
		.page-top {
			align-items: center;
			padding-bottom: 12px;
		}
		.words {
			display: contents;
		}
		.page-title {
			flex: 1 1 auto;
			order: 1;
		}
		.page-tools {
			order: 2;
		}
		.under .page-tools {
			order: 4;
			flex: 1 1 100%;
		}
		.page-top .lede {
			order: 3;
			flex: 1 1 100%;
			margin-top: 0;
			font-size: 15px;
		}
		.tabs {
			gap: 22px;
			margin-bottom: 16px;
		}
	}
</style>
