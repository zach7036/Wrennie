<script lang="ts">
	/**
	 * The settings people turn on and off most, in one place, as a station is first set up: so
	 * nobody has to go looking through Settings for them afterwards. For a new station it is a step
	 * of setting up, straight after its place (which the weather is asked about). For a station
	 * that has moved it is the second half of its welcome, with the way in.
	 */
	import { goto } from '$app/navigation';
	import Choices from '$components/Choices.svelte';
	import WizardShell from '$components/WizardShell.svelte';
	import { api } from '$lib/api';
	import { auth } from '$lib/auth.svelte';
	import { settingsEditor } from '$lib/settings.svelte';

	let list = $state<ReturnType<typeof Choices>>();
	let busy = $state(false);
	let error = $state<string | null>(null);
	const moved = $derived(!!auth.me?.moved);

	async function next() {
		if (!(await list?.save())) return;
		await goto('/setup/listening');
	}

	async function open() {
		if (!(await list?.save())) return;
		busy = true;
		error = null;
		try {
			await api.finishSetup(); // (the welcome has been read: Today stops pointing to it)
			await auth.load();
			await goto('/', { replaceState: true });
		} catch (e) {
			error = e instanceof Error ? e.message : String(e);
		} finally {
			busy = false;
		}
	}

	const waiting = $derived(settingsEditor.saving || busy || !settingsEditor.current);
</script>

<svelte:head><title>What’s on · {moved ? 'Welcome' : 'Setting up'} · Wrennie</title></svelte:head>

<WizardShell
	step={1}
	overline={moved ? 'Welcome · 2 of 2' : undefined}
	title="Choose what’s switched on"
	lead={moved
		? 'The settings people turn on and off most, as they stand on your station now. Turn off anything you don’t want. Each can be changed later, in Settings.'
		: 'The settings people turn on and off most, all in one place. Turn off anything you don’t want. Each can be changed later, in Settings.'}
>
	<Choices bind:this={list} {moved} />
	{#if settingsEditor.error}<p class="form-error" role="alert">{settingsEditor.error}</p>{/if}
	{#if error}<p class="form-error" role="alert">{error}</p>{/if}
	{#snippet actions()}
		{#if moved}
			<a class="btn btn-quiet" href="/setup/moved">Back</a>
			<button class="btn btn-ink" type="button" onclick={open} disabled={waiting}>{busy ? 'Opening…' : settingsEditor.saving ? 'Saving…' : 'Open Wrennie'}</button>
		{:else}
			<a class="btn btn-quiet" href="/setup/station">Back</a>
			<button class="btn btn-ink" type="button" onclick={next} disabled={waiting}>{settingsEditor.saving ? 'Saving…' : 'Next'}</button>
		{/if}
	{/snippet}
</WizardShell>
