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
		{ value: 'opus', title: 'Opus (recommended)', text: 'Small files that sound clear, about 20 KB for a few seconds of song.' },
		{ value: 'flac', title: 'FLAC', text: 'Exactly as recorded, but about five times larger. Best if you analyze your recordings.' },
		{ value: 'wav', title: 'WAV', text: 'Uncompressed, with the largest files. Only choose this if another program needs it.' }
	];
	const FULL: { value: 'stop' | 'thin'; title: string; text: string }[] = [
		{ value: 'stop', title: 'Stop keeping new recordings', text: 'Nothing is removed. New detections still count, but they won’t have recordings until there’s space again.' },
		{
			value: 'thin',
			title: 'Make space by removing old recordings',
			text: 'The station checks every five minutes. If space is low, it tidies as described above, then removes more from the oldest months until there’s enough space. It always keeps at least one recording of each bird per month, each bird’s three best, and any that are pinned or have a note.'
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
		lead="Each detection comes with a few seconds of sound that you can play in Review, the Journal and on each bird’s page."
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
		lead="Tidying saves space by removing older recordings and keeping only the best few of each bird for each month. It never removes a bird’s three best recordings, or any that are pinned, have a note or came from {old}. Your detections always stay. Only the sound is removed."
	>
		<SettingRow
			label
			control="switch"
			title="Tidy every night"
			hint="At {night}, after the nightly backup."
			change={tidyOn && !saved.tidy
				? `older recordings will be removed every night at ${night}, using the choices below. Only the sound is removed. The detections stay.`
				: !tidyOn && saved.tidy
					? 'old recordings will no longer be removed every night.'
					: ''}
		>
			<input class="switch" type="checkbox" bind:checked={tidyOn} />
		</SettingRow>
		<SettingRow label title="Keep every recording from the last">
			<select bind:value={keepDays}>
				{#each withCurrent([30, 60, 90, 180, 365], keepDays) as d (d)}<option value={d}>{d} days{d === 90 ? ' (recommended)' : ''}</option>{/each}
			</select>
		</SettingRow>
		<SettingRow label title="After that, for each bird each month, keep">
			<select bind:value={keepBest}>
				{#each withCurrent([1, 2, 3, 5, 10], keepBest) as k (k)}<option value={k}>the best {k}{k === 3 ? ' (recommended)' : ''}</option>{/each}
			</select>
		</SettingRow>
		{#if preview || tidyNote}
			<div class="block tidy">
				{#if preview}
					<p class="preview">
						{#if !tidyAsSaved}
							Save to see how many recordings this would remove. Nothing is removed before {night}.
						{:else if preview.parts.old.count}
							Right now, this would remove {number(preview.parts.old.count)} older recordings ({bytes(preview.parts.old.bytes)}) and
							leave {bytes(preview.free_bytes + preview.parts.old.bytes)} free.
						{:else}
							Right now, there’s nothing old enough to remove.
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
		lead="A bird that sings all day can fill up the disk. With a limit, only its best recordings are kept, starting with the ones you confirmed and then the clearest. Recordings that are pinned or have a note always stay."
	>
		<SettingRow label title="Recordings to keep">
			<select bind:value={maxPerBird}>
				<option value={0}>every recording (no limit)</option>
				{#each withCurrent([25, 50, 100, 200, 500, 1000, 2000], maxPerBird).filter((n) => n > 0) as n (n)}<option value={n}>its best {number(n)}</option>{/each}
			</select>
		</SettingRow>
		<div class="block tidy">
			{#if preview && saved.max_per_bird && Number(maxPerBird) === saved.max_per_bird}
				<p class="preview">
					{#if preview.parts.limit.count}
						Right now, {number(preview.parts.limit.count)} recordings are over the limit ({bytes(preview.parts.limit.bytes)}). They’ll be
						removed tonight at {night}.
					{:else}
						No birds are over the limit right now.
					{/if}
				</p>
			{:else if Number(maxPerBird)}
				<p class="preview">Save to see how many recordings are over the limit. Nothing is removed until {night} tonight.</p>
			{/if}
			<a class="go" href="/recordings?view=birds">See how much space each bird uses</a>
		</div>
	</SettingGroup>

	<SettingGroup
		title="When the disk is nearly full"
		id="when-full"
		titleId="full-title"
		lead="The station keeps listening and counting birds either way. Only recordings need the space."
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
						{bytes(preview.free_bytes)} is free right now.
					{:else if preview.when_full === 'stop'}
						Only {bytes(preview.free_bytes)} is free right now, so new recordings aren’t being saved.
					{:else if preview.parts.room.count || preview.parts.old.count}
						Only {bytes(preview.free_bytes)} is free right now. In the next five minutes, the station will remove
						{number(preview.remove_count)} recordings ({bytes(preview.remove_bytes)}) to make space.
						{#if preview.short}That still won’t be enough, so new recordings won’t be saved when less than 256 MB is free.{/if}
					{:else}
						Only {bytes(preview.free_bytes)} is free right now, and there are no more recordings that can be removed.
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
			hint="For each bird it hears, the station gets one photo from Wikipedia or Wikimedia Commons, with credit to the photographer, and a short description from Wikipedia. This uses about 60 KB per bird. Only freely licensed photos are used, so a few birds may not have one."
		>
			<input class="switch" type="checkbox" bind:checked={photosOn} />
		</SettingRow>
		{#if photosOn && (!settingsEditor.current?.photos || photos.fetching)}
			<div class="block">
				<p class="photos-note" role="status">
					Photos can take a few seconds to appear the first time.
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
