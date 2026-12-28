<script lang="ts">
	import { goto } from '$app/navigation';
	import { onMount } from 'svelte';
	import PlaceFields from '$components/PlaceFields.svelte';
	import SettingsWaiting from '$components/SettingsWaiting.svelte';
	import WizardShell from '$components/WizardShell.svelte';
	import { degrees } from '$lib/place';
	import { settingsEditor } from '$lib/settings.svelte';

	let name = $state('');
	let latitude = $state('');
	let longitude = $state('');
	let timezone = $state('UTC');

	function fill() {
		const s = settingsEditor.current!;
		name = s.station_name;
		latitude = s.location.latitude === null ? '' : String(s.location.latitude);
		longitude = s.location.longitude === null ? '' : String(s.location.longitude);
		timezone = s.location.timezone;
		// A new station starts on UTC: this device's zone is the likelier answer.
		const device = Intl.DateTimeFormat().resolvedOptions().timeZone;
		if (timezone === 'UTC' && device) timezone = device;
	}
	const open = () => settingsEditor.open(fill);
	onMount(() => void open());

	let place = $state<{ ready(): boolean } | null>(null);
	const placed = $derived(latitude.trim() !== '' && longitude.trim() !== '');

	async function next() {
		if (!place?.ready()) return;
		const ok = await settingsEditor.save((d) => {
			d.station_name = name.trim() || d.station_name;
			d.location = { latitude: degrees(latitude, 'latitude') ?? null, longitude: degrees(longitude, 'longitude') ?? null, timezone };
		});
		// (What the place is used for, the weather record among it, is chosen on the next step.)
		if (ok) await goto('/setup/choices');
	}

	const error = (field: string) => settingsEditor.fieldErrors[field];
</script>

<svelte:head><title>Name and place · Setting up · Wrennie</title></svelte:head>

<WizardShell step={0} title="Name your station" lead="Give your station a name and set its location. Wrennie uses the location for the local time, sunrise and the birds that live nearby.">
	{#if !settingsEditor.current}
		<SettingsWaiting again={open} tall={260} />
	{:else}
		<label class="field">
			<span class="label">Station name</span>
			<input bind:value={name} maxlength="60" placeholder="Our yard" />
			{#if error('station_name')}<span class="form-error">{error('station_name')}</span>{/if}
		</label>
		<h2>Location</h2>
		<PlaceFields bind:this={place} bind:latitude bind:longitude bind:timezone {error} />
		{#if !placed}
			<p class="note">You can set the location later, but until then Wrennie won’t know when sunrise is or which birds live nearby.</p>
		{/if}
		{#if settingsEditor.error}<p class="form-error" role="alert">{settingsEditor.error}</p>{/if}
	{/if}
	{#snippet actions()}
		<button class="btn btn-ink" type="button" onclick={next} disabled={settingsEditor.saving || !settingsEditor.current}>
			{settingsEditor.saving ? 'Saving…' : 'Next'}
		</button>
	{/snippet}
</WizardShell>

<style>
	h2 {
		font-size: 22px;
		margin-top: 4px;
	}
	.note {
		font-size: 13.5px;
		line-height: 1.5;
		color: var(--ink-3);
	}
</style>
