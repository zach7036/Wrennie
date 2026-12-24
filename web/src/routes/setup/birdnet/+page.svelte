<script lang="ts">
	import { goto } from '$app/navigation';
	import ModelFiles from '$components/ModelFiles.svelte';
	import WizardShell from '$components/WizardShell.svelte';
	import type { ModelFiles as Files } from '$lib/api';

	let files = $state<Files | null>(null);

	const ready = $derived(!!files && (files.ready || files.model === 'fake'));

	// (Photos, the weather record and the other switches were chosen two steps back, in one place.)
	const next = () => goto('/setup/history');
</script>

<svelte:head><title>BirdNET · Setting up · Wrennie</title></svelte:head>

<WizardShell step={3} title="BirdNET" lead="The model that recognizes birds by their songs and calls: nearly 10,000 of them, all over the world.">
	<ModelFiles onchange={(m) => (files = m)} />
	{#if files && !ready && !files.install.running}
		<p class="note">You can leave this for later: it is in Settings → Advanced, under “The BirdNET model”.</p>
	{/if}

	{#snippet actions()}
		<a class="btn btn-quiet" href="/setup/listening">Back</a>
		<!-- While BirdNET is still to download, downloading it is the one filled button: going on without it is the quieter one. -->
		<button class="btn {ready || files?.install.running ? 'btn-ink' : 'btn-line'}" type="button" onclick={next}>
			{ready || files?.install.running ? 'Next' : 'Skip BirdNET for now'}
		</button>
	{/snippet}
</WizardShell>

<style>
	.note {
		font-size: 13.5px;
		line-height: 1.5;
		color: var(--ink-3);
	}
</style>
