<script lang="ts">
	/**
	 * The tabs across the top of every Insights page: the few readings, each by its plain name, then
	 * (apart, at the end) the way into Research. Each is a page with its own address. On a phone the
	 * row scrolls sideways, and the tab you are on is brought into view.
	 */
	import { page } from '$app/state';
	import Icon from '$components/Icon.svelte';
	import { INSIGHTS_TABS, RESEARCH_PAGES } from '$lib/insights';

	const here = $derived(page.url.pathname.replace(/\/+$/, '') || '/insights');
	// A page that belongs to Research keeps its link marked, so the way back is plain.
	const research = $derived(here === '/insights/research' || RESEARCH_PAGES.some((p) => p.href === here));
	let bar = $state<HTMLElement | null>(null);

	$effect(() => {
		void here;
		const on = bar?.querySelector<HTMLElement>('.on');
		if (bar && on) bar.scrollLeft = on.offsetLeft - bar.offsetLeft - (bar.clientWidth - on.offsetWidth) / 2;
	});
</script>

<div class="insights-tabs no-print">
	<nav class="tabs" aria-label="Insights" bind:this={bar}>
		{#each INSIGHTS_TABS as p (p.href)}
			<a href={p.href} class:on={here === p.href} aria-current={here === p.href ? 'page' : undefined}>{p.label}</a>
		{/each}
		<a href="/insights/research" class="tool" class:on={research} aria-current={here === '/insights/research' ? 'page' : undefined}>
			Research<Icon name="arrowRight" size={16} />
		</a>
	</nav>
</div>

<style>
	.insights-tabs {
		margin-bottom: 20px;
	}
	.tabs a {
		display: inline-flex;
		align-items: center;
		gap: 6px;
	}
	/* Research stands apart at the end of the row: the numbers behind the readings. */
	.tabs .tool {
		margin-left: auto;
		color: var(--moss-ink);
	}
	.tabs .tool:hover,
	.tabs .tool.on {
		color: var(--ink);
	}
	/* On a phone the row runs to the edges of the screen, and scrolls. */
	@media (max-width: 1023px) {
		.insights-tabs {
			margin: -6px -16px 16px;
		}
		.tabs {
			padding: 0 16px;
			gap: 22px;
		}
		.tabs .tool {
			margin-left: 0;
		}
	}
</style>
