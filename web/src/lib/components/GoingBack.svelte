<script lang="ts">
	/**
	 * The whole screen while the station goes back to the old app, and where to go when it has.
	 *
	 * Going back stops Wrennie for a moment and hands the computer's plain address to the old app.
	 * This screen is drawn by the page already open, so it needs nothing from the station while it
	 * waits: it asks every couple of seconds how things stand. Nothing opens by itself: when both
	 * apps answer it says so, with a button for each, and its owner picks. (It used to go to the old
	 * app at once, or after a countdown: gone before they had read how to come back to Wrennie.)
	 *
	 * The one thing to remember is said the short way from the first moment: Wrennie is at the same
	 * address with its port added to the end.
	 */
	import { onDestroy, onMount, tick } from 'svelte';
	import Icon from './Icon.svelte';
	import { addresses } from '$lib/addresses';

	let {
		old,
		port,
		home,
		onstay
	}: {
		/** The old app, by the name its owner knows. */
		old: string;
		/** The port Wrennie's own address ends in. */
		port: number | null;
		/** The computer's own name on the home network, like birdnetpi.local. */
		home: string | null;
		/** Stay in Wrennie, at an address that is still Wrennie's: the screen is put away. */
		onstay: () => void;
	} = $props();

	// (It took about two minutes on its owner's Pi 5, 2026-12-26.)
	const SLOW_MS = 4 * 60_000; // by now it should be done: say what to do if it isn't

	const at = $derived(addresses(port, home));
	const oursHref = $derived(at.ours ? `http://${at.ours}/station/settings/advanced#taking-over` : null);

	let stage = $state<'waiting' | 'done' | 'failed'>('waiting');
	let slow = $state(false);
	let why = $state('');
	let given = $state(false); // this very address is the old app's now
	let heading = $state<HTMLElement | null>(null);
	const theirs = $derived(given ? `${location.origin}/` : at.old);

	const started = Date.now();
	let timer: ReturnType<typeof setTimeout> | undefined;
	let others = 0; // answers in a row, at this address, that were the old app's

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
			} else if (!json && res.status < 500) answer = 'other'; // a page that isn't Wrennie's: the old app has its address back
			// (An error in the 500s is nobody's page: what passes this address on (Tailscale, a proxy)
			// says so while Wrennie restarts, and the old app's server while its pages aren't ready.)
		} catch {
			// (Nothing answers for a moment while one stops and the other starts.)
		}
		others = answer === 'other' ? others + 1 : 0;
		if (answer === 'wrennie' && now && !now.under_way) {
			if (!now.switched) return finish(false);
			// Still in the old app's place, and no longer working on it: it didn't go back.
			if (now.last && now.last.ok === false && (now.last.at_utc_ms ?? 0) >= started - 5000) {
				why = (now.last.message ?? '').replaceAll("'", '’');
				stage = 'failed';
				tick().then(() => heading?.focus());
				return;
			}
		}
		if (others >= 2 && (await wrennieAnswers())) return finish(true);
		slow = Date.now() - started > SLOW_MS;
		timer = setTimeout(look, 2000);
	}

	/** Whether Wrennie is up again at its own address, asked from the old app's: it starts last, and a
	 * button that led to it before then would open an error page. (All that can be told from here is
	 * whether anything answers; and an https page may not ask at all.) */
	async function wrennieAnswers(): Promise<boolean> {
		if (!at.ours || location.protocol === 'https:') return true;
		try {
			await fetch(`http://${at.ours}/api/v2/health`, { mode: 'no-cors', cache: 'no-store' });
			return true;
		} catch {
			return false;
		}
	}

	/** Both apps answer. ``taken``: the old one does at this very address. */
	function finish(taken: boolean) {
		given = taken;
		stage = 'done';
		tick().then(() => heading?.focus());
	}

	onMount(() => {
		heading?.focus();
		timer = setTimeout(look, 1500);
	});
	onDestroy(() => clearTimeout(timer));
</script>

<div class="cover" role="dialog" aria-modal="true" aria-labelledby="going-title">
	<div class="box">
		{#if stage === 'waiting'}
			<span class="ring" aria-hidden="true"></span>
			<h2 id="going-title" tabindex="-1" bind:this={heading}>Going back to {old}…</h2>
			<p class="lead" role="status">
				{#if slow}
					This is taking longer than usual. It may already be done, so try opening {old}.
				{:else}
					This usually takes a minute or two. Keep this page open, and it will tell you when it’s ready.
				{/if}
			</p>
		{:else if stage === 'done'}
			<span class="tick" aria-hidden="true"><Icon name="check" size={26} /></span>
			<h2 id="going-title" tabindex="-1" bind:this={heading}>{old} is back</h2>
			<p class="lead" role="status">It’s running your station again. Which one would you like to open?</p>
		{:else}
			<span class="tick bad" aria-hidden="true"><Icon name="alert" size={24} /></span>
			<h2 id="going-title" tabindex="-1" bind:this={heading}>Going back didn’t work</h2>
			<p class="lead" role="alert">{why || 'The station didn’t say why.'} Wrennie still runs the station, as before.</p>
			<button class="btn btn-ink lg" type="button" onclick={onstay}>Back to Settings</button>
		{/if}

		{#if stage === 'done' || (stage === 'waiting' && slow)}
			<div class="acts">
				<!-- (Loaded afresh: at the plain address the app would take it for a page of its own.) -->
				<a class="btn btn-ink lg" href={theirs} data-sveltekit-reload>Open {old}</a>
				{#if given && oursHref}
					<a class="btn btn-moss lg" href={oursHref}>Open Wrennie</a>
				{:else if stage === 'done'}
					<button class="btn btn-moss lg" type="button" onclick={onstay}>Open Wrennie</button>
				{/if}
			</div>
		{/if}

		{#if stage !== 'failed' && at.ours}
			<section class="back" aria-labelledby="back-title">
				<h3 id="back-title">How to get back to Wrennie</h3>
				<p>Just add <strong>:{port}</strong> to the end of the web address:</p>
				<p class="address">{at.host}<strong>:{port}</strong></p>
				{#if !at.direct}<p class="where">This address works on your home network.</p>{/if}
			</section>
		{/if}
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
		font-size: 28px;
		line-height: 1.2;
		outline: none;
	}
	.lead {
		max-width: 46ch;
		font-size: 16px;
		line-height: 1.5;
		color: var(--ink-2);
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
	/* The two ways on: as wide as the box, so there is no missing them. */
	.acts {
		align-self: stretch;
		display: flex;
		flex-wrap: wrap;
		gap: 12px;
		margin-top: 6px;
	}
	.acts .btn {
		flex: 1 1 220px;
		white-space: normal;
	}
	/* The one thing to remember. */
	.back {
		align-self: stretch;
		margin-top: 10px;
		padding: 18px 20px;
		border: 1px solid var(--line);
		border-radius: var(--radius);
		background: var(--surface);
		display: flex;
		flex-direction: column;
		align-items: center;
		gap: 6px;
	}
	.back h3 {
		font-size: 17px;
		line-height: 1.3;
	}
	.back p {
		font-size: 15px;
		line-height: 1.5;
		color: var(--ink-2);
	}
	.back p strong {
		color: var(--ink);
	}
	.back .address {
		margin-top: 4px;
		font-size: 22px;
		font-weight: 600;
		line-height: 1.4;
		overflow-wrap: anywhere;
		color: var(--ink);
	}
	.back .address strong {
		margin-left: 2px;
		padding: 2px 7px;
		border-radius: 8px;
		background: var(--moss-soft);
		color: var(--moss-ink);
	}
	.back .where {
		font-size: 14px;
	}
</style>
