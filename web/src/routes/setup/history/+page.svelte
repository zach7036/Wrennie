<script lang="ts">
	import ComingOver from '$components/ComingOver.svelte';
	import WizardShell from '$components/WizardShell.svelte';
	import { auth } from '$lib/auth.svelte';
	import { oldApp } from '$lib/oldapp';

	let brought = $state(false);
	// On a station that has moved there is nothing to bring: it came with the station.
	const moved = $derived(!!auth.me?.moved);
	const old = $derived(oldApp());
</script>

<svelte:head><title>History · Setting up · Wrennie</title></svelte:head>

<WizardShell
	step={4}
	title={moved ? `Everything from ${old} is here` : `Coming from ${old}?`}
	lead={moved
		? `Its history, recordings and settings already came over when the station moved to Wrennie, so there’s nothing you need to do here. If you bring anything over again, only what’s new is added. Nothing in ${old} is changed.`
		: `Wrennie can bring over your history from ${old}, including your reviews, favorites and notes, along with its settings and recordings. This is optional, and nothing in ${old} is changed.`}
>
	<ComingOver level={2} ondone={() => (brought = true)} onsettings={() => (brought = true)} />
	{#snippet actions()}
		<a class="btn btn-quiet" href="/setup/birdnet">Back</a>
		<a class="btn btn-ink" href="/setup/done">{brought || moved ? 'Next' : 'Skip'}</a>
	{/snippet}
</WizardShell>
