<script lang="ts">
	import { onDestroy, onMount } from 'svelte';
	import Icon from '$components/Icon.svelte';
	import SettingGroup from '$components/SettingGroup.svelte';
	import SettingRow from '$components/SettingRow.svelte';
	import { api, ApiError, type Backups, type StartOver } from '$lib/api';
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
		if (b?.task.running) timer = setTimeout(load, 1500);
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
			note = 'Wrennie is restarting. This page comes back by itself in about half a minute.';
		} catch (e) {
			error = e instanceof Error ? e.message : String(e);
		}
	}

	// Starting over: every detection and recording gone, the station itself kept.
	let over = $state<(StartOver & { confirm: string }) | null>(null);
	let typed = $state('');
	let removed = $state<StartOver | null>(null);

	async function askStartOver() {
		removed = null;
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
		error = null;
		try {
			removed = await api.startOver(typed);
			over = null;
			void station.load();
			void station.refreshReviewCount();
		} catch (e) {
			error = e instanceof Error ? e.message : String(e);
		} finally {
			busy = false;
			await load();
		}
	}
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
	let sending = $state<{ name: string; sent: number; total: number } | null>(null);
	async function sendBackup(file: File | undefined) {
		if (!file) return;
		error = null;
		note = null;
		sending = { name: file.name, sent: 0, total: file.size };
		try {
			await api.uploadBackup(file, (sent, total) => (sending = { name: file.name, sent, total }));
		} catch (e) {
			error = e instanceof ApiError || e instanceof Error ? e.message : String(e);
		} finally {
			sending = null;
			if (picker) picker.value = '';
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

{#if error}<p class="form-error" role="alert">{error}</p>{/if}

<SettingGroup
	title="Kept on the station"
	titleId="backups-title"
	lead={`The station backs itself up every night at ${clockTime(3 * 60 + 15)}: its detections, reviews, notes and settings, in one file. It keeps the last three nights, two weeks, and copies made before upgrades. Download one now and then to keep it somewhere else too.`}
>
	<div class="block stack">
	{#if b?.restore_problem}
		{@const made = stamped(b.restore_problem.name === 'full' ? b.restore_full?.created : /\d{8}-\d{6}/.exec(b.restore_problem.name)?.[0])}
		<div class="pending wrong" role="alert">
			<Icon name="alert" size={16} />
			<span>
				<strong>The {b.restore_problem.name === 'full' ? 'full backup' : 'backup'}{made ? ` made ${when(made)}` : ''} wasn’t restored.</strong>
				{b.restore_problem.message ?? 'There was no room left on the station.'}
				{b.restore_pending ? 'It is tried again when Wrennie next starts.' : 'The station is as it was, and the backup is still here.'}
			</span>
			{#if !b.restore_pending}
				<span class="pending-actions">
					<button class="btn btn-ink sm" type="button" onclick={tryAgain} disabled={busy}>{busy ? 'Checking…' : 'Try again'}</button>
					<button class="btn btn-line sm" type="button" onclick={() => api.cancelRestore().then(load)}>Don’t restore</button>
				</span>
			{/if}
		</div>
	{/if}
	{#if b?.restore_pending}
		<div class="pending">
			<Icon name="refresh" size={16} />
			{#if b.restore_full}
				{@const made = stamped(b.restore_full.created)}
				<span>
					Restart Wrennie to finish restoring the full backup{b.restore_full.station ? ` of ${b.restore_full.station}` : ''}{made ? `, made ${when(made)}` : ''}:
					{plural(b.restore_full.recordings ?? 0, 'recording')}. The recordings the station has now will be replaced by the backup’s; its
					detections and settings are kept as a backup of their own.
				</span>
			{:else}
				<span>Restart Wrennie to finish restoring {b.restore_pending}. What it replaces will be kept as a backup of its own.</span>
			{/if}
			<span class="pending-actions">
				{#if helper}<button class="btn btn-ink sm" type="button" onclick={restartWrennie}>Restart Wrennie now</button>{/if}
				<button class="btn btn-line sm" type="button" onclick={() => api.cancelRestore().then(load)}>Don’t restore</button>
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
						<span class="sub">{REASONS[item.reason] ?? item.reason} · {bytes(item.bytes)}{item.secrets ? ' · has passwords in it' : ''}</span>
					</span>
					<span class="actions">
						{#if confirming === item.name}
							<span class="ask">Put the station back as it was then?</span>
							<button class="btn btn-quiet sm" type="button" onclick={() => (confirming = null)}>Keep things as they are</button>
							<button class="btn btn-ink sm" type="button" onclick={() => restore(item.name)} disabled={busy}>
								{busy ? 'Checking…' : 'Restore'}
							</button>
						{:else}
							{#if item.name.endsWith('.tar.gz')}
								<a class="btn btn-quiet sm" href="/api/v2/backups/{encodeURIComponent(item.name)}" download><Icon name="download" size={14} />Download</a>
								<button class="btn btn-quiet sm" type="button" onclick={() => (confirming = item.name)}>Restore…</button>
							{:else}
								<span class="sub">Kept for an upgrade’s sake</span>
							{/if}
						{/if}
					</span>
				</li>
			{:else}
				<li class="none">No backups yet: the first one is made tonight, or now with the button above.</li>
			{/each}
		</ul>
	{/if}
</SettingGroup>

<SettingGroup
	title="Everything, with recordings"
	titleId="full-backup"
	lead="The backups above hold what the station has heard and how it is set up, not the recordings themselves. A full backup holds those too. It is made as it downloads, so it takes no room on the station, and it is an ordinary .tar that any computer can open."
>
	<div class="block row-actions">
		<a class="btn btn-ink" href="/api/v2/backups/full.tar" download><Icon name="download" size={16} />Download a full backup</a>
		{#if b}<span class="hint">About {bytes(b.full.bytes)}, with {plural(b.full.recordings, 'recording')}</span>{/if}
	</div>
</SettingGroup>

<SettingGroup title="Restore from a file" titleId="restore-file">
	{#snippet intro()}
		A backup you downloaded from here, or a full backup: from this station or another. It is checked as it arrives, and takes the station’s
		place when Wrennie next starts; until then nothing changes. (A backup made by {old} is brought in another way: see
		<a href="/station/settings/advanced#moving-title">Coming from {old}</a>.)
	{/snippet}
	<div class="block">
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
		hint="Handy when a backup is how you’d move to a new station. Left off, only the ones made before an update or a restore hold them (the list above says which), and you’d type them again after restoring another. Accounts’ passwords are never readable either way."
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
	lead="Remove every detection and recording, and begin a new history. The station keeps its settings, the people who can sign in, where alerts go, each bird’s photo and rules, the weather record and your notes."
>
	<div class="block stack">
	{#if removed}
		<p class="done" role="status">
			Done: {plural(removed.detections, 'detection')} and {plural(removed.recordings, 'recording')} were removed, and {bytes(removed.bytes)} given back.
			The station carries on listening, and what it hears now starts the new history.
		</p>
	{/if}
	{#if !over}
		<div class="row-actions">
			<button class="btn btn-danger" type="button" onclick={askStartOver}><Icon name="trash" size={16} />Start over…</button>
		</div>
	{:else}
		<div class="over">
			<p>
				<strong>This can’t be undone.</strong>
				{#if over.detections || over.recordings}
					It removes {plural(over.detections, 'detection')} from {plural(over.days, 'day')}, {plural(over.recordings, 'recording')} and
					{over.answers === 1 ? 'the one answer' : `the ${number(over.answers)} answers`} given in Review, and gives back about {bytes(over.bytes)}.
				{:else}
					There is nothing to remove yet: the station hasn’t counted a bird.
				{/if}
			</p>
			<p>
				{#if newest}
					The newest backup is from {when(newest.created_utc_ms)}.
				{:else}
					There is no backup yet.
				{/if}
				A backup made now could put the detections, answers and notes back later; a full backup could put the recordings back too.
			</p>
			<div class="row-actions">
				<button class="btn btn-line" type="button" onclick={backUp} disabled={!b || b.task.running}>
					<Icon name="storage" size={16} />{b?.task.running ? 'Backing up…' : 'Back up first'}
				</button>
				<a class="btn btn-line" href="/api/v2/backups/full.tar" download><Icon name="download" size={16} />Download a full backup first</a>
			</div>
			<label class="field confirm">
				<span class="label">Type “{over.confirm}” to go ahead</span>
				<input bind:value={typed} autocomplete="off" autocapitalize="off" spellcheck="false" />
			</label>
			<div class="row-actions">
				<button class="btn btn-quiet" type="button" onclick={() => (over = null)} disabled={busy}>Keep everything</button>
				<button class="btn btn-danger go" type="button" onclick={startOver} disabled={busy || typed.trim().toLowerCase() !== over.confirm}>
					{busy ? 'Removing…' : 'Remove everything heard'}
				</button>
			</div>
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
	.pending.wrong strong {
		font-weight: 650;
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
	.over strong {
		color: var(--danger);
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
