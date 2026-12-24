<script lang="ts">
	import { onMount } from 'svelte';
	import OptionList from '$components/OptionList.svelte';
	import SaveBar from '$components/SaveBar.svelte';
	import SettingsWaiting from '$components/SettingsWaiting.svelte';
	import SettingGroup from '$components/SettingGroup.svelte';
	import SettingRow from '$components/SettingRow.svelte';
	import { api, type TidyPreview } from '$lib/api';
	import { bytes, clockTime, number } from '$lib/format';
	import { photos } from '$lib/photos.svelte';
	import { settingsEditor } from '$lib/settings.svelte';
	import { oldApp } from '$lib/oldapp';

	// The app this station came from, by the name its owner knows (BirdNET is the model).
	const old = $derived(oldApp());

	let codec = $state<'opus' | 'flac' | 'wav'>('opus');
	let clipSeconds = $state(6);
	let photosOn = $state(false);
	let tidyOn = $state(false);
	let keepDays = $state(90);
	let keepBest = $state(3);
	/** 0 stands for "no limit" in the list. */
	let maxPerBird = $state(0);
	let minFree = $state(2);
	let whenFull = $state<'stop' | 'thin'>('stop');

	// Roughly what a second of sound takes in each format (mono, 48 kHz), to say what a length costs.
	const BYTES_PER_SECOND = { opus: 4_000, flac: 48_000, wav: 96_000 };
	const withCurrent = (choices: number[], current: number) => (choices.includes(current) ? choices : [...choices, current].sort((a, b) => a - b));
	let preview = $state<TidyPreview | null>(null);
	let tidyNote = $state<string | null>(null);
	let tidying = $state(false);

	async function loadPreview() {
		try {
			preview = await api.tidyPreview();
		} catch {
			preview = null;
		}
	}

	async function tidyNow() {
		tidying = true;
		try {
			tidyNote = (await api.tidyNow()).message;
		} catch (e) {
			tidyNote = e instanceof Error ? e.message : String(e);
		} finally {
			tidying = false;
			await loadPreview();
		}
	}

	const FORMATS: { value: 'opus' | 'flac' | 'wav'; title: string; text: string }[] = [
		{ value: 'opus', title: 'Opus (recommended)', text: 'Small and clear: about 20 KB for a few seconds of song.' },
		{ value: 'flac', title: 'FLAC', text: 'Exactly as heard, about five times larger. For people who analyze the recordings.' },
		{ value: 'wav', title: 'WAV', text: 'Uncompressed and largest. Only if another program needs it.' }
	];
	const FULL: { value: 'stop' | 'thin'; title: string; text: string }[] = [
		{ value: 'stop', title: 'Stop keeping new recordings', text: 'Nothing is removed. New detections are still counted, without a recording, until there is room again.' },
		{
			value: 'thin',
			title: 'Make room by thinning old recordings',
			text: 'The station checks every five minutes. Short of room, it tidies as above, then thins the oldest months further (down to one recording of each bird a month) until there is room. Pinned ones, ones with a note and each bird’s three best still stay.'
		}
	];

	function reset() {
		const s = settingsEditor.current;
		codec = s?.storage.clip_codec ?? 'opus';
		clipSeconds = s?.storage.clip_seconds ?? 6;
		photosOn = s?.photos ?? true;
		tidyOn = s?.storage.tidy ?? false;
		keepDays = s?.storage.keep_all_days ?? 90;
		keepBest = s?.storage.keep_best ?? 3;
		maxPerBird = s?.storage.max_per_bird ?? 0;
		minFree = s?.storage.min_free_gb ?? 2;
		whenFull = s?.storage.when_full ?? 'stop';
	}
	const open = async () => {
		if (await settingsEditor.open(reset)) loadPreview();
	};
	onMount(() => void open());
	const dirty = $derived.by(() => {
		const s = settingsEditor.current;
		if (!s) return false;
		return (
			codec !== s.storage.clip_codec ||
			Number(clipSeconds) !== s.storage.clip_seconds ||
			photosOn !== s.photos ||
			tidyOn !== s.storage.tidy ||
			Number(keepDays) !== s.storage.keep_all_days ||
			Number(keepBest) !== s.storage.keep_best ||
			Number(maxPerBird) !== (s.storage.max_per_bird ?? 0) ||
			Number(minFree) !== s.storage.min_free_gb ||
			whenFull !== s.storage.when_full
		);
	});

	const saved = $derived(settingsEditor.current?.storage ?? null);
	const eachTakes = $derived.by(() => {
		const size = Number(clipSeconds) * BYTES_PER_SECOND[codec];
		return size < 1_000_000 ? `${Math.round(size / 1000)} KB` : bytes(size);
	});
	const night = clockTime(4 * 60);
	// The station's count of what tidying would remove goes by what is saved: it is shown only while
	// the two choices it depends on stand as saved.
	const tidyAsSaved = $derived(!!saved && Number(keepDays) === saved.keep_all_days && Number(keepBest) === saved.keep_best);

	async function save() {
		const wereOn = settingsEditor.current?.photos ?? true;
		const ok = await settingsEditor.save((d) => {
			d.storage.clip_codec = codec;
			d.storage.clip_seconds = Number(clipSeconds);
			d.photos = photosOn;
			d.storage.tidy = tidyOn;
			d.storage.keep_all_days = Number(keepDays);
			d.storage.keep_best = Number(keepBest);
			d.storage.max_per_bird = Number(maxPerBird) || null;
			d.storage.min_free_gb = Number(minFree);
			d.storage.when_full = whenFull;
		});
		if (ok) {
			reset();
			photos.load(true);
			// Just turned on: they come over the next minute or so, and appear as they do.
			if (photosOn && !wereOn) photos.watch();
			else if (!photosOn) photos.stop();
			loadPreview();
		}
	}
</script>

<svelte:head><title>Recordings and photos · Settings · Wrennie</title></svelte:head>

{#if !settingsEditor.current || !saved}
	<SettingsWaiting again={open} />
{:else}
	<SettingGroup
		title="How recordings are saved"
		titleId="format-title"
		lead="Each detection keeps a few seconds of sound, for Review, the Journal and each bird’s best recordings."
	>
		<OptionList name="codec" labelledby="format-title" options={FORMATS} bind:value={codec} />
		<SettingRow label id="clip-length" title="Length of each recording">
			{#snippet note()}
				The clearest three seconds of the song, with as much before and after as this allows: about {eachTakes} each. However long it
				is, no part of a recording comes from a moment a voice was heard.
			{/snippet}
			<select bind:value={clipSeconds}>
				{#each withCurrent([3, 6, 9, 12, 15], clipSeconds) as n (n)}
					<option value={n}>{n} seconds{n === 3 ? ' · only the clearest moment' : n === 6 ? ' (recommended)' : ''}</option>
				{/each}
			</select>
		</SettingRow>
		<div class="block"><p class="hint">Recordings already saved stay as they are.</p></div>
	</SettingGroup>

	<SettingGroup
		title="Tidying old recordings"
		titleId="tidy-title"
		lead="Recordings add up. Tidying keeps every one from the last few months, then the best few of each bird in each month. Each bird’s three best of all time (the ones its page plays), pinned recordings, ones with a note and your {old}’s are never touched, and detections always stay: only old audio goes."
	>
		<SettingRow
			label
			control="switch"
			title="Tidy every night"
			hint="At {night}, after the nightly backup."
			change={tidyOn && !saved.tidy
				? `each night at ${night}, older recordings are removed as set below. Their detections stay; only the audio goes.`
				: !tidyOn && saved.tidy
					? 'recordings are no longer tidied at night.'
					: ''}
		>
			<input class="switch" type="checkbox" bind:checked={tidyOn} />
		</SettingRow>
		<SettingRow label title="Keep every recording from the last">
			<select bind:value={keepDays}>
				{#each withCurrent([30, 60, 90, 180, 365], keepDays) as d (d)}<option value={d}>{d} days{d === 90 ? ' (recommended)' : ''}</option>{/each}
			</select>
		</SettingRow>
		<SettingRow label title="Then keep, of each bird each month">
			<select bind:value={keepBest}>
				{#each withCurrent([1, 2, 3, 5, 10], keepBest) as k (k)}<option value={k}>the best {k}{k === 3 ? ' (recommended)' : ''}</option>{/each}
			</select>
		</SettingRow>
		{#if preview || tidyNote}
			<div class="block tidy">
				{#if preview}
					<p class="preview">
						{#if !tidyAsSaved}
							Save to see how many recordings that would remove. Nothing is removed before {night}.
						{:else if preview.parts.old.count}
							Right now that would remove {number(preview.parts.old.count)} older recordings ({bytes(preview.parts.old.bytes)}), leaving
							{bytes(preview.free_bytes + preview.parts.old.bytes)} free.
						{:else}
							Right now there’s nothing old enough to tidy.
						{/if}
					</p>
				{/if}
				{#if preview?.parts.old.count && saved.tidy && tidyAsSaved}
					<button class="btn btn-line sm" type="button" onclick={tidyNow} disabled={tidying}>{tidying ? 'Tidying…' : 'Tidy now'}</button>
				{/if}
				{#if tidyNote}<p class="hint" role="status">{tidyNote}</p>{/if}
			</div>
		{/if}
	</SettingGroup>

	<SettingGroup
		title="A limit for each bird"
		id="limit"
		lead="A bird that sings all day can fill a disk on its own. With a limit, each bird keeps its best recordings and no more: the ones you confirmed first, then the clearest. Pinned ones and ones with a note always stay."
	>
		<SettingRow label title="Keep, of any one bird">
			<select bind:value={maxPerBird}>
				<option value={0}>every recording (no limit)</option>
				{#each withCurrent([25, 50, 100, 200, 500, 1000, 2000], maxPerBird).filter((n) => n > 0) as n (n)}<option value={n}>its best {number(n)}</option>{/each}
			</select>
		</SettingRow>
		<div class="block tidy">
			{#if preview && saved.max_per_bird && Number(maxPerBird) === saved.max_per_bird}
				<p class="preview">
					{#if preview.parts.limit.count}
						Right now {number(preview.parts.limit.count)} recordings are over the limit ({bytes(preview.parts.limit.bytes)}). They go
						tonight at {night}.
					{:else}
						No bird is over the limit right now.
					{/if}
				</p>
			{:else if Number(maxPerBird)}
				<p class="preview">Save to see how many recordings are over it. Nothing is removed until {night} tonight.</p>
			{/if}
			<a class="go" href="/recordings?view=birds">See how much room each bird takes</a>
		</div>
	</SettingGroup>

	<SettingGroup
		title="When the disk is nearly full"
		id="when-full"
		titleId="full-title"
		lead="Listening and detections carry on either way: only recordings need the room."
	>
		<SettingRow label title="Always keep free">
			<select bind:value={minFree}>
				{#each withCurrent([0.5, 1, 2, 5, 10, 20, 50], minFree) as g (g)}<option value={g}>{g} GB{g === 2 ? ' (recommended)' : ''}</option>{/each}
			</select>
		</SettingRow>
		<OptionList name="when-full" labelledby="full-title" options={FULL} bind:value={whenFull} />
		{#if preview}
			<div class="block">
				<p class="preview" class:warn={preview.low}>
					{#if !preview.low}
						There is {bytes(preview.free_bytes)} free now.
					{:else if preview.when_full === 'stop'}
						Only {bytes(preview.free_bytes)} is free now, so new recordings aren’t being kept.
					{:else if preview.parts.room.count || preview.parts.old.count}
						Only {bytes(preview.free_bytes)} is free now: within five minutes the station removes
						{number(preview.remove_count)} recordings ({bytes(preview.remove_bytes)}) to make room.
						{#if preview.short}That still won’t be enough, so new recordings aren’t kept below 256 MB free.{/if}
					{:else}
						Only {bytes(preview.free_bytes)} is free now, and no recording is left that may be removed.
					{/if}
				</p>
			</div>
		{/if}
	</SettingGroup>

	<SettingGroup title="Photos of your birds" titleId="photos-title">
		<SettingRow
			label
			control="switch"
			title="Show a photo of each bird"
			hint="The station fetches one photo per bird it hears from Wikipedia and Wikimedia Commons, with the photographer’s credit, and a sentence or two about the bird from Wikipedia: about 60 KB a bird. Only freely licensed photos are used, and a bird without one keeps a plain tile in its place."
		>
			<input class="switch" type="checkbox" bind:checked={photosOn} />
		</SettingRow>
		{#if photosOn && (!settingsEditor.current?.photos || photos.fetching)}
			<div class="block">
				<p class="photos-note" role="status">
					The first time, photos can take a few seconds to appear while the station fetches them. They show up on their own as
					they arrive.
				</p>
			</div>
		{/if}
	</SettingGroup>

	<SaveBar {dirty} onsave={save} onreset={reset} />
{/if}

<style>
	.hint {
		font-size: 13px;
		line-height: 1.45;
		color: var(--ink-3);
	}
	.tidy {
		display: flex;
		flex-direction: column;
		align-items: flex-start;
		gap: 12px;
	}
	.preview {
		align-self: stretch;
		padding: 10px 14px;
		border-radius: 12px;
		background: var(--sunken);
		font-size: 14px;
		line-height: 1.5;
		color: var(--ink-2);
	}
	.preview.warn {
		background: var(--ember-soft);
		color: var(--ember);
	}
	.photos-note {
		padding: 10px 14px;
		border-radius: 12px;
		background: var(--moss-soft);
		color: var(--moss-ink);
		font-size: 13.5px;
		line-height: 1.45;
	}
	.go {
		font-size: 14px;
		font-weight: 600;
		text-decoration: underline;
		text-underline-offset: 3px;
	}
</style>
