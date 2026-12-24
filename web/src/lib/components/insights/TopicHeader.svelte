<script lang="ts">
	/**
	 * The top of an Insights page, under the tabs: its name, one line saying what it answers, and
	 * (on the right) anything to press that acts on the whole page.
	 */
	import type { Snippet } from 'svelte';

	let { title, description = '', children }: { title: string; description?: string; children?: Snippet } = $props();
</script>

<header class="page-top">
	<div class="words">
		<h1 class="page-title">{title}</h1>
		{#if description}<p class="lede">{description}</p>{/if}
	</div>
	{#if children}<div class="page-tools no-print">{@render children()}</div>{/if}
</header>

<style>
	.words {
		min-width: 0;
	}
</style>
