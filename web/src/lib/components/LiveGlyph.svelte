<script lang="ts">
	/**
	 * Live's mark in the menus: five bars. While the microphone's sound is playing on this device
	 * they move with its loudness, so the menu itself shows that sound is arriving (and that it is
	 * on, when the speakers are turned down).
	 */
	import { listen } from '$lib/listen.svelte';
	import Icon from './Icon.svelte';

	let { size = 19 }: { size?: number } = $props();

	// The icon's own bars, as shares of its height.
	const BARS = [0.24, 0.6, 0.92, 0.5, 0.24];
	const loud = $derived(Math.min(1, Math.max(0, (listen.level + 70) / 60)));
	const trouble = $derived(listen.state === 'error' || listen.state === 'connecting');
</script>

{#if listen.playing}
	<span class="bars" class:trouble style:width="{size}px" style:height="{size}px" aria-hidden="true">
		{#each BARS as share, i (i)}<span style:height="{Math.round((trouble ? 0.3 : 0.3 + 0.7 * loud) * share * 100)}%"></span>{/each}
	</span>
{:else}
	<Icon name="live" {size} />
{/if}

<style>
	.bars {
		display: inline-flex;
		align-items: center;
		justify-content: space-between;
		flex: none;
		padding: 0 2px;
	}
	.bars span {
		width: 2px;
		min-height: 2px;
		border-radius: 2px;
		background: currentColor;
		transition: height 0.14s ease-out;
	}
	.bars.trouble span {
		opacity: 0.45;
	}
	@media (prefers-reduced-motion: reduce) {
		.bars span {
			transition: none;
		}
	}
</style>
