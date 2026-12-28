<script lang="ts">
	/** Whose weather a page shows: Open-Meteo gives it away for being named beside it, with a link. */
	let { word = 'Weather data by' }: { word?: string } = $props();
</script>

<span class="from">{word} <a href="https://open-meteo.com/" target="_blank" rel="noopener noreferrer">Open-Meteo.com</a></span>

<style>
	.from {
		font-size: 12.5px;
		color: var(--ink-3);
	}
	a {
		color: inherit;
		text-decoration: underline;
		text-underline-offset: 2px;
	}
	a:hover {
		color: var(--ink);
	}
</style>
