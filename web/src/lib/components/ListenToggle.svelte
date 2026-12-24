<script lang="ts">
	/**
	 * The microphone's sound, from any page of a phone: one round button in the bar along the top
	 * that starts it and stops it (a computer's top bar has the same button with its words written
	 * out). What it stops is the sound on this device: the station goes on listening and recording,
	 * and the button says so to anyone who wonders.
	 * Shown only where there is a microphone this person may hear.
	 */
	import { auth } from '$lib/auth.svelte';
	import { listen } from '$lib/listen.svelte';
	import Icon from './Icon.svelte';

	let { size = 30, icon = 13 }: { size?: number; icon?: number } = $props();

	const on = $derived(listen.playing);
	const trouble = $derived(on && (listen.state === 'error' || listen.state === 'connecting'));
	const says = $derived(
		!on
			? 'Hear the microphone live. It keeps playing as you go from page to page.'
			: trouble
				? 'Reconnecting to the microphone… Press to stop.'
				: 'Stop the live sound here. The station keeps listening and recording.'
	);
</script>

{#if auth.canListen && listen.offered}
	<button class="listen-toggle" class:on class:trouble type="button" style:--size="{size}px" onclick={() => listen.toggle()} aria-label={on ? 'Stop listening' : 'Listen live'} title={says}>
		<Icon name={on ? 'stop' : 'headphones'} size={icon} />
	</button>
{/if}

<style>
	.listen-toggle {
		display: grid;
		place-items: center;
		flex: none;
		width: var(--size);
		height: var(--size);
		padding: 0;
		border: 1px solid var(--line);
		border-radius: 50%;
		background: var(--surface);
		color: var(--ink-2);
		transition:
			background-color 0.16s ease,
			border-color 0.16s ease,
			color 0.16s ease;
	}
	.listen-toggle:hover {
		border-color: var(--moss);
		color: var(--moss-ink);
	}
	/* Playing: filled, so a glance at the menu says the sound is on. */
	.listen-toggle.on {
		border-color: transparent;
		background: var(--primary);
		color: var(--on-primary);
	}
	.listen-toggle.on:hover {
		background: var(--primary);
		color: var(--on-primary);
	}
	.listen-toggle.trouble {
		opacity: 0.6;
	}
</style>
