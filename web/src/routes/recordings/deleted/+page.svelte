<script lang="ts">
	/**
	 * Recently deleted: detections (with their recordings), and recordings deleted on their own,
	 * that can still be put back.
	 */
	import { onMount } from 'svelte';
	import BirdArt from '$components/BirdArt.svelte';
	import ConfirmDialog from '$components/ConfirmDialog.svelte';
	import Icon from '$components/Icon.svelte';
	import { api, ApiError, type DeletedDetection, type DeletedRecordings } from '$lib/api';
	import { auth } from '$lib/auth.svelte';
	import { ago, bytes, number, plural, shortDate, time } from '$lib/format';
	import { station } from '$lib/station.svelte';

	let items = $state<DeletedDetection[]>([]);
	let next = $state<string | null>(null);
	let alone = $state<DeletedRecordings[]>([]);
	let total = $state<{ detections: number; recordings: number; bytes: number } | null>(null);
	let keepDays = $state(30);
	let loading = $state(true);
	let busy = $state(false);
	let message = $state<{ ok: boolean; text: string } | null>(null);
	// Removing for good asks first: what goes, and the work to do on a yes.
	let asking = $state<{ title: string; action: string; what: string; work: () => Promise<string> } | null>(null);
	let askOpen = $state(false);

	const tz = $derived(station.tz);

	async function load(before?: string) {
		try {
			const answer = await api.deleted(before);
			items = before ? [...items, ...answer.items] : answer.items;
			next = answer.next;
			alone = answer.recordings;
			total = answer.total;
			keepDays = answer.days;
		} catch (e) {
			message = { ok: false, text: e instanceof ApiError ? e.message : 'The list couldn’t be loaded.' };
		} finally {
			loading = false;
		}
	}
	onMount(() => load());

	// Detections deleted together are shown together, and come back together.
	const groups = $derived.by(() => {
		const out: { at: number; by: string | null; items: DeletedDetection[] }[] = [];
		for (const d of items) {
			const last = out[out.length - 1];
			if (last?.at === d.deleted_utc_ms) last.items.push(d);
			else out.push({ at: d.deleted_utc_ms, by: d.deleted_by, items: [d] });
		}
		return out;
	});

	async function act(work: () => Promise<string>) {
		busy = true;
		message = null;
		try {
			const text = await work();
			await load();
			message = { ok: true, text };
		} catch (e) {
			message = { ok: false, text: e instanceof ApiError ? e.message : 'That didn’t work. Try again.' };
		} finally {
			busy = false;
			askOpen = false;
		}
	}

	const restore = (ids: number[]) =>
		act(async () => {
			const done = await api.restoreDeleted({ ids });
			return `${plural(done.restored, 'detection')} restored, with ${done.restored === 1 ? 'its recording and answers' : 'their recordings and answers'}.`;
		});

	const restoreGroup = (at: number) =>
		act(async () => {
			const done = await api.restoreDeleted({ deleted_utc_ms: at });
			return `${plural(done.restored, 'detection')} restored.`;
		});

	function ask(title: string, action: string, what: string, work: () => Promise<string>) {
		asking = { title, action, what, work };
		askOpen = true;
	}

	/** Files the disk wouldn't let go of: they are out of every list, and still take their space. */
	const stuck = (n: number) =>
		n ? ` ${n === 1 ? 'One recording file' : `${number(n)} recording files`} couldn’t be removed from the disk, so ${n === 1 ? 'it still uses' : 'they still use'} space. Wrennie will try again tonight.` : '';

	function purge(what: { ids: number[] } | { everything: true }, count: number) {
		const everything = 'everything' in what;
		ask(
			everything ? 'Remove everything here for good?' : `Remove ${count === 1 ? 'this detection' : `these ${number(count)} detections`} for good?`,
			everything ? 'Remove all for good' : 'Remove for good',
			everything
				? 'This permanently removes every detection and recording on this page and frees up the space they use. This can’t be undone.'
				: `This permanently removes ${count === 1 ? 'it, along with its recording, answers and notes' : 'them, along with their recordings, answers and notes'}. This can’t be undone.`,
			async () => {
				const done = await api.purgeDeleted(what);
				const parts = [done.removed ? plural(done.removed, 'detection') : '', done.recordings ? plural(done.recordings, 'recording') : ''].filter(Boolean);
				return `${parts.join(' and ') || 'Nothing'} removed for good${done.freed_bytes ? `, freeing ${bytes(done.freed_bytes)}` : ''}.${stuck(done.stuck)}`;
			}
		);
	}

	// Recordings deleted on their own: their detections are still there, so only the sound comes back.
	const restoreAlone = (r: DeletedRecordings) =>
		act(async () => {
			const done = await api.restoreRecordings({ deleted_utc_ms: r.deleted_utc_ms, species_id: r.species_id });
			return done.restored
				? `${plural(done.restored, 'recording')} of the ${r.common_name} restored.`
				: `The ${r.common_name}’s detections have since been deleted too. Restore the detections, and their recordings come back with them.`;
		});

	function purgeAlone(r: DeletedRecordings) {
		ask(
			`Remove ${r.recordings === 1 ? 'this recording' : `these ${number(r.recordings)} recordings`} of the ${r.common_name} for good?`,
			'Remove for good',
			`${r.recordings === 1 ? 'Its detection stays and still counts' : 'Their detections stay and still count'}, but there will be nothing to play. This can’t be undone.`,
			async () => {
				const done = await api.purgeRecordings({ deleted_utc_ms: r.deleted_utc_ms, species_id: r.species_id });
				return `${plural(done.removed, 'recording')} removed for good${done.freed_bytes ? `, freeing ${bytes(done.freed_bytes)}` : ''}.${stuck(done.stuck)}`;
			}
		);
	}

	const waiting = $derived.by(() => {
		if (!total) return '';
		const parts = [total.detections ? plural(total.detections, 'detection') : '', total.recordings ? plural(total.recordings, 'recording') : ''].filter(Boolean);
		return parts.length ? `${parts.join(' and ')} waiting${total.bytes ? `, ${bytes(total.bytes)} in all` : ''}.` : '';
	});
	const since = (ms: number) => ago(Math.max(0, Math.round((Date.now() - ms) / 1000)));
	const left = (days: number) => (days === 0 ? 'goes today' : `${plural(days, 'day')} left`);
</script>

<svelte:head><title>Recently deleted · Recordings · Wrennie</title></svelte:head>

<nav class="trail" aria-label="Breadcrumb">
	<a href="/recordings">Recordings</a>
	<Icon name="chevRight" size={14} />
	<span aria-current="page">Recently deleted</span>
</nav>

<header class="page-top">
	<div>
		<h1 class="page-title">Recently deleted</h1>
		<p class="lede">
			Deleted detections and recordings are kept here for {keepDays} days in case you change your mind, and then removed for good. {waiting}
		</p>
	</div>
</header>

{#if !auth.can('admin')}
	<p class="card empty">Only admins can delete detections or restore them.</p>
{:else if loading}
	<div class="skeleton" style="height: 220px; border-radius: 20px" aria-hidden="true"></div>
{:else if !items.length && !alone.length}
	<section class="card empty">
		<h2 class="section-title">Nothing deleted</h2>
		<p>When you delete a detection or a recording, you can restore it from here until it’s removed for good.</p>
	</section>
{:else}
	{#if alone.length}
		<section class="group card" aria-labelledby="alone-title">
			<header class="group-head">
				<div>
					<h2 id="alone-title">Recordings deleted on their own</h2>
					<p>Their detections still count.</p>
				</div>
			</header>
			<ul>
				{#each alone as r (`${r.deleted_utc_ms}:${r.species_id}`)}
					<li>
						<BirdArt sci={r.sci_name} size={44} radius={12} />
						<span class="text">
							<span class="name">{plural(r.recordings, 'recording')} of the {r.common_name}</span>
							<span class="when">{bytes(r.bytes)} · deleted {since(r.deleted_utc_ms)}{r.deleted_by ? ` by ${r.deleted_by}` : ''} · {left(r.days_left)}</span>
						</span>
						<span class="ways">
							<button class="btn btn-line sm" type="button" disabled={busy} onclick={() => restoreAlone(r)}><Icon name="undo" size={14} />Restore</button>
							<button class="for-good" type="button" disabled={busy} onclick={() => purgeAlone(r)}>Remove for good</button>
						</span>
					</li>
				{/each}
			</ul>
		</section>
	{/if}
	{#each groups as g (g.at)}
		<section class="group card" aria-label="Deleted {since(g.at)}">
			<header class="group-head">
				<div>
					<h2>Deleted {since(g.at)}{g.by ? ` by ${g.by}` : ''}</h2>
					<p>{plural(g.items.length, 'detection')} · {left(g.items[0].days_left)}</p>
				</div>
				{#if g.items.length > 1}
					<button class="btn btn-line sm" type="button" disabled={busy} onclick={() => restoreGroup(g.at)}><Icon name="undo" size={14} />Restore all {number(g.items.length)}</button>
				{/if}
			</header>
			<ul>
				{#each g.items as d (d.id)}
					<li>
						<BirdArt sci={d.sci_name} size={44} radius={12} />
						<span class="text">
							<span class="name bird-name">{d.common_name}</span>
							<span class="when mono">{shortDate(d.local_date)} · {time(d.start_utc_ms, tz)}{d.clips ? '' : ' · no recording'}</span>
						</span>
						<span class="ways">
							<button class="btn btn-line sm" type="button" disabled={busy} onclick={() => restore([d.id])}><Icon name="undo" size={14} />Restore</button>
							<button class="for-good" type="button" disabled={busy} onclick={() => purge({ ids: [d.id] }, 1)}>Remove for good</button>
						</span>
					</li>
				{/each}
			</ul>
		</section>
	{/each}
	{#if next}<button class="btn btn-line further" type="button" onclick={() => load(next ?? undefined)}>Earlier deletions</button>{/if}

	<!-- Emptying the lot stands last, and apart from putting things back. -->
	<section class="away" aria-labelledby="away-title">
		<div>
			<h2 id="away-title">Remove everything here for good</h2>
			<p>This frees up the space now instead of after {keepDays} days. It can’t be undone.</p>
		</div>
		<button class="btn btn-danger" type="button" disabled={busy} onclick={() => purge({ everything: true }, total?.detections ?? items.length)}>
			<Icon name="trash" size={16} />Remove all for good
		</button>
	</section>
{/if}

<!-- What was just done comes to the reader, at the foot of the window: the list doesn't move. -->
{#if message}
	<div class="tray">
		<p class={message.ok ? 'done' : 'form-error'} role="status">
			<span>{message.text}</span>
			<button class="dismiss" type="button" onclick={() => (message = null)} aria-label="Dismiss"><Icon name="x" size={15} /></button>
		</p>
	</div>
{/if}

<ConfirmDialog bind:open={askOpen} title={asking?.title ?? ''} action={asking?.action ?? 'Remove for good'} danger {busy} onconfirm={() => (asking ? act(asking.work) : undefined)}>
	<p>{asking?.what}</p>
</ConfirmDialog>

<style>
	.trail :global(svg) {
		flex: none;
	}
	.empty {
		display: flex;
		flex-direction: column;
		gap: 8px;
		max-width: 720px;
		padding: 28px;
		font-size: 15px;
		line-height: 1.5;
		color: var(--ink-2);
	}
	.empty h2 {
		color: var(--ink);
	}

	/* What was deleted together: a card, a row to each. */
	.group {
		margin-bottom: 16px;
	}
	.group-head {
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: 10px 16px;
		flex-wrap: wrap;
		padding: 16px 20px 14px;
		border-bottom: 1px solid var(--line);
	}
	.group-head h2 {
		font-size: 16px;
		line-height: 1.3;
		letter-spacing: -0.01em;
	}
	.group-head p {
		margin-top: 2px;
		font-size: 13.5px;
		color: var(--ink-3);
	}
	ul {
		list-style: none;
		margin: 0;
		padding: 0;
	}
	li {
		display: flex;
		align-items: center;
		gap: 14px;
		min-height: 64px;
		padding: 10px 20px;
	}
	li + li {
		border-top: 1px solid var(--line);
	}
	.text {
		flex: 1;
		display: flex;
		flex-direction: column;
		gap: 2px;
		min-width: 0;
	}
	.name {
		font-size: 15px;
		font-weight: 600;
		line-height: 1.3;
		overflow-wrap: anywhere;
	}
	.name.bird-name {
		font-size: 18px;
		font-weight: 500;
		line-height: 1.2;
	}
	.when {
		font-size: 13px;
		color: var(--ink-3);
	}
	.ways {
		display: flex;
		align-items: center;
		gap: 6px 16px;
		flex-wrap: wrap;
		justify-content: flex-end;
	}
	.for-good {
		min-height: 36px;
		padding: 0;
		border: 0;
		background: none;
		font-size: 13.5px;
		font-weight: 600;
		color: var(--danger);
	}
	.for-good:hover:not(:disabled) {
		text-decoration: underline;
		text-underline-offset: 3px;
	}
	.further {
		display: flex;
		margin: 18px auto 0;
	}

	/* Emptying the lot: last on the page, on its own. */
	.away {
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: 12px 24px;
		flex-wrap: wrap;
		margin-top: 40px;
		padding-top: 20px;
		border-top: 1px solid var(--line);
	}
	.away h2 {
		font-size: 16px;
		line-height: 1.3;
		letter-spacing: -0.01em;
	}
	.away p {
		margin-top: 3px;
		max-width: 64ch;
		font-size: 14px;
		line-height: 1.5;
		color: var(--ink-3);
	}

	/* At the foot of the window, above the app's player (and on a phone above its tabs). */
	.tray {
		position: sticky;
		bottom: max(16px, calc(var(--player-room) + 4px));
		z-index: 5;
		margin-top: 16px;
	}
	.done,
	.tray .form-error {
		display: flex;
		align-items: center;
		gap: 10px;
		padding: 10px 12px 10px 18px;
		border-radius: var(--radius);
		box-shadow: var(--shadow-lg);
		font-size: 14.5px;
		font-weight: 500;
	}
	.done {
		background: var(--deep);
		color: var(--on-deep);
	}
	.tray span {
		flex: 1;
		overflow-wrap: anywhere;
	}
	.dismiss {
		display: grid;
		place-items: center;
		flex: none;
		width: 36px;
		height: 36px;
		border: 0;
		border-radius: 50%;
		background: none;
		color: inherit;
		opacity: 0.8;
	}
	.dismiss:hover {
		opacity: 1;
	}

	@media (max-width: 1023px) {
		.tray {
			bottom: calc(82px + env(safe-area-inset-bottom) + var(--player-room));
		}
	}
	@media (max-width: 640px) {
		.group-head {
			padding: 14px 16px 12px;
		}
		li {
			flex-wrap: wrap;
			gap: 8px 12px;
			padding: 12px 16px;
		}
		.text {
			flex-basis: calc(100% - 60px);
		}
		.ways {
			width: 100%;
			justify-content: flex-start;
			padding-left: 56px;
		}
		.ways .btn,
		.group-head .btn {
			height: 44px;
		}
		.for-good {
			min-height: 44px;
		}
	}
</style>
