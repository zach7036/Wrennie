<script lang="ts">
	import { goto } from '$app/navigation';
	import { onMount } from 'svelte';
	import SettingsWaiting from '$components/SettingsWaiting.svelte';
	import SourcesEditor from '$components/SourcesEditor.svelte';
	import WizardShell from '$components/WizardShell.svelte';
	import { auth } from '$lib/auth.svelte';
	import { oldApp } from '$lib/oldapp';
	import { settingsEditor } from '$lib/settings.svelte';
	import { plainSource, sameSources, toRows, type SourceRow } from '$lib/sources';

	let rows = $state<SourceRow[]>([]);

	const open = () => settingsEditor.open(() => (rows = toRows(settingsEditor.current!.sources)));
	onMount(() => void open());

	async function next() {
		const s = settingsEditor.current;
		if (s && !sameSources(rows, s.sources)) {
			const ok = await settingsEditor.save((d) => (d.sources = rows.map(plainSource)));
			if (!ok) return;
		}
		await goto('/setup/birdnet');
	}

	// On a station that has moved, the microphone is Wrennie's already.
	const moved = $derived(!!auth.me?.moved);
	const old = $derived(oldApp());

	const error = (i: number, field: string) => settingsEditor.fieldErrors[`sources.${i}.${field}`] ?? settingsEditor.fieldErrors[`sources.${i}`];
</script>

<svelte:head><title>Listening · Setting up · Wrennie</title></svelte:head>

<WizardShell
	step={2}
	title="How it listens"
	lead={moved
		? `Wrennie listens to what ${old} listened to: it took the microphone when the station moved. Test it to hear that it works, or add a camera or a network microphone beside it.`
		: `A USB microphone plugged into the station, or a stream: a camera, a network microphone, or a ${old}’s live stream. Test each one to hear that it works. With none set up, the station uses its default microphone (unless a ${old} on the same computer has it: then it waits for one to be added).`}
>
	{#if !settingsEditor.current}
		<SettingsWaiting again={open} tall={200} />
	{:else}
		<SourcesEditor bind:rows {error} />
		{#if settingsEditor.error}<p class="form-error" role="alert">{settingsEditor.error}</p>{/if}
	{/if}
	{#snippet actions()}
		<a class="btn btn-quiet" href="/setup/choices">Back</a>
		<button class="btn btn-ink" type="button" onclick={next} disabled={settingsEditor.saving || !settingsEditor.current}>
			{settingsEditor.saving ? 'Saving…' : 'Next'}
		</button>
	{/snippet}
</WizardShell>
