<script lang="ts">
	/**
	 * The welcome of a station that has moved. The installer brought BirdNET-Pi's history in and had
	 * Wrennie take over, and its settings came over as the account was made: so there are no steps
	 * here, only what came with the station and what didn't, then (on the page after this one) the
	 * switches people turn on and off most, and the way in.
	 */
	import CameOver from '$components/CameOver.svelte';
	import WizardShell from '$components/WizardShell.svelte';
	import { oldApp } from '$lib/oldapp';

	let moved = $state(false);
	let answer = $state<'waiting' | 'late' | 'here'>('waiting');
	const old = $derived(oldApp());
</script>

<svelte:head><title>Welcome · Wrennie</title></svelte:head>

<WizardShell
	overline="Welcome · 1 of 2"
	title="Your station has moved to Wrennie"
	lead="Wrennie now runs your station and is already listening. Here’s what came over from {old}, and the few things that didn’t. You don’t have to set anything up, and you can change it all later in Settings."
>
	<CameOver bind:showing={moved} bind:answer level={2} />
	{#if answer !== 'here'}
		<p class="note" role="status">
			{answer === 'late' ? 'The station hasn’t answered yet. This list will appear as soon as it does.' : 'Getting the list of what came over…'}
		</p>
	{:else if !moved}
		<!-- (Opened on a station that hasn't moved: the steps are the way to set it up.) -->
		<p class="note">This station didn’t move from another app, so there’s nothing to show here. <a href="/setup/station">Set it up step by step</a>.</p>
	{/if}
	{#snippet actions()}
		<a class="btn btn-ink" href="/setup/choices">Next</a>
	{/snippet}
</WizardShell>

<style>
	.note {
		font-size: 13.5px;
		line-height: 1.5;
		color: var(--ink-3);
	}
</style>
