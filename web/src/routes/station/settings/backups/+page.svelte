<script lang="ts">
	import { onDestroy, onMount, tick, untrack } from 'svelte';
	import Icon from '$components/Icon.svelte';
	import SettingGroup from '$components/SettingGroup.svelte';
	import SettingRow from '$components/SettingRow.svelte';
	import { api, ApiError, type Backups, type StagedBackup, type StartOver } from '$lib/api';
	import { connectivity } from '$lib/connectivity.svelte';
	import { bytes, clockTime, longDate, number, plural, time } from '$lib/format';
	import { settingsEditor } from '$lib/settings.svelte';
	import { station } from '$lib/station.svelte';
	import { oldApp } from '$lib/oldapp';

	// The app this station came from, by the name its owner knows (BirdNET is the model).
	const old = $derived(oldApp());

	let b = $state<Backups | null>(null);
	let error = $state<string | null>(null);
	let note = $state<string | null>(null);
	let confirming = $state<string | null>(null);
	let busy = $state(false);
	let timer: ReturnType<typeof setTimeout> | null = null;

	async function load() {
		timer = null;
		try {
			b = await api.backups();
		} catch (e) {
			error = e instanceof Error ? e.message : String(e);
		}
		if (b?.task.running || b?.full.downloading) timer = setTimeout(load, 1500);
	}
	onMount(() => {
		load();
		settingsEditor.load(true).catch(() => {});
		api
			.system()
			.then((s) => (helper = s.helper.available))
			.catch(() => {});
	});

	// Whether the station can restart itself (set up by the installer): then finishing a restore is one press.
	let helper = $state(false);
	async function restartWrennie() {
		try {
			await api.power('restart');
			connectivity.expect('restore');
			note = 'Wrennie is restarting. This page will come back in about half a minute.';
		} catch (e) {
			error = e instanceof Error ? e.message : String(e);
		}
	}

	// Back from that: what became of the restore, in place of what was said before it.
	$effect(() => {
		if (!connectivity.back) return;
		untrack(() => {
			note = null;
			error = null;
			if (!timer) void load();
		});
	});

	// Starting over: every detection and recording gone, the station itself kept.
	let over = $state<(StartOver & { confirm: string }) | null>(null);
	let typed = $state('');
	let removed = $state<StartOver | null>(null);

	let refused = $state<string | null>(null); // (said beside the button: the top of the page is out of sight)
	/** A backup that is still being made: what starting over now would do to it, and so why to wait. */
	const wait = $derived(
		b?.full.downloading
			? {
					title: 'Wait for the full backup to finish',
					why: 'Wrennie is still copying your recordings into the backup. If you started over now, the recordings it hasn’t copied yet would be deleted from the station and missing from the backup. You can start over as soon as the download finishes.'
				}
			: b?.task.running
				? {
						title: 'Wait for the backup to finish',
						why: 'Wrennie is still saving your detections. If you started over now, they could be missing from the backup. You can start over as soon as it finishes.'
					}
				: null
	);
	/** What it would delete, one kind to a line. */
	const goes = $derived.by(() => {
		if (!over) return [];
		const some = (n: number, words: string) => (n ? [words] : []);
		return [
			...some(over.detections, `${plural(over.detections, 'detection')} from ${plural(over.days, 'day')}`),
			...some(over.recordings, `${plural(over.recordings, 'recording')} of birds`),
			...some(over.other_recordings, `${plural(over.other_recordings, 'recording')} of other sounds`),
			...some(over.answers, `${plural(over.answers, 'answer')} given in Review`),
			...some(over.deleted, `${plural(over.deleted, 'item')} in Recently deleted`)
		];
	});

	async function askStartOver() {
		removed = null;
		refused = null;
		typed = '';
		try {
			over = await api.startOverPreview();
		} catch (e) {
			error = e instanceof Error ? e.message : String(e);
		}
	}
	async function startOver() {
		if (!over) return;
		busy = true;
		refused = null;
		try {
			removed = await api.startOver(typed);
			over = null;
			void station.load();
			void station.refreshReviewCount();
		} catch (e) {
			refused = e instanceof Error ? e.message : String(e);
		} finally {
			busy = false;
			await load();
		}
	}
	/** A full backup has begun to download: the page says so until the station has sent the last of it. */
	const downloading = () => void setTimeout(load, 700);
	/** The restore that couldn't be done is tried at the next start, once there is room for it. */
	async function tryAgain() {
		busy = true;
		note = null;
		error = null;
		try {
			await api.restoreAgain();
		} catch (e) {
			error = e instanceof ApiError || e instanceof Error ? e.message : String(e);
		} finally {
			busy = false;
			await load();
		}
	}
	const newest = $derived(b?.items.find((i) => i.name.endsWith('.tar.gz')) ?? null);

	// A backup sent from this device: read a piece at a time, checked by the station as it arrives.
	let picker = $state<HTMLInputElement | null>(null);
	let unsent = $state<string | null>(null); // why one couldn't be taken, or restored
	let sending = $state<{ name: string; sent: number; total: number } | null>(null);
	async function sendBackup(file: File | undefined) {
		if (!file) return;
		unsent = null;
		note = null;
		sending = { name: file.name, sent: 0, total: file.size };
		try {
			await api.uploadBackup(file, (sent, total) => (sending = { name: file.name, sent, total }));
		} catch (e) {
			unsent = e instanceof ApiError || e instanceof Error ? e.message : String(e);
		} finally {
			sending = null;
			if (picker) picker.value = '';
			await load();
		}
		if (!unsent) await look('restore-offered');
	}
	/** Bring a part of the page into view, and have it read out. */
	async function look(id: string) {
		await tick();
		const at = document.getElementById(id);
		at?.focus({ preventScroll: true });
		at?.scrollIntoView({ block: 'nearest' });
	}
	/** What it holds has been seen, and it is to be restored. */
	async function accept(offer_id: string | undefined) {
		busy = true;
		unsent = null;
		note = null;
		try {
			await api.acceptRestore(offer_id);
		} catch (e) {
			unsent = e instanceof ApiError || e instanceof Error ? e.message : String(e);
		} finally {
			busy = false;
			await load();
		}
		if (!unsent) await look('restore-waiting');
	}
	/** Not after all: the backup that was sent (`offer_id`), or the one that waits for a restart. */
	async function decline(offer_id?: string) {
		busy = true;
		unsent = null;
		error = null;
		try {
			await api.cancelRestore(offer_id);
		} catch (e) {
			const why = e instanceof ApiError || e instanceof Error ? e.message : String(e);
			if (offer_id) unsent = why;
			else error = why;
		} finally {
			busy = false;
			await load();
		}
	}
	/** A backup's own stamp (YYYYMMDD-HHMMSS, UTC) as a moment. */
	const stamped = (s: string | null | undefined) => {
		const m = /^(\d{4})(\d{2})(\d{2})-(\d{2})(\d{2})(\d{2})$/.exec(s ?? '');
		return m ? Date.UTC(+m[1], +m[2] - 1, +m[3], +m[4], +m[5], +m[6]) : null;
	};
	onDestroy(() => timer && clearTimeout(timer));

	async function backUp() {
		note = null;
		error = null;
		try {
			await api.backUpNow();
		} catch (e) {
			error = e instanceof Error ? e.message : String(e);
		}
		await load();
	}

	async function restore(name: string) {
		busy = true;
		note = null;
		error = null;
		try {
			note = (await api.stageRestore(name)).message;
			confirming = null;
		} catch (e) {
			error = e instanceof ApiError || e instanceof Error ? e.message : String(e);
		} finally {
			busy = false;
			await load();
		}
	}

	async function setSecrets(on: boolean) {
		await settingsEditor.save((d) => (d.storage.backup_secrets = on));
		await load();
	}

	const REASONS: Record<string, string> = {
		daily: 'Nightly',
		weekly: 'Weekly',
		update: 'Before an update',
		migration: 'Before an upgrade',
		manual: 'Made by hand',
		restore: 'Before a restore',
		upload: 'Sent from a device'
	};
	const when = (ms: number) => {
		const iso = new Date(ms).toLocaleDateString('en-CA', { timeZone: station.tz });
		return `${longDate(iso)}, ${time(ms, station.tz)}`;
	};
</script>

<svelte:head><title>Backups · Settings · Wrennie</title></svelte:head>

{#snippet passwords(inside: boolean)}
	<span>
		{inside
			? 'This backup contains passwords for cameras and alerts. They’ll replace the ones on the station.'
			: 'This backup doesn’t contain passwords. The station keeps its own for cameras and alerts that are the same in the backup. You’ll need to enter the others again.'}
	</span>
{/snippet}

{#snippet lacks(held: StagedBackup)}
	{#if held.missing}
		<strong>{plural(held.missing, 'recording')} {held.missing === 1 ? 'is' : 'are'} missing from this backup. {held.missing === 1 ? 'Its detection is' : 'Their detections are'} in it.</strong>
	{/if}
	{#if held.damaged}
		<strong>{plural(held.damaged, 'recording')} in this backup {held.damaged === 1 ? 'is damaged. It’s' : 'are damaged. They’re'} empty or cut short.</strong>
	{/if}
	{#if held.linked}
		<strong>{plural(held.linked, 'recording')} {held.linked === 1 ? 'was' : 'were'} kept in {old}’s own folder, which isn’t on this station.</strong>
	{/if}
{/snippet}

{#if error}<p class="form-error" role="alert">{error}</p>{/if}

<SettingGroup
	title="Kept on the station"
	titleId="backups-title"
	lead={`The station backs itself up every night at ${clockTime(3 * 60 + 15)}. Each backup is one file with its detections, reviews, notes and settings. It keeps three daily backups, two weekly ones, and the ones made before updates. Download one from time to time and keep it somewhere else too.`}
>
	<div class="block stack">
	{#if b?.restore_problem}
		{@const made = stamped(b.restore_problem.name === 'full' ? b.restore_full?.created : /\d{8}-\d{6}/.exec(b.restore_problem.name)?.[0])}
		<div class="pending wrong" role="alert">
			<Icon name="alert" size={16} />
			<span>
				<strong>The {b.restore_problem.name === 'full' ? 'full backup' : 'backup'}{made ? ` made ${when(made)}` : ''} wasn’t restored.</strong>
				{b.restore_problem.message ?? 'There was no room left on the station.'}
				{b.restore_pending ? 'Wrennie will try again the next time it starts.' : 'Nothing on the station has changed, and the backup is still here.'}
			</span>
			{#if !b.restore_pending}
				<span class="pending-actions">
					<button class="btn btn-ink sm" type="button" onclick={tryAgain} disabled={busy}>{busy ? 'Checking…' : 'Try again'}</button>
					<button class="btn btn-line sm" type="button" onclick={() => decline()} disabled={busy}>Don’t restore</button>
				</span>
			{/if}
		</div>
	{/if}
	{#if b?.restore_pending}
		<div class="pending" id="restore-waiting" tabindex="-1">
			<Icon name="refresh" size={16} />
			{#if b.restore_full}
				{@const made = stamped(b.restore_full.created)}
				<span class="told">
					<span>
					Restart Wrennie to finish restoring the full backup{b.restore_full.station ? ` of ${b.restore_full.station}` : ''}{made ? `, made ${when(made)}` : ''},
					with {plural(b.restore_full.recordings ?? 0, 'recording')}. The station’s current recordings will be replaced by the ones in the
					backup. Its current detections and settings will be saved in a new backup first.
					</span>
					{@render lacks(b.restore_full)}
					{@render passwords(!!b.restore_full.secrets)}
				</span>
			{:else}
				{@const waiting = b.items.find((i) => i.name === b?.restore_pending)}
				<span class="told">
					<span>Restart Wrennie to finish restoring {b.restore_pending}. The station’s current data will be saved in a new backup first.</span>
					{#if waiting?.passwords != null}{@render passwords(waiting.passwords)}{/if}
				</span>
			{/if}
			<span class="pending-actions">
				{#if helper}<button class="btn btn-ink sm" type="button" onclick={restartWrennie}>Restart Wrennie now</button>{/if}
				<button class="btn btn-line sm" type="button" onclick={() => decline()} disabled={busy}>Don’t restore</button>
			</span>
		</div>
	{/if}
	{#if note}<p class="done" role="status">{note}</p>{/if}

	<div class="row-actions">
		<button class="btn btn-ink" type="button" onclick={backUp} disabled={!b || b.task.running}>
			<Icon name="storage" size={16} />{b?.task.running ? 'Backing up…' : 'Back up now'}
		</button>
		{#if b}<span class="hint">{bytes(b.free_bytes)} free on the station</span>{/if}
	</div>
	{#if b?.task.error}<p class="form-error" role="alert">{b.task.error}</p>{/if}
	</div>

	{#if !b}
		<div class="block"><div class="skeleton" style="height: 120px; border-radius: 12px" aria-hidden="true"></div></div>
	{:else}
		<ul class="list">
			{#each b.items as item (item.name)}
				<li>
					<span class="who">
						<span class="name">{when(item.created_utc_ms)}</span>
						<span class="sub">{REASONS[item.reason] ?? item.reason} · {bytes(item.bytes)}{item.passwords ? ' · Contains passwords' : ''}</span>
					</span>
					<span class="actions">
						{#if confirming === item.name}
							<span class="ask">Restore this backup?</span>
							<button class="btn btn-quiet sm" type="button" onclick={() => (confirming = null)}>Keep things as they are</button>
							<button class="btn btn-ink sm" type="button" onclick={() => restore(item.name)} disabled={busy}>
								{busy ? 'Checking…' : 'Restore'}
							</button>
						{:else}
							{#if item.name.endsWith('.tar.gz')}
								<a class="btn btn-quiet sm" href="/api/v2/backups/{encodeURIComponent(item.name)}" download><Icon name="download" size={14} />Download</a>
								<button class="btn btn-quiet sm" type="button" onclick={() => (confirming = item.name)}>Restore…</button>
							{:else}
								<span class="sub">Made before an upgrade</span>
							{/if}
						{/if}
					</span>
				</li>
			{:else}
				<li class="none">No backups yet. The first one will be made tonight, or you can make one now with the button above.</li>
			{/each}
		</ul>
	{/if}
</SettingGroup>

<SettingGroup
	title="Everything, with recordings"
	titleId="full-backup"
	lead="The backups above include the station’s detections and settings, but not its recordings. A full backup includes the recordings too. It’s created while it downloads, so it takes up almost no space on the station. It’s a standard .tar file that any computer can open."
>
	<div class="block row-actions">
		<a class="btn btn-ink" href="/api/v2/backups/full.tar" download onclick={downloading}><Icon name="download" size={16} />Download a full backup</a>
		{#if b?.full.downloading}<span class="hint" role="status">A full backup is downloading. Keep your browser open until it finishes.</span>
		{:else if b}<span class="hint">About {bytes(b.full.bytes)}, with {plural(b.full.recordings, 'recording')}{b.secrets ? '. Contains passwords' : ''}</span>{/if}
	</div>
	{#if b?.full.linked}
		<div class="block">
			<p class="left-out">
				<strong>{plural(b.full.linked, 'recording')} from {old} {b.full.linked === 1 ? 'isn’t' : 'aren’t'} in it</strong>
				({bytes(b.full.linked_bytes)}). {b.full.linked === 1 ? 'It still plays' : 'They still play'} from its own folder. To add
				{b.full.linked === 1 ? 'it' : 'them'}, first press “Keep copies here” in
				<a href="/station/settings/advanced#moving-title">Settings → Advanced</a>.
			</p>
		</div>
	{/if}
</SettingGroup>

<SettingGroup title="Restore from a file" titleId="restore-file">
	{#snippet intro()}
		Use a backup or full backup you downloaded, from this station or another one. The station checks the file and shows you what’s in it.
		Nothing changes until you choose to restore it. (For a backup made by {old}, see
		<a href="/station/settings/advanced#moving-title">Coming from {old}</a>.)
	{/snippet}
	<div class="block stack">
	{#if unsent}<p class="form-error" role="alert">{unsent}</p>{/if}
	{#if b?.restore_offered && !sending}
		{@const held = b.restore_offered}
		{@const made = stamped(held.created)}
		<div class="pending offered" id="restore-offered" tabindex="-1" role="group" aria-label="The backup you uploaded">
			<Icon name="storage" size={16} />
			<span class="told">
				<strong>{held.kind === 'full' ? 'Full backup' : 'Backup'}{held.station ? ` of ${held.station}` : ''}{made ? `, made ${when(made)}` : ''}</strong>
				{#if held.kind === 'full'}
					<span>
						It has {plural(held.recordings ?? 0, 'recording')}. If you restore it, they’ll replace {b.full.recordings === 1 ? 'the one recording' : `the ${number(b.full.recordings)} recordings`} on
						the station now. The station’s current detections and settings will be saved in a new backup first.
					</span>
				{:else}
					<span>It has detections, reviews, notes and settings, but no recordings. If you restore it, the station’s current data will be saved in a new backup first.</span>
				{/if}
				{@render lacks(held)}
				{@render passwords(!!held.secrets)}
			</span>
			<span class="pending-actions">
				<button class="btn btn-ink sm" type="button" onclick={() => accept(held.offer_id)} disabled={busy}>{busy ? 'Checking…' : 'Restore this backup'}</button>
				<button class="btn btn-line sm" type="button" onclick={() => decline(held.offer_id)} disabled={busy}>Don’t restore</button>
			</span>
		</div>
	{/if}
	<input
		bind:this={picker}
		class="visually-hidden"
		type="file"
		accept=".tar,.gz,.tgz,application/gzip,application/x-tar"
		tabindex="-1"
		aria-hidden="true"
		onchange={(e) => sendBackup(e.currentTarget.files?.[0])}
	/>
	{#if sending}
		<div class="sending" role="status">
			<span>Sending {sending.name}: {bytes(sending.sent)} of {bytes(sending.total)}{sending.sent >= sending.total ? '. Checking it…' : ''}</span>
			<progress max={sending.total || 1} value={sending.sent} aria-label="How much of the file has been sent"></progress>
		</div>
	{:else}
		<div class="row-actions">
			<button class="btn btn-line" type="button" onclick={() => picker?.click()}><Icon name="upload" size={16} />Choose a backup file</button>
			{#if b}<span class="hint">{bytes(b.free_bytes)} free on the station</span>{/if}
		</div>
	{/if}
	</div>
</SettingGroup>

<SettingGroup title="Passwords in backups" titleId="secrets-title">
	<SettingRow
		label
		control="switch"
		title="Include stream passwords and alert tokens"
		hint="Useful if you’re moving to a new station with a backup. If this is off, restoring a backup keeps only the passwords of cameras and alerts that are the same in the backup, and you’ll need to enter the others again. Account passwords can never be read from a backup, either way."
	>
		<input
			class="switch"
			type="checkbox"
			checked={b?.secrets ?? false}
			disabled={!settingsEditor.current}
			onchange={(e) => setSecrets((e.target as HTMLInputElement).checked)}
		/>
	</SettingRow>
</SettingGroup>

<SettingGroup
	title="Start over"
	titleId="start-over"
	lead="Delete everything the station has heard and start fresh. This doesn’t change your settings, accounts, alerts, notes or weather history, or the photo and rules for each bird."
>
	<div class="block stack">
	{#if removed}
		<p class="done" role="status">
			Done. {plural(removed.detections, 'detection')} and {plural(removed.recordings + removed.other_recordings, 'recording')} were deleted, which freed
			{bytes(removed.bytes)}. The station is still listening, and new detections will appear as it hears birds.
			{#if removed.stuck_bytes}Some recording files ({bytes(removed.stuck_bytes)}) couldn’t be removed from the disk. Wrennie will try again the next time it starts.{/if}
		</p>
	{/if}
	{#if !over}
		<div class="row-actions">
			<button class="btn btn-danger" type="button" onclick={askStartOver}><Icon name="trash" size={16} />Start over…</button>
		</div>
	{:else}
		<div class="over">
			{#if goes.length}
				<h3 class="deletes">Starting over will delete:</h3>
				<ul>
					{#each goes as line (line)}<li>{line}</li>{/each}
				</ul>
				<p>
					This can’t be undone. The only way to get anything back is to restore a backup. Deleting it all frees about {bytes(over.bytes)}.
					{#if over.linked}
						{over.linked === 1 ? 'The one recording' : `The ${number(over.linked)} recordings`} in {old}’s own folder won’t be deleted.
					{/if}
				</p>
				{#if wait}
					<div class="waits" role="status">
						<Icon name="clock" size={18} />
						<div>
							<h3>{wait.title}</h3>
							<p>{wait.why}</p>
						</div>
					</div>
				{:else}
					<h3 class="next">Save a copy first</h3>
					<p>
						A backup saves your detections, answers and notes. A full backup saves your recordings too, and downloads to this device.
						{newest ? `Your latest backup is from ${when(newest.created_utc_ms)}.` : 'You don’t have a backup yet.'}
					</p>
					<div class="row-actions">
						<button class="btn btn-line" type="button" onclick={backUp} disabled={!b}><Icon name="storage" size={16} />Make a backup</button>
						<a class="btn btn-line" href="/api/v2/backups/full.tar" download onclick={downloading}><Icon name="download" size={16} />Download a full backup</a>
					</div>
					<label class="field confirm">
						<span class="label">To delete everything, type “{over.confirm}”</span>
						<input bind:value={typed} autocomplete="off" autocapitalize="off" spellcheck="false" />
					</label>
				{/if}
				{#if refused}<p class="form-error" role="alert">{refused}</p>{/if}
				<div class="row-actions">
					<button class="btn btn-quiet" type="button" onclick={() => (over = null)} disabled={busy}>Cancel</button>
					{#if !wait}
						<button class="btn btn-danger go" type="button" onclick={startOver} disabled={busy || typed.trim().toLowerCase() !== over.confirm}>
							{busy ? 'Deleting…' : 'Delete everything and start over'}
						</button>
					{/if}
				</div>
			{:else}
				<p>There’s nothing to delete yet.</p>
				<div class="row-actions"><button class="btn btn-quiet" type="button" onclick={() => (over = null)}>Close</button></div>
			{/if}
		</div>
	{/if}
	</div>
</SettingGroup>

<style>
	.form-error {
		margin-bottom: 0;
	}
	.sending {
		display: flex;
		flex-direction: column;
		gap: 8px;
		font-size: 14px;
		color: var(--ink-2);
	}
	.sending progress {
		width: 100%;
		height: 8px;
		accent-color: var(--moss);
	}
	.stack {
		display: flex;
		flex-direction: column;
		gap: 14px;
	}
	.list {
		list-style: none;
		margin: 0;
		padding: 0;
	}
	.list li {
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: 10px 14px;
		flex-wrap: wrap;
		min-height: 64px;
		padding: 12px 22px;
		border-top: 1px solid var(--line);
	}
	.list li:first-child {
		border-top: 0;
	}
	.who {
		display: flex;
		flex-direction: column;
		gap: 2px;
		min-width: 0;
	}
	.name {
		font-size: 15px;
		font-weight: 650;
	}
	.sub,
	.hint {
		font-size: 13px;
		color: var(--ink-3);
	}
	.left-out {
		margin: 0;
		font-size: 14px;
		color: var(--ink-2);
	}
	.left-out a {
		text-decoration: underline;
		text-underline-offset: 3px;
	}
	.left-out strong {
		font-weight: 650;
		color: var(--ink);
	}
	.actions {
		display: flex;
		gap: 6px;
		flex-wrap: wrap;
		align-items: center;
	}
	.ask {
		font-size: 13.5px;
		font-weight: 600;
		color: var(--ink);
	}
	.row-actions {
		display: flex;
		align-items: center;
		gap: 12px;
		flex-wrap: wrap;
	}
	/* A restore that is waiting for a restart: the one thing on the page that needs someone. */
	.pending {
		display: flex;
		align-items: center;
		gap: 10px 12px;
		flex-wrap: wrap;
		padding: 14px 16px;
		border-radius: var(--radius);
		background: var(--ember-soft);
		color: var(--ember);
		font-size: 14px;
	}
	.pending > span:first-of-type {
		flex: 1 1 320px;
		min-width: 0;
	}
	.pending strong {
		font-weight: 650;
	}
	.told {
		display: grid;
		gap: 6px;
	}
	/* One that was sent, and is only being looked at: nothing on the station waits for it. */
	.pending.offered {
		align-items: flex-start;
		background: var(--moss-soft);
		color: var(--ink-2);
	}
	.offered strong {
		color: var(--ink);
	}
	.offered .pending-actions {
		flex-basis: 100%;
	}
	.pending-actions {
		display: flex;
		gap: 8px;
		flex-wrap: wrap;
	}
	.done {
		padding: 10px 14px;
		border-radius: var(--radius-sm);
		background: var(--moss-soft);
		color: var(--moss-ink);
		font-size: 14px;
	}
	.list li.none {
		min-height: 0;
		font-size: 14px;
		color: var(--ink-3);
	}
	/* Starting over can't be undone: it is spelled out, and asked for by typing. */
	.over {
		display: flex;
		flex-direction: column;
		gap: 14px;
		padding: 18px;
		border: 1px solid color-mix(in oklab, var(--danger) 45%, transparent);
		border-radius: var(--radius);
		font-size: 14.5px;
		line-height: 1.5;
		color: var(--ink-2);
	}
	.over h3 {
		margin: 0;
		font-size: 15px;
		font-weight: 650;
		color: var(--ink);
	}
	.over h3.deletes {
		color: var(--danger);
	}
	.over h3.next {
		padding-top: 16px;
		border-top: 1px solid var(--line);
	}
	.over ul {
		display: grid;
		gap: 2px;
		margin: 0;
		padding-left: 20px;
		color: var(--ink);
	}
	/* While a backup is still being made: why it is worth waiting for, in place of the last step. */
	.waits {
		display: flex;
		gap: 12px;
		padding: 14px 16px;
		border-radius: var(--radius-sm);
		background: var(--ember-soft);
		color: var(--ink);
	}
	.waits :global(svg) {
		flex: none;
		margin-top: 2px;
		color: var(--ember);
	}
	.waits p {
		margin: 4px 0 0;
	}
	.confirm {
		max-width: 320px;
	}
	.btn-danger.go,
	.btn-danger.go:hover:not(:disabled) {
		border-color: transparent;
		background: var(--danger);
		color: var(--surface);
	}
	.btn-danger.go:hover:not(:disabled) {
		opacity: 0.9;
	}
	@media (max-width: 640px) {
		.list li {
			padding: 12px 16px;
		}
		/* A thumb's worth of button on a phone. */
		.list .btn.sm,
		.pending .btn.sm {
			height: 44px;
		}
	}
</style>
