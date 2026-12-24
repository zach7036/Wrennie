<script lang="ts">
	/**
	 * Logs: what the station wrote down as it worked, newest first, to read, search and download.
	 * "Detailed logs" has it write down how it does things too, for chasing a problem.
	 */
	import { onDestroy, onMount } from 'svelte';
	import Icon from '$components/Icon.svelte';
	import { choices } from '$lib/address.svelte';
	import { api, ApiError, type LogLevel, type LogLine, type Logs } from '$lib/api';
	import { auth } from '$lib/auth.svelte';
	import { isoDay, shortDate, timeSeconds } from '$lib/format';
	import { settingsEditor } from '$lib/settings.svelte';
	import { station } from '$lib/station.svelte';

	type Show = 'all' | 'warning' | 'error';
	const SHOW: { value: Show; label: string }[] = [
		{ value: 'all', label: 'Everything' },
		{ value: 'warning', label: 'Warnings and errors' },
		{ value: 'error', label: 'Errors' }
	];
	const LIMIT = 500;

	let logs = $state<Logs | null>(null);
	let error = $state<string | null>(null);
	// Which lines, and what is being looked for, are kept in the page's address (lib/address.svelte.ts).
	const chosen = choices({ show: 'all' as Show, q: '' }, { show: ['all', 'warning', 'error'] });
	const show = $derived(chosen.value.show);
	const q = $derived(chosen.value.q);
	let loading = $state(false);
	let live = $state(false);
	let saving = $state(false);
	let typing: ReturnType<typeof setTimeout> | null = null;
	let ticking: ReturnType<typeof setInterval> | null = null;

	const tz = $derived(station.tz);
	const detailed = $derived(settingsEditor.current?.detailed_logs ?? logs?.detailed ?? false);

	async function load() {
		loading = true;
		try {
			const level: LogLevel = show === 'all' ? (detailed ? 'debug' : 'info') : show;
			logs = await api.logs({ level, q: q.trim(), limit: LIMIT });
			error = null;
		} catch (e) {
			error = e instanceof ApiError ? e.message : 'The logs couldn’t be read: the station didn’t answer.';
		} finally {
			loading = false;
		}
	}

	onMount(() => {
		if (!auth.can('admin')) return;
		load();
		settingsEditor.load(true).catch(() => {});
	});
	onDestroy(() => {
		if (typing) clearTimeout(typing);
		if (ticking) clearInterval(ticking);
	});

	function choose(value: Show) {
		chosen.set({ show: value });
		load();
	}
	/** Searching waits for a pause in the typing. */
	function typed() {
		if (typing) clearTimeout(typing);
		typing = setTimeout(load, 250);
	}
	function follow(on: boolean) {
		live = on;
		if (ticking) clearInterval(ticking);
		ticking = on ? setInterval(load, 4000) : null;
		if (on) load();
	}
	async function setDetailed(on: boolean) {
		saving = true;
		await settingsEditor.save((d) => (d.detailed_logs = on));
		saving = false;
		await load();
	}

	// Newest first: what just happened is what someone opening this page is after.
	const lines = $derived([...(logs?.lines ?? [])].reverse());
	const today = $derived(isoDay(Date.now(), tz));
	function when(line: LogLine): string {
		const day = isoDay(line.utc_ms, tz);
		return `${day === today ? '' : `${shortDate(day)} `}${timeSeconds(line.utc_ms, tz)}`;
	}
	const LEVEL: Record<string, string> = { warning: 'Warning', error: 'Error', critical: 'Error' };
	/** The part of Wrennie that wrote a line, without the prefix they all share. */
	const part = (name: string) => name.replace(/^wrennie\./, '');
</script>

<svelte:head><title>Logs · Station · Wrennie</title></svelte:head>

<nav class="trail" aria-label="Breadcrumb">
	<a href="/station">Station</a>
	<Icon name="chevRight" size={14} />
	<span aria-current="page">Logs</span>
</nav>

<header class="page-top">
	<div>
		<h1 class="page-title" id="logs-title">Logs</h1>
		<p class="lede">What the station wrote down as it worked, newest first. Passwords in stream addresses are never written.</p>
	</div>
	{#if auth.can('admin')}
		<div class="page-tools">
			<a class="btn btn-line" href="/api/v2/logs.txt" download><Icon name="download" size={16} />Download</a>
		</div>
	{/if}
</header>

{#if error}<p class="form-error" role="alert">{error}</p>{/if}

{#if !auth.can('admin')}
	<p class="card only">Only the station’s admins can read its logs.</p>
{:else}
	<div class="filters">
		<div class="seg" role="group" aria-label="Which lines to show">
			{#each SHOW as s (s.value)}
				<button type="button" class:on={show === s.value} aria-pressed={show === s.value} onclick={() => choose(s.value)}>{s.label}</button>
			{/each}
		</div>
		<label class="find">
			<Icon name="search" size={16} />
			<input
				type="search"
				value={q}
				oninput={(e) => {
					chosen.set({ q: e.currentTarget.value }, { soon: true });
					typed();
				}}
				placeholder="Find in the logs" aria-label="Find in the logs" maxlength="80" />
		</label>
		<span class="filter-actions">
			<button class="btn btn-quiet sm" type="button" aria-pressed={live} class:on={live} onclick={() => follow(!live)}>
				<span class="pulse" class:off={!live}></span>{live ? 'Following' : 'Follow'}
			</button>
			<button class="btn btn-line sm" type="button" onclick={load} disabled={loading}><Icon name="refresh" size={15} />Refresh</button>
		</span>
	</div>

	<section class="card lines-card" aria-labelledby="logs-title">
		{#if !logs}
			<div class="skeleton" style="height: 320px; border-radius: 14px" aria-hidden="true"></div>
		{:else if !lines.length}
			<p class="none">
				{q.trim() ? `No line has “${q.trim()}” in it.` : show === 'all' ? 'Nothing has been written since Wrennie started.' : 'None since Wrennie started: nothing has gone wrong.'}
			</p>
		{:else}
			<table class="lines">
				<caption class="visually-hidden">Log lines, newest first</caption>
				<thead class="visually-hidden">
					<tr><th scope="col">When</th><th scope="col">What was written</th></tr>
				</thead>
				<tbody>
					{#each lines as line (line.id)}
						<tr class={line.level}>
							<td class="when code">{when(line)}</td>
							<td class="text code">
								{#if LEVEL[line.level]}<span class="level">{LEVEL[line.level]}</span>{/if}{line.text}
								<span class="from">{part(line.name)}</span>
							</td>
						</tr>
					{/each}
				</tbody>
			</table>
			<p class="foot">
				{lines.length >= LIMIT ? `The latest ${LIMIT} lines` : 'Every line'} since Wrennie last started{logs.kept ? '. The download has the ones from before as well.' : '.'}
			</p>
		{/if}
	</section>

	<section class="card settings-card" aria-labelledby="detailed">
		<h2 id="detailed">Detailed logs</h2>
		<label class="switch-row">
			<span class="text">
				<span class="title">Write down how the station does things, too</span>
				<span class="hint">
					For chasing a problem: every step of listening, fetching and sending is written. It makes for a lot of lines, so turn it off again
					afterwards.
				</span>
			</span>
			<input
				class="switch"
				type="checkbox"
				checked={detailed}
				disabled={!settingsEditor.current || saving}
				onchange={(e) => setDetailed((e.target as HTMLInputElement).checked)}
				aria-label="Detailed logs"
			/>
		</label>
		{#if settingsEditor.error}<p class="form-error" role="alert">{settingsEditor.error}</p>{/if}
	</section>
{/if}

<style>
	.form-error {
		margin-bottom: 16px;
	}
	.only {
		padding: 22px 24px;
		color: var(--ink-2);
	}
	.filters {
		display: flex;
		align-items: center;
		gap: 10px 14px;
		flex-wrap: wrap;
		margin-bottom: 16px;
	}
	.find {
		display: flex;
		align-items: center;
		gap: 9px;
		flex: 1 1 220px;
		min-width: 0;
		max-width: 420px;
		height: 44px;
		padding: 0 16px 0 14px;
		border: 1px solid var(--line-2);
		border-radius: 999px;
		background: var(--surface);
		color: var(--ink-3);
	}
	.find:focus-within {
		outline: 2px solid var(--moss);
		outline-offset: 1px;
		border-color: transparent;
	}
	.find input {
		flex: 1;
		min-width: 0;
		border: 0;
		outline: 0;
		background: transparent;
		color: var(--ink);
		font: inherit;
		font-size: 15px;
	}
	.filter-actions {
		display: flex;
		gap: 8px;
		margin-left: auto;
	}
	.btn.on {
		background: var(--moss-soft);
		color: var(--moss-ink);
	}
	.filter-actions .pulse {
		width: 7px;
		height: 7px;
	}
	.lines-card {
		margin-bottom: 20px;
		padding: 10px 22px 16px;
	}
	/* The one place the app uses the monospaced face: these lines are what a program wrote. */
	.lines {
		width: 100%;
		border-collapse: collapse;
		font-size: 12.5px;
		line-height: 1.6;
	}
	.lines td {
		padding: 9px 0;
		border-top: 1px solid var(--line);
		vertical-align: top;
		text-align: left;
	}
	.lines tbody tr:first-child td {
		border-top: 0;
	}
	.lines .when {
		width: 1%;
		padding-right: 18px;
		color: var(--ink-3);
		white-space: nowrap;
	}
	.text {
		overflow-wrap: anywhere;
		color: var(--ink);
	}
	.debug .text {
		color: var(--ink-2);
	}
	.level {
		margin-right: 8px;
		padding: 2px 9px;
		border-radius: 999px;
		background: var(--ember-soft);
		color: var(--ember);
		font-family: var(--sans);
		font-size: 12px;
		font-weight: 600;
		white-space: nowrap;
	}
	.error .level,
	.critical .level {
		background: var(--danger-soft);
		color: var(--danger);
	}
	.from {
		margin-left: 8px;
		color: var(--ink-3);
		white-space: nowrap;
	}
	.none,
	.foot {
		padding: 14px 0 4px;
		font-size: 13.5px;
		color: var(--ink-3);
	}
	.foot {
		border-top: 1px solid var(--line);
	}
	@media (max-width: 640px) {
		.find {
			max-width: none;
		}
		.filter-actions {
			margin-left: 0;
		}
		/* A thumb's worth of button on a phone. */
		.filters .btn.sm,
		.filters .seg button {
			height: 44px;
		}
		.lines tr,
		.lines td {
			display: block;
		}
		.lines .when {
			width: auto;
			padding: 9px 0 0;
		}
		.lines .text {
			padding-top: 0;
			border-top: 0;
		}
		.lines tbody tr:first-child .when {
			border-top: 0;
		}
		.lines-card {
			padding: 6px 16px 12px;
		}
	}
</style>
