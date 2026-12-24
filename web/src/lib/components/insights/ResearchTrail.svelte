<script lang="ts">
	/** Where a Research page sits: Insights, Research, then the page itself. */
	import Icon from '$components/Icon.svelte';

	let { title }: { title: string } = $props();
</script>

<nav class="trail no-print" aria-label="Breadcrumb">
	<a href="/insights">Insights</a>
	<Icon name="chevRight" size={14} />
	<a href="/insights/research">Research</a>
	<Icon name="chevRight" size={14} />
	<span aria-current="page">{title}</span>
</nav>

<style>
	.trail {
		padding-bottom: 6px;
	}
	.trail :global(svg) {
		flex: none;
		opacity: 0.6;
	}
</style>
