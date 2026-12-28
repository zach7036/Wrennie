<script lang="ts">
	/**
	 * What is being brought in from a BirdNET-Pi, and how it is going: what it heard (from a copy of
	 * birds.db chosen here, from its whole backup, or from the BirdNET-Pi on this computer), or, with
	 * ``about="recordings"``, copies of its recordings. The station brings one thing in at a time:
	 * whatever starts one elsewhere on the page does it through this component, its progress shows in
	 * the one that is about it, and both say (``working``) that the station is busy.
	 */
	import { onDestroy, onMount } from 'svelte';
	import Icon from './Icon.svelte';
	import { api, ApiError, type BirdNetPiBackup, type HistoryImport } from '$lib/api';
	import { bytes, number, plural } from '$lib/format';
	import { oldApp, oldTools } from '$lib/oldapp';

	// The app this station came from, by the name its owner knows (BirdNET is the model).
	const old = $derived(oldApp());

	let {
		about = 'history',
		ondone,
		tucked = false,
		working = $bindable(false),
		showing = $bindable(false)
	}: {
		/** Which of the two things this one tells about. */
		about?: 'history' | 'recordings';
		ondone?: (job: HistoryImport) => void;
		/** Keep the “just birds.db” way folded away (the page offers a fuller way above). */
		tucked?: boolean;
		/** Whether something is being sent or brought in right now (of either kind). */
		working?: boolean;
		/** Whether there is anything of its own kind to tell about. */
		showing?: boolean;
	} = $props();

	let latest = $state<HistoryImport | null>(null); // what the station is bringing in, or last did
	const job = $derived(latest && (latest.what ?? 'history') === about ? latest : null); // ...when it is this one's to tell
	let sending = $state<{ share: number; size: number; what: string } | null>(null);
	let error = $state<string | null>(null);
	let timer: ReturnType<typeof setTimeout> | null = null;
	let input = $state<HTMLInputElement | null>(null);

	let misses = 0; // checks in a row that didn't reach the station
	let told = false; // whether whoever is listening has heard that this one finished

	async function poll() {
		timer = null;
		try {
			latest = await api.historyImport();
			misses = 0;
			error = null;
		} catch {
			// One missed check is nothing to worry anyone about; several in a row are.
			if (++misses >= 3) error = 'Can’t reach the station. Trying again…';
		}
		if (latest?.running || (misses > 0 && misses < 20)) timer = setTimeout(poll, misses ? 2000 : 1000);
		else if (job?.phase === 'done' && !told) {
			told = true;
			ondone?.(job);
		}
	}
	onMount(poll);
	onDestroy(() => timer && clearTimeout(timer));
	$effect(() => {
		working = sending !== null || !!latest?.running;
		showing = sending !== null || !!job || !!error;
	});

	function said(e: unknown): string {
		return e instanceof ApiError || e instanceof Error ? e.message : String(e);
	}
	function watch(started: HistoryImport | null) {
		if (!started) return;
		latest = started;
		told = false;
		if (timer) clearTimeout(timer);
		timer = setTimeout(poll, 800);
	}

	async function send(file: File) {
		error = null;
		sending = { share: 0, size: file.size, what: 'birds.db' };
		try {
			watch(await api.importBirdNetPi(file, (share) => sending && (sending.share = share)));
		} catch (e) {
			error = said(e);
		} finally {
			sending = null;
			if (input) input.value = '';
		}
	}

	/** Send BirdNET-Pi's whole backup. Once it has all arrived: what it held (its settings files among it). */
	export async function sendBackup(file: File, recordings: boolean): Promise<BirdNetPiBackup | null> {
		error = null;
		sending = { share: 0, size: file.size, what: 'its backup' };
		try {
			const held = await api.importBirdNetPiBackup(file, recordings, (share) => sending && (sending.share = share));
			watch(held.history);
			return held;
		} catch (e) {
			error = said(e);
			return null;
		} finally {
			sending = null;
		}
	}

	/** Bring in what the BirdNET-Pi on this computer heard. */
	export async function fromBeside() {
		error = null;
		try {
			watch(await api.importBirdNetPiBeside());
		} catch (e) {
			error = said(e);
		}
	}

	/** Keep copies of the recordings that play from BirdNET-Pi's own folder. */
	export async function keep() {
		error = null;
		try {
			watch(await api.keepBirdNetPiRecordings());
		} catch (e) {
			error = said(e);
		}
	}

	const copying = $derived(about === 'recordings');
	const phaseText = $derived.by(() => {
		if (!job?.running) return '';
		switch (job.phase) {
			case 'reading':
				return `Reading detections: ${number(job.done ?? 0)} of ${number(job.total ?? 0)}`;
			case 'extras':
				return 'Bringing in reviews, favorites, notes and weather';
			case 'summaries':
				return 'Working out daily summaries';
			case 'keeping':
				return `Copying recordings: ${number(job.done ?? 0)} of ${number(job.total ?? 0)}`;
			default:
				return 'Getting started';
		}
	});
	const counted = $derived(job?.phase === 'reading' || job?.phase === 'keeping');
	const share = $derived(!job?.running ? 0 : counted ? (job.total ? (job.done ?? 0) / job.total : 0) : job.phase === 'starting' ? 0 : 1);
	const report = $derived(job?.phase === 'done' && !copying ? job.report : null);
	const kept = $derived(job?.phase === 'done' && copying ? job.report : null);
</script>

{#snippet chooser()}
	<ol class="steps">
		<li>In {old}, open <strong>{oldTools()} → File Manager</strong>.</li>
		<li>Open your user’s folder, then <strong>BirdNET-Pi → scripts</strong>, and download <span class="code">birds.db</span>.</li>
		<li>Choose that file here. Your {old} keeps running, and nothing on it changes.</li>
	</ol>
	<label class="btn {tucked ? 'btn-line' : 'btn-ink'} choose">
		<Icon name="upload" size={16} />Choose birds.db
		<input
			bind:this={input}
			type="file"
			accept=".db,.sqlite,application/x-sqlite3,application/vnd.sqlite3"
			onchange={(e) => {
				const file = (e.target as HTMLInputElement).files?.[0];
				if (file) send(file);
			}}
		/>
	</label>
{/snippet}

<div class="history" aria-live="polite">
	{#if sending}
		<div class="progress-block">
			<span class="label">Sending {sending.what}… {Math.round(sending.share * 100)}% of {bytes(sending.size)}</span>
			<div class="bar" role="progressbar" aria-label="Sending {sending.what}" aria-valuemin="0" aria-valuemax="100" aria-valuenow={Math.round(sending.share * 100)}>
				<span style:width="{sending.share * 100}%"></span>
			</div>
			<span class="hint">Keep this page open until the upload finishes.</span>
		</div>
	{:else if job?.running}
		<div class="progress-block">
			<span class="label">{phaseText}</span>
			<div class="bar" role="progressbar" aria-label={copying ? 'Copying recordings' : 'Bringing in what it heard'} aria-valuemin="0" aria-valuemax="100" aria-valuenow={Math.round(share * 100)}>
				<span style:width="{share * 100}%" class:busy={!counted}></span>
			</div>
			<span class="hint">
				The station keeps listening while this runs.
				{copying ? `${old}’s own files aren’t changed.` : 'A year or two of detections takes a few minutes.'}
			</span>
		</div>
	{:else}
		{#if report}
			<p class="state ok">
				<Icon name="check" size={16} weight={2.4} />
				<span>
					{#if report.events}
						Brought in {plural(report.events, 'visit')} of {plural(report.kinds ?? report.species ?? 0, 'kind of bird', 'kinds of birds')}, from
						{number(report.detections ?? 0)}
						detections{report.reviews ? `, with ${plural(report.reviews, 'review')}` : ''}{report.notes ? ` and ${plural(report.notes, 'note')}` : ''}.
						{#if report.clips_linked}{plural(report.clips_linked, 'recording')} came with them.{/if}
						{#if report.already_imported}{number(report.already_imported)} were already here.{/if}
					{:else}
						There was nothing new to bring over.
						{#if report.already_imported}{plural(report.already_imported, 'visit was', 'visits were')} already here.{/if}
						{#if report.clips_linked}{plural(report.clips_linked, 'recording')} {report.clips_linked === 1 ? 'was' : 'were'} added to
						them.{/if}
					{/if}
					{#if report.both_heard}
						{plural(report.both_heard, 'visit')} that Wrennie had already heard and counted {report.both_heard === 1 ? 'was' : 'were'}
						left out, so nothing counts twice.
					{/if}
				</span>
			</p>
			{#if report.warnings?.length}
				<ul class="told look" aria-label="To look at">
					{#each report.warnings as said (said)}<li>{said}</li>{/each}
				</ul>
			{/if}
			{#if report.remarks?.length}
				<details class="told">
					<summary>Details</summary>
					<ul>
						{#each report.remarks as said (said)}<li>{said}</li>{/each}
					</ul>
				</details>
			{/if}
		{:else if kept}
			<p class="state ok">
				<Icon name="check" size={16} weight={2.4} />
				<span>
					Copied {plural(kept.kept ?? 0, 'recording')} ({bytes(kept.bytes ?? 0)}) to this station.
					{#if kept.missing}{plural(kept.missing, 'recording')} couldn’t be read from {old}’s folder.{/if}
					{#if kept.no_room}There wasn’t enough space for {number(kept.no_room)} more.{/if}
				</span>
			</p>
		{:else if job?.phase === 'failed' && job.error}
			<p class="form-error" role="alert">It stopped: {job.error}</p>
		{:else if tucked && !copying}
			<p class="hint">Nothing has been brought in yet.</p>
		{/if}
		{#if copying}
			<!-- (copies are asked for by the page around this) -->
		{:else if tucked}
			<details class="only">
				<summary>Bring over only its detections, from a copy of birds.db</summary>
				<div class="inside">{@render chooser()}</div>
			</details>
		{:else if !report && !kept}
			{@render chooser()}
		{/if}
	{/if}
	{#if error}<p class="form-error" role="alert">{error}</p>{/if}
</div>

<style>
	.told {
		margin: 0;
		font-size: 13.5px;
		line-height: 1.5;
		color: var(--ink-2);
	}
	ul.told,
	.told ul {
		margin: 4px 0 0;
		padding-left: 18px;
		display: flex;
		flex-direction: column;
		gap: 4px;
	}
	/* What came over differently than might be expected: worth a look, so it stands out. */
	ul.told.look {
		margin: 0;
		padding: 12px 14px 12px 32px;
		border-radius: var(--radius-sm);
		background: var(--ember-soft);
		color: var(--ember);
	}
	.told summary {
		padding: 8px 0;
		cursor: pointer;
		font-weight: 600;
		color: var(--moss-ink);
	}
	.history {
		display: flex;
		flex-direction: column;
		gap: 12px;
	}
	.steps {
		margin: 0;
		padding-left: 20px;
		display: flex;
		flex-direction: column;
		gap: 6px;
		max-width: 72ch;
		font-size: 14px;
		line-height: 1.5;
		color: var(--ink-2);
	}
	.steps strong {
		color: var(--ink);
	}
	.choose {
		position: relative;
		align-self: flex-start;
		cursor: pointer;
	}
	.choose input {
		position: absolute;
		inset: 0;
		opacity: 0;
		cursor: pointer;
	}
	.choose:focus-within {
		outline: 2px solid var(--moss);
		outline-offset: 2px;
	}
	.only summary {
		padding: 11px 0;
		cursor: pointer;
		font-size: 14px;
		font-weight: 600;
		color: var(--moss-ink);
	}
	.inside {
		display: flex;
		flex-direction: column;
		align-items: flex-start;
		gap: 12px;
		padding: 6px 0 2px;
	}
	.state {
		display: flex;
		align-items: flex-start;
		gap: 9px;
		padding: 12px 14px;
		border-radius: var(--radius-sm);
		font-size: 14px;
		line-height: 1.45;
	}
	.state :global(svg) {
		flex: none;
		margin-top: 2px;
	}
	.state.ok {
		background: var(--moss-soft);
		color: var(--moss-ink);
	}
	.progress-block {
		display: flex;
		flex-direction: column;
		gap: 8px;
	}
	.label {
		font-size: 14px;
		font-weight: 600;
	}
	.bar {
		height: 8px;
		border-radius: 999px;
		background: var(--sunken);
		overflow: hidden;
	}
	.bar span {
		display: block;
		height: 100%;
		border-radius: inherit;
		background: var(--moss);
		transition: width 0.4s ease;
	}
	.bar span.busy {
		animation: waiting 1.6s ease-in-out infinite;
	}
	@keyframes waiting {
		50% {
			opacity: 0.55;
		}
	}
	.hint {
		font-size: 13px;
		color: var(--ink-3);
	}
	/* A file's name, as it is written on the old station. */
	.code {
		font-size: 0.9em;
	}
	@media (prefers-reduced-motion: reduce) {
		.bar span {
			transition: none;
		}
		.bar span.busy {
			animation: none;
		}
	}
</style>
