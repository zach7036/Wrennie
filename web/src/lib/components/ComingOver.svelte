<script lang="ts">
	/**
	 * Coming from BirdNET-Pi, in one place: what it heard, how it was set up and what it recorded,
	 * brought over in whichever way suits where the old station is. The fullest way is offered
	 * first: the BirdNET-Pi on this computer when there is one (read where it is), otherwise the one
	 * file its own "Backup data" makes. The piecemeal ways (a copy of birds.db, its settings files)
	 * are folded away under the part of it they bring. Nothing of BirdNET-Pi's is ever changed.
	 *
	 * Last, on a station that runs beside a BirdNET-Pi (and only where it is asked for: Settings),
	 * taking its place on the computer, and going back.
	 */
	import { onMount } from 'svelte';
	import CameOver from './CameOver.svelte';
	import HistoryImport from './HistoryImport.svelte';
	import Icon from './Icon.svelte';
	import MovingOver from './MovingOver.svelte';
	import TakingOver from './TakingOver.svelte';
	import { api, type BirdNetPiBeside } from '$lib/api';
	import { bytes, number } from '$lib/format';
	import { oldApp, oldTools } from '$lib/oldapp';

	// The app this station came from, by the name its owner knows (BirdNET is the model).
	const old = $derived(oldApp());

	let {
		level = 3,
		takeover = false,
		ondone,
		onsettings
	}: {
		/** The heading level of the parts (one below whatever heads this on the page). */
		level?: 2 | 3;
		/** Offer to take the place of a BirdNET-Pi on this computer (and to go back). */
		takeover?: boolean;
		/** Something of its history or its recordings has come in. */
		ondone?: () => void;
		/** Some of its settings were taken. */
		onsettings?: () => void;
	} = $props();

	const SPARE = 512 * 1024 * 1024; // what the station always keeps free
	const heading = $derived(`h${level}`);

	let there = $state<BirdNetPiBeside | null>(null);
	let history = $state<HistoryImport | null>(null);
	let copies = $state<HistoryImport | null>(null);
	let settings = $state<MovingOver | null>(null);
	let bringing = $state(false); // history is being sent or read in
	let copying = $state(false); // copies of recordings are being made
	let copied = $state(false); // ...or there is something to say about them
	let taking = $state(false); // there is a BirdNET-Pi here whose place could be taken
	let taken = $state(false); // and Wrennie has taken it
	let moved = $state(false); // ...so what came over with the station is said first
	const working = $derived(bringing || copying);
	let withRecordings = $state(true);
	let said = $state<string | null>(null); // about the file just chosen
	let refused = $state<string | null>(null); // ...when it can't be sent at all
	let picker = $state<HTMLInputElement | null>(null);

	async function look() {
		try {
			there = await api.birdNetPiBeside();
		} catch {
			there = null; // a station that can't say is treated as one with nothing beside it
		}
	}
	onMount(look);

	async function backupChosen(file: File | undefined) {
		if (picker) picker.value = '';
		if (!file) return;
		said = null;
		refused = null;
		// A .tar says so in its first block: anything else is turned away before any of it is sent.
		const start = new Uint8Array(await file.slice(0, 512).arrayBuffer());
		if (start.length < 512 || new TextDecoder().decode(start.slice(257, 262)) !== 'ustar') {
			refused = `That file isn’t a ${old} backup. To make one, open ${oldTools()} → System Controls and press Backup data. The file’s name looks like backup-20260927T101500.tar.`;
			return;
		}
		if (withRecordings && there && file.size + SPARE > there.free_bytes) {
			refused = `That file is ${bytes(file.size)}, and the station has ${bytes(there.free_bytes)} free. Uncheck “Bring its recordings too” to bring the rest of it.`;
			return;
		}
		const held = await history?.sendBackup(file, withRecordings);
		if (!held) return;
		if (Object.keys(held.files).length) await settings?.give(held.files, true);
		if (held.no_room) said = `There wasn’t enough space for ${number(held.no_room)} of its recordings. The rest were copied.`;
		else if (!held.history) said = 'That backup had no birds.db in it, so there was no history to bring in. Its settings are listed below.';
	}

	function finished() {
		look(); // (recordings may play from its folder now, or no longer)
		settings?.again(); // (recordings it had locked can be pinned once they are here)
		ondone?.();
	}

	const beside = $derived(!!there?.found && (there.history || there.settings.length > 0));
	const linked = $derived(there?.linked.count ?? 0);
	const room = $derived(!there || there.linked.bytes + SPARE <= there.free_bytes);
</script>

{#snippet backup()}
	<ol class="steps">
		<li>
			In {old}, open <strong>{oldTools()} → System Controls</strong> and press <strong>Backup data</strong>. This downloads one file
			(<span class="code">backup-….tar</span>) with its history, settings and recordings. If you have years of recordings, the file is large and
			takes a while. (It doesn’t include recordings {old} couldn’t process, which are in its <span class="code">BirdSongs/Failed</span> folder.)
		</li>
		<li>Choose that file here. Its history starts coming over right away. Its settings are listed for you to look through first, before anything changes.</li>
	</ol>
	<label class="check">
		<input type="checkbox" bind:checked={withRecordings} disabled={working} />
		<span>
			Bring its recordings too
			<small>You’ll need about as much free space as the size of the file{there ? ` (the station has ${bytes(there.free_bytes)} free)` : ''}.</small>
		</span>
	</label>
	<label class="btn {beside ? 'btn-line' : 'btn-ink'} choose" class:off={working}>
		<Icon name="upload" size={16} />Choose its backup file
		<input bind:this={picker} type="file" accept=".tar,application/x-tar" disabled={working} onchange={(e) => backupChosen(e.currentTarget.files?.[0])} />
	</label>
	{#if refused}<p class="form-error" role="alert">{refused}</p>{/if}
	{#if said}<p class="hint said" role="status">{said}</p>{/if}
{/snippet}

<div class="coming">
	{#if takeover}
		<section class="way came" aria-labelledby="came-over" hidden={!moved}>
			<svelte:element this={heading} id="came-over" class="part-title">What came over with your station</svelte:element>
			<CameOver bind:showing={moved} level={level === 2 ? 3 : 4} />
		</section>
	{/if}
	{#if beside && there}
		<section class="way" aria-labelledby="way-beside">
			<svelte:element this={heading} id="way-beside" class="part-title">The {old} on this computer</svelte:element>
			<p class="say">
				Wrennie only reads its files and never changes them. {#if there.recordings}Its recordings play here from its own folder, except the
				ones it couldn’t process (in <span class="code">BirdSongs/Failed</span>).{/if}
			</p>
			<div class="row">
				{#if there.history}
					<button class="btn btn-ink" type="button" onclick={() => history?.fromBeside()} disabled={working}>Bring in what it heard</button>
				{/if}
				{#if there.settings.length}
					<button class="btn {there.history ? 'btn-line' : 'btn-ink'}" type="button" onclick={() => settings?.fromBeside()}>Look through its settings</button>
				{/if}
			</div>
			<details class="only">
				<summary>From its backup file instead</summary>
				<div class="inside">{@render backup()}</div>
			</details>
		</section>
	{:else}
		<section class="way" aria-labelledby="way-backup">
			<svelte:element this={heading} id="way-backup" class="part-title">Its backup: everything in one file</svelte:element>
			{@render backup()}
		</section>
	{/if}

	<section class="part" aria-labelledby="history-title">
		<svelte:element this={heading} id="history-title" class="part-title">What it heard</svelte:element>
		<HistoryImport bind:this={history} bind:working={bringing} tucked ondone={finished} />
	</section>

	<section class="part" aria-labelledby="its-settings">
		<svelte:element this={heading} id="its-settings" class="part-title">How it was set up</svelte:element>
		<MovingOver bind:this={settings} tucked level={level === 2 ? 3 : 4} ondone={() => onsettings?.()} />
	</section>

	<section class="part" aria-labelledby="its-recordings" hidden={!linked && !copied}>
		<svelte:element this={heading} id="its-recordings" class="part-title">Its recordings</svelte:element>
		{#if linked && !copying}
			<p class="say">
				{number(linked)}
				{linked === 1 ? 'recording still plays' : 'recordings still play'} from {old}’s folder ({bytes(there?.linked.bytes ?? 0)}). If {old}
				is ever removed, they’re lost too, unless you keep copies here. {old}’s own files aren’t changed.
			</p>
			{#if !room}
				<p class="hint">There isn’t enough free space to copy them all. The station has {bytes(there?.free_bytes ?? 0)} free.</p>
			{/if}
			<div class="row">
				<button class="btn btn-line" type="button" onclick={() => copies?.keep()} disabled={working || !room}>Keep copies here</button>
			</div>
		{/if}
		<HistoryImport about="recordings" bind:this={copies} bind:working={copying} bind:showing={copied} ondone={finished} />
	</section>

	{#if takeover}
		<section class="part" aria-labelledby="taking-over" hidden={!taking}>
			<svelte:element this={heading} id="taking-over" class="part-title">{taken ? 'Wrennie runs your station now' : 'The last step: switch over to Wrennie'}</svelte:element>
			<TakingOver bind:showing={taking} bind:done={taken} />
		</section>
	{/if}
</div>

<style>
	.coming {
		display: flex;
		flex-direction: column;
	}
	.way,
	.part {
		display: flex;
		flex-direction: column;
		align-items: flex-start;
		gap: 12px;
	}
	.part {
		margin-top: 22px;
		padding-top: 22px;
		border-top: 1px solid var(--line);
	}
	.part[hidden],
	.way[hidden] {
		display: none;
	}
	/* What came over stands first, ruled off from the ways of bringing more. */
	.came {
		margin-bottom: 22px;
		padding-bottom: 22px;
		border-bottom: 1px solid var(--line);
	}
	.part > :global(div) {
		align-self: stretch;
	}
	.part-title {
		font-size: 17px;
		line-height: 1.25;
		letter-spacing: -0.015em;
	}
	.say {
		max-width: 72ch;
		font-size: 14px;
		line-height: 1.5;
		color: var(--ink-2);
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
	/* A file's or a folder's name, as it is written on the old station. */
	.code {
		font-size: 0.9em;
	}
	.row {
		display: flex;
		align-items: center;
		flex-wrap: wrap;
		gap: 10px 14px;
	}
	.check {
		display: flex;
		align-items: flex-start;
		gap: 10px;
		min-height: 44px;
		font-size: 14px;
		font-weight: 600;
		cursor: pointer;
	}
	.check input {
		width: 18px;
		height: 18px;
		margin-top: 1px;
		flex-shrink: 0;
		accent-color: var(--moss);
	}
	.check small {
		display: block;
		font-size: 13px;
		font-weight: 400;
		color: var(--ink-3);
	}
	.choose {
		position: relative;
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
	.choose.off {
		opacity: 0.45;
		cursor: default;
	}
	.choose.off input {
		cursor: default;
	}
	.only {
		align-self: stretch;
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
	.hint {
		font-size: 13px;
		line-height: 1.45;
		color: var(--ink-3);
	}
	/* Something about the file just chosen that is worth knowing before going on. */
	.said {
		padding: 10px 14px;
		border-radius: var(--radius-sm);
		background: var(--ember-soft);
		color: var(--ember);
	}
</style>
