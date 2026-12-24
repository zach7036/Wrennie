<script lang="ts">
	/**
	 * The whole screen while the station goes back to the old app, and what to do when it has.
	 *
	 * Going back stops Wrennie for a moment and hands the computer's plain address to the old app.
	 * The page used to jump to Wrennie's own address at once, which wasn't answering just then: a
	 * blank white screen, for as long as its owner cared to wait. This screen is drawn
	 * by the page already open, so it needs nothing from the station while it waits. It asks every
	 * couple of seconds how things stand, says so when it is done, and names both addresses from
	 * the first moment: the old app's, and Wrennie's own, which is the only way back to Wrennie.
	 */
	import { onDestroy, onMount, tick } from 'svelte';
	import Icon from './Icon.svelte';
	import { copyText } from '$lib/copy';

	let {
		old,
		port,
		onstay
	}: {
		/** The old app, by the name its owner knows. */
		old: string;
		/** The port Wrennie's own address ends in. */
		port: number | null;
		/** Stay in Wrennie, at an address that is still Wrennie's: the screen is put away. */
		onstay: () => void;
	} = $props();

	const SLOW_MS = 60_000; // by now it should be done: say what to do if it isn't
	const FORWARD_S = 12; // once it is done, how long before the old app's pages open by themselves

	const host = typeof location === 'undefined' ? '' : location.hostname;
	/** This page is open at the computer's plain address, which the old app takes back. */
	const plain = typeof location !== 'undefined' && location.protocol === 'http:' && (location.port === '' || location.port === '80');
	const theirs = `http://${host}/`;
	const ours = $derived(port ? `${host}:${port}` : null);
	const oursHref = $derived(ours ? `http://${ours}/station/settings/advanced#taking-over` : null);

	let stage = $state<'waiting' | 'done' | 'failed'>('waiting');
	let slow = $state(false);
	let why = $state('');
	let left = $state(FORWARD_S);
	let forwarding = $state(true);
	let copied = $state(false);
	let heading = $state<HTMLElement | null>(null);

	const started = Date.now();
	let timer: ReturnType<typeof setTimeout> | undefined;
	let counting: ReturnType<typeof setInterval> | undefined;
	let others = 0; // answers in a row, at this address, that weren't Wrennie's

	async function look() {
		let answer: 'wrennie' | 'other' | 'nothing' = 'nothing';
		let now: { switched?: boolean; under_way?: boolean; last?: { action?: string | null; ok?: boolean; message?: string; at_utc_ms?: number } | null } | null = null;
		try {
			const res = await fetch('/api/v2/switch', { cache: 'no-store', credentials: 'same-origin' });
			const json = (res.headers.get('content-type') ?? '').includes('json');
			const body = res.ok && json ? await res.json() : null;
			if (body && typeof body.switched === 'boolean') {
				now = body;
				answer = 'wrennie';
			} else answer = 'other'; // something answers here, and it isn't Wrennie: the old app has its address back
		} catch {
			// (Nothing answers for a moment while one stops and the other starts.)
		}
		others = answer === 'other' ? others + 1 : 0;
		if (answer === 'wrennie' && now && !now.under_way) {
			if (!now.switched) return finish();
			// Still in the old app's place, and no longer working on it: it didn't go back.
			if (now.last && now.last.ok === false && (now.last.at_utc_ms ?? 0) >= started - 5000) {
				why = (now.last.message ?? '').replaceAll("'", '’');
				stage = 'failed';
				tick().then(() => heading?.focus());
				return;
			}
		}
		if (others >= 2) return finish();
		slow = Date.now() - started > SLOW_MS;
		timer = setTimeout(look, 2000);
	}

	function finish() {
		stage = 'done';
		tick().then(() => heading?.focus());
		counting = setInterval(() => {
			if (!forwarding) return;
			left -= 1;
			if (left <= 0) {
				clearInterval(counting);
				location.href = theirs;
			}
		}, 1000);
	}

	function stay() {
		forwarding = false;
		clearInterval(counting);
		// At the plain address there is no Wrennie to stay in any more: its own address is the place.
		if (plain && oursHref) location.href = oursHref;
		else onstay();
	}

	async function copy() {
		if (!ours) return;
		copied = await copyText(`http://${ours}`);
		if (copied) setTimeout(() => (copied = false), 2500);
	}

	onMount(() => {
		heading?.focus();
		timer = setTimeout(look, 1500);
	});
	onDestroy(() => {
		clearTimeout(timer);
		clearInterval(counting);
	});
</script>

<div class="cover" role="dialog" aria-modal="true" aria-labelledby="going-title">
	<div class="box">
		{#if stage === 'waiting'}
			<span class="ring" aria-hidden="true"></span>
			<h2 id="going-title" tabindex="-1" bind:this={heading}>Going back to {old}…</h2>
			<p class="lead" role="status">
				Its services are starting again as they were. This usually takes under a minute, and this page changes by itself when it’s done.
			</p>
			{#if slow}
				<p class="slow" role="status">
					This is taking longer than usual. It may well be done: open one of the two addresses below to see.
				</p>
			{/if}
		{:else if stage === 'done'}
			<span class="tick" aria-hidden="true"><Icon name="check" size={26} /></span>
			<h2 id="going-title" tabindex="-1" bind:this={heading}>{old} is back</h2>
			<p class="lead" role="status">
				It has the microphone again and runs as it did. Wrennie carries on beside it, and keeps everything it has heard.
				{#if forwarding}<span class="count">Opening {old} in {left} second{left === 1 ? '' : 's'}…</span>{/if}
			</p>
		{:else}
			<span class="tick bad" aria-hidden="true"><Icon name="alert" size={24} /></span>
			<h2 id="going-title" tabindex="-1" bind:this={heading}>Going back didn’t work</h2>
			<p class="lead" role="alert">{why || 'The station didn’t say why.'} Wrennie still runs the station, as before.</p>
		{/if}

		{#if stage !== 'failed'}
			<dl class="where">
				<div>
					<dt>{old}</dt>
					<dd><a href={theirs}>{host}</a></dd>
				</div>
				{#if ours}
					<div class="ours">
						<dt>Wrennie, from now on</dt>
						<dd>
							<a href={oursHref}>{ours}</a>
							<button class="btn btn-quiet sm" type="button" onclick={copy}><Icon name={copied ? 'check' : 'share'} size={14} />{copied ? 'Copied' : 'Copy'}</button>
						</dd>
					</div>
				{/if}
			</dl>
			{#if ours}
				<p class="keep">
					<strong>To come back to Wrennie, open {ours}.</strong> It’s worth a bookmark. Switching over again is in Wrennie’s Settings, under
					Advanced.
				</p>
			{/if}
		{/if}

		<div class="acts">
			{#if stage === 'failed'}
				<button class="btn btn-ink" type="button" onclick={onstay}>Back to Settings</button>
			{:else}
				<a class="btn {stage === 'done' ? 'btn-ink' : 'btn-line'}" href={theirs}>Open {old}</a>
				{#if stage === 'done'}
					<button class="btn btn-line" type="button" onclick={stay}>Stay in Wrennie</button>
				{:else if oursHref}
					<a class="btn btn-line" href={oursHref}>Open Wrennie</a>
				{/if}
			{/if}
		</div>
	</div>
</div>

<style>
	.cover {
		position: fixed;
		inset: 0;
		z-index: 200;
		display: grid;
		place-items: center;
		padding: 20px;
		overflow-y: auto;
		background: var(--paper); /* (the page's own ground: nothing of the page under it shows through) */
	}
	.box {
		width: min(560px, 100%);
		display: flex;
		flex-direction: column;
		align-items: center;
		gap: 14px;
		text-align: center;
	}
	h2 {
		font-size: 26px;
		line-height: 1.2;
		outline: none;
	}
	.lead {
		max-width: 48ch;
		font-size: 15px;
		line-height: 1.5;
		color: var(--ink-2);
	}
	.count {
		display: block;
		margin-top: 6px;
		font-weight: 600;
		color: var(--ink);
	}
	.slow {
		max-width: 48ch;
		padding: 10px 14px;
		border-radius: var(--radius-sm);
		background: var(--sunken);
		font-size: 14px;
		line-height: 1.45;
		color: var(--ink);
	}
	.ring {
		width: 44px;
		height: 44px;
		border-radius: 50%;
		border: 4px solid var(--line);
		border-top-color: var(--moss);
		animation: turn 1s linear infinite;
	}
	@keyframes turn {
		to {
			transform: rotate(360deg);
		}
	}
	@media (prefers-reduced-motion: reduce) {
		.ring {
			animation: none;
		}
	}
	.tick {
		display: grid;
		place-items: center;
		width: 48px;
		height: 48px;
		border-radius: 50%;
		background: var(--moss-soft);
		color: var(--moss-ink);
	}
	.tick.bad {
		background: var(--sunken);
		color: var(--ink);
	}
	.where {
		align-self: stretch;
		margin: 4px 0 0;
		display: flex;
		flex-direction: column;
		border: 1px solid var(--line);
		border-radius: var(--radius);
		background: var(--surface);
		text-align: left;
	}
	.where > div {
		display: flex;
		align-items: center;
		justify-content: space-between;
		flex-wrap: wrap;
		gap: 4px 16px;
		padding: 12px 16px;
	}
	.where > div + div {
		border-top: 1px solid var(--line);
	}
	.where dt {
		font-size: 13px;
		color: var(--ink-3);
	}
	.where dd {
		margin: 0;
		display: flex;
		align-items: center;
		gap: 8px;
		font-size: 16px;
		font-weight: 600;
		font-variant-numeric: tabular-nums;
	}
	.where a {
		color: var(--moss-ink);
		overflow-wrap: anywhere;
	}
	.keep {
		max-width: 52ch;
		font-size: 14px;
		line-height: 1.5;
		color: var(--ink-2);
	}
	.keep strong {
		color: var(--ink);
	}
	.acts {
		display: flex;
		flex-wrap: wrap;
		justify-content: center;
		gap: 10px;
		margin-top: 4px;
	}
</style>
