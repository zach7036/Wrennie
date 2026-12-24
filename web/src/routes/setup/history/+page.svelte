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
		? `What it heard, its recordings and how it was set up came over when the station moved to Wrennie: there is nothing to bring in. Doing any of it again below adds only what’s new, and nothing of ${old}’s is changed.`
		: `Wrennie can bring in everything your ${old} heard, with your reviews, favorites and notes, so Insights start with years of birds instead of none; its settings, so the station is set up the way you had it; and its recordings. All of it is optional, and your ${old} keeps running untouched.`}
>
	<ComingOver level={2} ondone={() => (brought = true)} onsettings={() => (brought = true)} />
	{#snippet actions()}
		<a class="btn btn-quiet" href="/setup/birdnet">Back</a>
		<a class="btn btn-ink" href="/setup/done">{brought || moved ? 'Next' : 'Skip'}</a>
	{/snippet}
</WizardShell>
