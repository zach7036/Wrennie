<script lang="ts">
	import { fixed } from '$lib/format';
	import { onMount } from 'svelte';
	import ComingOver from '$components/ComingOver.svelte';
	import ModelFiles from '$components/ModelFiles.svelte';
	import SaveBar from '$components/SaveBar.svelte';
	import SettingsWaiting from '$components/SettingsWaiting.svelte';
	import SettingGroup from '$components/SettingGroup.svelte';
	import SettingRow from '$components/SettingRow.svelte';
	import { auth } from '$lib/auth.svelte';
	import { oldApp } from '$lib/oldapp';
	import { settingsEditor } from '$lib/settings.svelte';

	// The app this station came from, by the name its owner knows; and whether Wrennie has taken over from it.
	const old = $derived(oldApp());
	const moved = $derived(!!auth.me?.moved);

	let v = $state({
		model: 'birdnet-3.0' as 'birdnet-3.0' | 'fake',
		model_size: 'full' as 'full' | 'light',
		model_dir: '',
		threads: '' as number | '',
		hop_seconds: 1.5,
		gap_seconds: 10,
		slope: 1,
		privacy_threshold: 0.1,
		check: true,
		automatic: true
	});

	function reset() {
		const s = settingsEditor.current;
		if (!s) return;
		const d = s.detection;
		v = {
			model: d.model,
			model_size: d.model_size,
			model_dir: s.model_dir ?? '',
			threads: d.threads ?? '',
			hop_seconds: d.hop_seconds,
			gap_seconds: d.gap_seconds,
			slope: d.slope,
			privacy_threshold: d.privacy_threshold,
			check: s.updates.check,
			automatic: s.updates.automatic
		};
	}
	const open = () => settingsEditor.open(reset);
	onMount(() => void open());

	const dirty = $derived.by(() => {
		const s = settingsEditor.current;
		if (!s) return false;
		const d = s.detection;
		return (
			v.model !== d.model ||
			v.model_size !== d.model_size ||
			(v.model_dir || null) !== s.model_dir ||
			(v.threads === '' ? null : Number(v.threads)) !== d.threads ||
			v.hop_seconds !== d.hop_seconds ||
			v.gap_seconds !== d.gap_seconds ||
			v.slope !== d.slope ||
			v.privacy_threshold !== d.privacy_threshold ||
			v.check !== s.updates.check ||
			(v.check && v.automatic) !== s.updates.automatic
		);
	});

	async function save() {
		const ok = await settingsEditor.save((d) => {
			d.detection.model = v.model;
			d.detection.model_size = v.model_size;
			d.model_dir = v.model_dir.trim() || null;
			d.detection.threads = v.threads === '' ? null : Number(v.threads);
			d.detection.hop_seconds = Number(v.hop_seconds);
			d.detection.gap_seconds = Number(v.gap_seconds);
			d.detection.slope = Number(v.slope);
			d.detection.privacy_threshold = Number(v.privacy_threshold);
			// A station that isn't looking for newer versions can't install them either.
			d.updates = { check: v.check, automatic: v.check && v.automatic };
		});
		if (ok) reset();
	}

	const err = (f: string) => settingsEditor.fieldErrors[f];
</script>

<svelte:head><title>Advanced · Settings · Wrennie</title></svelte:head>

{#if !settingsEditor.current}
	<SettingsWaiting again={open} />
{:else}
	<SettingGroup title="Model" titleId="model-title">
		<div class="block stack">
		<div class="field-row">
			{#if v.model === 'fake' || settingsEditor.current.demo}
				<label class="field">
					<span class="label">Model</span>
					<select bind:value={v.model}>
						<option value="birdnet-3.0">BirdNET+ V3.0</option>
						<option value="fake">Test tones (for trying Wrennie out)</option>
					</select>
				</label>
			{/if}
			{#if v.model === 'birdnet-3.0'}
				<label class="field">
					<span class="label">BirdNET+ V3.0</span>
					<select bind:value={v.model_size}>
						<option value="full">Full (recommended)</option>
						<option value="light">Light (for a computer that can’t keep up)</option>
					</select>
					<span class="hint">The light one is under half the size and a little quicker, and a little less sure of what it hears.</span>
				</label>
			{/if}
			<label class="field">
				<span class="label">Model folder</span>
				<input bind:value={v.model_dir} placeholder="The station’s own models folder" spellcheck="false" />
			</label>
		</div>
		<div class="field-row">
			<label class="field">
				<span class="label">Sensitivity: {fixed(Number(v.slope), 2)}</span>
				<input type="range" min="0.5" max="1.5" step="0.05" bind:value={v.slope} />
				<span class="hint">Higher makes quiet or distant birds score higher (and more false alarms). {old} calls this sensitivity.</span>
			</label>
			<label class="field">
				<span class="label">Processor threads</span>
				<input type="number" min="1" max="16" bind:value={v.threads} placeholder="Automatic" />
				{#if err('detection.threads')}<span class="form-error">{err('detection.threads')}</span>{/if}
			</label>
		</div>
		</div>
	</SettingGroup>

	<SettingGroup title="Listening windows" titleId="windows-title">
		<div class="block field-row">
			<label class="field">
				<span class="label">A fresh look every</span>
				<select bind:value={v.hop_seconds}>
					{#each [0.75, 1, 1.5, 2, 3] as s (s)}<option value={s}>{s} s{s === 1.5 ? ' (recommended)' : s === 3 ? ` (like ${old})` : ''}</option>{/each}
				</select>
				<span class="hint">Windows are 3 seconds long; overlapping them catches songs that fall across a boundary.</span>
			</label>
			<label class="field">
				<span class="label">One visit ends after a quiet</span>
				<select bind:value={v.gap_seconds}>
					{#each [5, 10, 20, 30, 60] as s (s)}<option value={s}>{s} s{s === 10 ? ' (recommended)' : ''}</option>{/each}
				</select>
			</label>
		</div>
	</SettingGroup>

	<SettingGroup title="The voice filter in detail" titleId="filters-title">
		<div class="block stack">
		<label class="field">
			<span class="label">Voices: drop detections when speech scores above {fixed(Number(v.privacy_threshold), 2)}</span>
			<input type="range" min="0" max="0.5" step="0.01" bind:value={v.privacy_threshold} />
			<span class="hint">0 turns the voice filter off.</span>
		</label>
		</div>
	</SettingGroup>

	<SettingGroup
		title="The BirdNET model"
		titleId="files-title"
		lead="BirdNET is the model that recognizes birds by their songs and calls: it is what puts a name to every bird this station hears."
	>
		<div class="block"><ModelFiles /></div>
	</SettingGroup>

	<SettingGroup title="Updates" titleId="updates">
		<SettingRow
			label
			control="switch"
			title="Look for a newer version every night"
			hint="The station asks GitHub for the number of the newest Wrennie, and the Station page says when there is one. Nothing about your station is sent."
		>
			<input class="switch" type="checkbox" bind:checked={v.check} aria-label="Look for a newer version every night" />
		</SettingRow>
		<SettingRow
			label
			control="switch"
			title="Install updates automatically"
			hint="A newer version is installed that night: checked first, with a backup made before, and undone by itself if it doesn’t start well. For a station set up by Wrennie’s installer."
		>
			<input
				class="switch"
				type="checkbox"
				checked={v.check && v.automatic}
				onchange={(e) => (v.automatic = (e.target as HTMLInputElement).checked)}
				disabled={!v.check}
				aria-label="Install updates automatically"
			/>
		</SettingRow>
		<p class="block also">What’s installed, and looking for a newer version right now, are on the <a href="/station#software">Station page</a>.</p>
	</SettingGroup>

	<SettingGroup
		title="Coming from {old}"
		titleId="moving-title"
		lead={moved
			? `What came over when your station moved from ${old}, and the ways of bringing in more: its settings looked through one by one, its recordings copied, or another station’s backup. Doing any of it again adds only what’s new, and nothing of ${old}’s changes.`
			: `Bring over what a ${old} station heard (with its reviews, favorites and notes), how it was set up, and its recordings. Its settings are only ever proposed: you look through what each would become, and take what you want. Doing any of it again adds only what’s new, and nothing on the ${old} changes.`}
	>
		<div class="block"><ComingOver level={3} takeover onsettings={() => settingsEditor.load(true).then(reset, () => {})} /></div>
	</SettingGroup>

	<SaveBar {dirty} onsave={save} onreset={reset} />
{/if}

<style>
	.stack {
		display: flex;
		flex-direction: column;
		gap: 14px;
	}
	.also {
		font-size: 13px;
		line-height: 1.45;
		color: var(--ink-3);
	}
	.also a {
		text-decoration: underline;
	}
	input[type='range'] {
		width: 100%;
		min-height: 32px;
		padding: 0;
		border: 0;
		accent-color: var(--moss);
	}
</style>
