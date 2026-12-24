<script lang="ts">
	/**
	 * The round play button on a row or a card: it plays that recording in the player at the foot
	 * of the app, which carries on from page to page. Pressed again while its recording is
	 * playing, it stops it. Nothing is drawn where there is no recording to play.
	 */
	import { nowPlaying, type Playing } from '$lib/nowplaying.svelte';
	import Icon from './Icon.svelte';

	let {
		clip,
		size = 36,
		solid = false,
		label
	}: {
		clip: Playing | null;
		size?: number;
		/** Filled, for the one main recording on a page. */
		solid?: boolean;
		/** What is played, for "Play …": the bird and when. Defaults to the recording's own name. */
		label?: string;
	} = $props();

	const on = $derived(nowPlaying.is(clip?.src));
	const what = $derived(label ?? clip?.title ?? 'recording');
</script>

{#if clip}
	<button
		class="play-button"
		class:on
		class:solid
		type="button"
		style:--size="{size}px"
		aria-label="{on ? 'Stop' : 'Play'} {what}"
		onclick={(e) => {
			e.preventDefault();
			e.stopPropagation();
			nowPlaying.toggle(clip);
		}}
	>
		<Icon name={on ? 'pause' : 'play'} size={Math.round(size * 0.4)} />
	</button>
{/if}

<style>
	.play-button {
		display: grid;
		place-items: center;
		flex: none;
		width: var(--size);
		height: var(--size);
		padding: 0;
		border: 1px solid var(--line-2);
		border-radius: 50%;
		background: var(--surface);
		color: var(--ink);
		transition:
			background-color 0.16s ease,
			border-color 0.16s ease,
			color 0.16s ease;
	}
	.play-button:hover {
		border-color: var(--ink-3);
	}
	.play-button.solid,
	.play-button.on {
		border-color: var(--primary);
		background: var(--primary);
		color: var(--on-primary);
	}
</style>
