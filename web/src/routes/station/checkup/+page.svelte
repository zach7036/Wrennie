<script lang="ts">
	/**
	 * The check-up: each thing the station depends on, how it is doing in plain words, and what to do
	 * about it. What needs seeing to comes first; what one press can put right has a button.
	 */
	import { onDestroy, onMount, untrack } from 'svelte';
	import ConfirmDialog from '$components/ConfirmDialog.svelte';
	import Icon from '$components/Icon.svelte';
	import { api, ApiError, type CheckItem, type Checkup } from '$lib/api';
	import { auth } from '$lib/auth.svelte';
	import { connectivity } from '$lib/connectivity.svelte';
	import { time } from '$lib/format';
	import { station } from '$lib/station.svelte';

	let result = $state<Checkup | null>(null);
	let error = $state<string | null>(null);
	let checking = $state(false);
	/** The thing being put right, and what the station said about each one it was asked to. */
	let fixing = $state<string | null>(null);
	let said = $state<Record<string, { ok: boolean; text: string }>>({});
	let restartOpen = $state(false);
	let restartFor = $state<CheckItem | null>(null);
	let again: ReturnType<typeof setTimeout> | null = null;

	async function check() {
		checking = true;
		try {
			result = await api.checkup();
			error = null;
		} catch (e) {
			error = e instanceof ApiError ? e.message : 'The check-up couldn’t run because the station didn’t answer.';
		} finally {
			checking = false;
		}
	}
	onMount(check);
	onDestroy(() => again && clearTimeout(again));
	// Back from a restart: checked again, and nothing left of what was asked for before it.
	$effect(() => {
		if (!connectivity.back) return;
		untrack(() => {
			said = {};
			void check();
		});
	});

	async function fix(item: CheckItem) {
		if (!item.fix) return;
		fixing = item.key;
		try {
			const answer = await api.fix(item.fix.name);
			if (item.fix.name === 'restart-wrennie') connectivity.expect('wrennie');
			said = { ...said, [item.key]: { ok: true, text: answer.said } };
			// What was asked for happens within a few seconds: look again once it has.
			if (again) clearTimeout(again);
			if (item.fix.name !== 'restart-wrennie') again = setTimeout(check, 5000);
		} catch (e) {
			said = { ...said, [item.key]: { ok: false, text: e instanceof ApiError ? e.message : 'That didn’t work. Try again.' } };
		} finally {
			fixing = null;
			restartOpen = false;
		}
	}

	/** Restarting Wrennie takes the app away for a moment, so it asks first. */
	function press(item: CheckItem) {
		if (item.fix?.name === 'restart-wrennie') {
			restartFor = item;
			restartOpen = true;
		} else fix(item);
	}

	const GROUPS: { state: CheckItem['state']; title: string }[] = [
		{ state: 'problem', title: 'Needs attention' },
		{ state: 'look', title: 'Worth a look' },
		{ state: 'ok', title: 'Working' },
		{ state: 'off', title: 'Not in use' }
	];
	const groups = $derived(
		GROUPS.map((g) => ({ ...g, items: (result?.items ?? []).filter((i) => i.state === g.state) })).filter((g) => g.items.length)
	);
	const MARK: Record<CheckItem['state'], string> = { problem: '!', look: '!', ok: '', off: '–' };
</script>

<svelte:head><title>Check-up · Station · Wrennie</title></svelte:head>

<nav class="trail" aria-label="Breadcrumb">
	<a href="/station">Station</a>
	<Icon name="chevRight" size={14} />
	<span aria-current="page">Check-up</span>
</nav>

<header class="page-top">
	<div>
		<h1 class="headline" id="checkup-title">{result ? `${result.summary}.` : error ? 'The check-up couldn’t run.' : 'Checking…'}</h1>
		<p class="lede">
			{#if result}
				Checked at {time(result.checked_utc_ms, station.tz)}. If something needs attention, you’ll see what to do about it below.
			{:else if !error}
				Checking everything the station needs to work.
			{/if}
		</p>
	</div>
	<div class="page-tools">
		<button class="btn btn-line" type="button" onclick={check} disabled={checking}>
			<Icon name="refresh" size={16} />{checking ? 'Checking…' : 'Check again'}
		</button>
	</div>
</header>

{#if error}<p class="form-error" role="alert">{error}</p>{/if}

{#if !auth.can('admin')}
	<p class="card only">Only admins can run the check-up.</p>
{:else if !result && !error}
	<div class="skeleton" style="height: 360px; border-radius: 20px" aria-hidden="true"></div>
{:else if result}
	<div class="lay">
		<div class="groups">
			{#each groups as g (g.state)}
				<section class="card group" aria-labelledby="group-{g.state}">
					<h2 class="section-title" id="group-{g.state}">{g.title}</h2>
					<ul>
						{#each g.items as item (item.key)}
							<li class={item.state}>
								<span class="mark" aria-hidden="true">{#if item.state === 'ok'}<Icon name="check" size={14} weight={2.4} />{:else}{MARK[item.state]}{/if}</span>
								<div class="what">
									<h3>{item.title}</h3>
									<p>{item.text}</p>
									{#if said[item.key]}
										<p class="said" class:failed={!said[item.key].ok} role="status">{said[item.key].text}</p>
									{/if}
								</div>
								{#if item.fix || item.link}
									<span class="actions">
										{#if item.fix}
											<button class="btn btn-ink sm" type="button" onclick={() => press(item)} disabled={fixing !== null}>
												{fixing === item.key ? 'Working…' : item.fix.label}
											</button>
										{/if}
										{#if item.link}
											<a class="btn btn-quiet sm" href={item.link.href}>{item.link.label}<Icon name="arrowRight" size={14} /></a>
										{/if}
									</span>
								{/if}
							</li>
						{/each}
					</ul>
				</section>
			{/each}
		</div>

		<section class="card help" aria-labelledby="diagnostics">
			<h2 class="section-title" id="diagnostics">Asking someone for help?</h2>
			<p>
				A diagnostics file holds this check-up, the versions, what the computer is doing, the settings and the latest logs. It has no
				detections, recordings, passwords or tokens. The station’s name, note and location are left out, but its time zone is included. Its
				logs can name birds and your microphones.
			</p>
			<span class="actions">
				<a class="btn btn-line" href="/api/v2/diagnostics.zip" download><Icon name="download" size={16} />Download a diagnostics file</a>
				<a class="btn btn-quiet" href="/station/logs">Read the logs<Icon name="arrowRight" size={15} /></a>
			</span>
		</section>
	</div>
{/if}

<ConfirmDialog
	bind:open={restartOpen}
	title="Restart Wrennie?"
	action="Restart Wrennie"
	busy={fixing !== null}
	onconfirm={() => {
		if (restartFor) return fix(restartFor);
	}}
>
	<p>Wrennie stops for about half a minute, then starts listening again. You won’t lose any detections.</p>
</ConfirmDialog>

<style>
	/* The page opens with what the check-up found, said as a sentence. */
	.headline {
		font-size: clamp(30px, 3vw, 40px);
	}
	.lede {
		min-height: 1.5em;
	}
	.form-error {
		margin-bottom: 16px;
	}
	.only {
		padding: 22px 24px;
		color: var(--ink-2);
	}
	/* What was found, and beside it (under it, on a narrow screen) the way to ask someone for help. */
	.lay {
		display: grid;
		grid-template-columns: minmax(0, 1fr) 320px;
		align-items: start;
		gap: 20px;
	}
	.groups {
		display: grid;
		gap: 20px;
		min-width: 0;
	}
	.group {
		padding: 22px 24px;
	}
	ul {
		list-style: none;
		margin: 10px 0 0;
		padding: 0;
	}
	li {
		display: grid;
		grid-template-columns: 28px minmax(0, 1fr) auto;
		align-items: start;
		gap: 4px 14px;
		padding: 14px 0;
		border-top: 1px solid var(--line);
	}
	li:first-child {
		border-top: 0;
	}
	li:last-child {
		padding-bottom: 0;
	}
	.mark {
		display: grid;
		place-items: center;
		width: 28px;
		height: 28px;
		border-radius: 50%;
		font-size: 14px;
		font-weight: 700;
		line-height: 1;
	}
	.ok .mark {
		background: var(--moss-soft);
		color: var(--moss-ink);
	}
	.look .mark {
		background: var(--ember-soft);
		color: var(--ember);
	}
	.problem .mark {
		background: var(--danger-soft);
		color: var(--danger);
	}
	.off .mark {
		background: var(--sunken);
		color: var(--ink-3);
	}
	.what {
		display: flex;
		flex-direction: column;
		gap: 2px;
		min-width: 0;
	}
	h3 {
		font-size: 15px;
		font-weight: 650;
		line-height: 28px;
	}
	.what p {
		max-width: 72ch;
		font-size: 14px;
		line-height: 1.5;
		color: var(--ink-2);
	}
	.off h3 {
		color: var(--ink-2);
	}
	.what .said {
		margin-top: 4px;
		font-weight: 600;
		color: var(--moss-ink);
	}
	.what .said.failed {
		color: var(--danger);
	}
	.actions {
		display: flex;
		gap: 8px;
		flex-wrap: wrap;
		justify-content: flex-end;
	}
	.help {
		display: flex;
		flex-direction: column;
		gap: 12px;
		padding: 22px 24px;
	}
	.help p {
		font-size: 14px;
		line-height: 1.5;
		color: var(--ink-2);
	}
	.help .actions {
		justify-content: flex-start;
		margin-top: 4px;
	}
	@media (max-width: 1100px) {
		.lay {
			grid-template-columns: minmax(0, 1fr);
		}
	}
	@media (max-width: 640px) {
		.group,
		.help {
			padding: 18px;
		}
		li {
			grid-template-columns: 28px minmax(0, 1fr);
		}
		li .actions {
			grid-column: 2;
			justify-content: flex-start;
			margin-top: 6px;
		}
		/* A thumb's worth of button on a phone. */
		li .btn.sm {
			height: 44px;
		}
	}
</style>
