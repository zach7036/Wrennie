<script lang="ts">
	import { onMount } from 'svelte';
	import SaveBar from '$components/SaveBar.svelte';
	import SettingsWaiting from '$components/SettingsWaiting.svelte';
	import SettingGroup from '$components/SettingGroup.svelte';
	import SettingRow from '$components/SettingRow.svelte';
	import SourcesEditor from '$components/SourcesEditor.svelte';
	import { settingsEditor } from '$lib/settings.svelte';
	import { plainSource, sameSources, toRows, type SourceRow } from '$lib/sources';
	import { oldApp } from '$lib/oldapp';

	// The app this station came from, by the name its owner knows (BirdNET is the model).
	const old = $derived(oldApp());

	let rows = $state<SourceRow[]>([]);
	let liveAudio = $state(true);

	function reset() {
		const s = settingsEditor.current;
		if (!s) return;
		rows = toRows(s.sources);
		liveAudio = s.live_audio;
	}

	const open = () => settingsEditor.open(reset);
	onMount(() => void open());

	const dirty = $derived.by(() => {
		const s = settingsEditor.current;
		return !!s && (liveAudio !== s.live_audio || !sameSources(rows, s.sources));
	});

	async function save() {
		const ok = await settingsEditor.save((d) => {
			d.live_audio = liveAudio;
			d.sources = rows.map(plainSource);
		});
		if (ok) reset();
	}

	const error = (i: number, field: string) => settingsEditor.fieldErrors[`sources.${i}.${field}`] ?? settingsEditor.fieldErrors[`sources.${i}`];
</script>

<svelte:head><title>Listening · Settings · Wrennie</title></svelte:head>

{#if !settingsEditor.current}
	<SettingsWaiting again={open} />
{:else}
	<SettingGroup
		title="Microphones and streams"
		titleId="sources-title"
		lead="Where the station listens. A USB microphone plugged into the station, or a stream from a camera, a network microphone or another station (like {old}’s live stream). With none set up, it listens to the default microphone, unless a {old} on the same computer has it: then it waits for one to be added here."
	>
		<div class="block sources"><SourcesEditor bind:rows {error} /></div>
	</SettingGroup>

	<SettingGroup title="Listening in" titleId="live-title">
		<SettingRow
			label
			control="switch"
			title="Let people hear the microphone"
			hint="The Live page can play the yard as it sounds now, to anyone signed in and to share links that allow it. Recordings with voices are never kept either way."
			change={!liveAudio && settingsEditor.current.live_audio ? 'the Live page no longer plays the yard’s sound, for anyone.' : ''}
		>
			<input class="switch" type="checkbox" bind:checked={liveAudio} />
		</SettingRow>
	</SettingGroup>

	<SaveBar {dirty} onsave={save} onreset={reset} />
{/if}

<style>
	/* Each microphone or stream is a box of its own; they stand one under another. */
	.sources {
		display: flex;
		flex-direction: column;
		gap: 14px;
	}
</style>
