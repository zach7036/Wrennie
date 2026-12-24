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
	const old = $derived(oldApp());
</script>

<svelte:head><title>Welcome · Wrennie</title></svelte:head>

<WizardShell
	overline="Welcome · 1 of 2"
	title="Your station has moved to Wrennie"
	lead="Wrennie runs it now, and is listening already. Here is what came over from {old} by itself, and the little that didn’t. There is nothing you have to set up, and all of it can be changed later in Settings."
>
	<CameOver bind:showing={moved} level={2} />
	{#if !moved}
		<!-- (Opened on a station that hasn't moved: the steps are the way to set it up.) -->
		<p class="note">This station hasn’t taken over from another app, so there is nothing to say here. <a href="/setup/station">Set it up step by step</a>.</p>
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
