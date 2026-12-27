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
		lead="Use a USB microphone plugged into the station, or a stream from a camera, a network microphone or another station (like {old}’s live stream). If you don’t add any, the station uses its default microphone, unless {old} is already using it on the same computer."
	>
		<div class="block sources"><SourcesEditor bind:rows {error} /></div>
	</SettingGroup>

	<SettingGroup title="Listening in" titleId="live-title">
		<SettingRow
			label
			control="switch"
			title="Let people hear the microphone"
			hint="Anyone who’s signed in can hear your yard live on the Live page, and so can anyone with a share link that allows it. The voice filter doesn’t apply here, so they’ll hear voices too."
			change={!liveAudio && settingsEditor.current.live_audio ? 'nobody will be able to hear your yard on the Live page.' : ''}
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
