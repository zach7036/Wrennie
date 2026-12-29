<script lang="ts">
	/**
	 * A station that has moved: what came over from the app that ran it before, and what didn't.
	 * Installing Wrennie on a computer with BirdNET-Pi moves the station in the one go, and its
	 * settings come over by themselves as its owner makes an account. So nothing here asks for
	 * anything: it says where things stand. What came is ticked off, with the numbers; what
	 * couldn't come says why, and where it is set here.
	 *
	 * (A station that took over later, from Settings, hasn't had its settings brought over: it is
	 * offered here, once.)
	 */
	import { onMount } from 'svelte';
	import Icon from './Icon.svelte';
	import { api, ApiError, type MovedSetting, type MovedState } from '$lib/api';
	import { bytes, number, plural } from '$lib/format';

	let {
		showing = $bindable(false),
		answer = $bindable('waiting'),
		level = 3
	}: {
		/** The station has moved, so there is something to say here. */
		showing?: boolean;
		/** Whether the station has said if it moved: 'waiting' at first, 'late' when it didn't answer (it is asked again). */
		answer?: 'waiting' | 'late' | 'here';
		/** The heading level of the parts. */
		level?: 2 | 3 | 4;
	} = $props();

	let came = $state<MovedState | null>(null);
	let busy = $state(false);
	let error = $state<string | null>(null);
	let timer: ReturnType<typeof setTimeout> | undefined;
	let left = false;

	async function look() {
		try {
			came = await api.moved();
			showing = came.moved;
			answer = 'here';
		} catch {
			if (!came) answer = 'late';
		}
		if (left) return;
		clearTimeout(timer);
		if (!came || (came.moved && came.bringing)) timer = setTimeout(look, 4000); // (its history is still coming in)
	}
	onMount(() => {
		look();
		return () => {
			left = true;
			clearTimeout(timer);
		};
	});

	async function settle() {
		busy = true;
		error = null;
		try {
			came = await api.settleMoved();
		} catch (e) {
			error = e instanceof ApiError ? e.message : 'The station didn’t answer. Try again in a moment.';
		} finally {
			busy = false;
		}
	}

	const heading = $derived(`h${level}`);
	const old = $derived(came?.name ?? 'BirdNET-Pi');
	const h = $derived(came?.history ?? null);
	const settled = $derived(came?.settled ?? null);
	const list = (names: string[]) => (names.length > 1 ? `${names.slice(0, -1).join(', ')} and ${names[names.length - 1]}` : (names[0] ?? ''));
	/** A day as it is said in a sentence: 2 March 2026. */
	const day = (iso: string) => {
		const [y, m, d] = iso.split('-').map(Number);
		return new Date(Date.UTC(y, m - 1, d)).toLocaleDateString(undefined, { timeZone: 'UTC', year: 'numeric', month: 'long', day: 'numeric' });
	};
	/** What came with the detections, where there was any of it. */
	const withThem = $derived.by(() => {
		if (!h) return '';
		const parts = [
			h.reviews ? plural(h.reviews, 'answer you gave', 'answers you gave') : '',
			h.favorites ? plural(h.favorites, 'favorite') : '',
			h.notes ? plural(h.notes, 'note') : '',
			h.pinned ? plural(h.pinned, 'recording you protected', 'recordings you protected') : '',
			h.weather_hours ? `${plural(h.weather_hours, 'hour')} of weather records` : ''
		].filter(Boolean);
		return parts.length ? `, with ${list(parts)}` : '';
	});
	const birdnet = $derived(came?.model === 'birdnet-3.0');

	/** The settings that are as they were, under the page of Settings each is on. */
	const groups = $derived.by(() => {
		const out: { name: string; items: MovedSetting[] }[] = [];
		for (const p of settled?.brought ?? []) {
			const g = out.find((x) => x.name === p.group);
			if (g) g.items.push(p);
			else out.push({ name: p.group, items: [p] });
		}
		return out;
	});
	// What didn't come: what couldn't be read or set, then what Wrennie has no like-for-like place for.
	const missed = $derived([...(settled?.failed ?? []).map((p) => ({ ...p, why: p.why })), ...(settled?.left ?? []).map((p) => ({ ...p, why: p.new }))]);
	// What came, with something about it worth knowing (a password to type again, say).
	const noted = $derived((settled?.brought ?? []).filter((p) => p.note));
	const yours = $derived(settled?.yours.length ?? 0);
</script>

{#if came?.moved}
	<div class="came">
		<ul class="got">
			{#if h}
				<li>
					<span class="tick" aria-hidden="true"><Icon name="check" size={14} weight={2.6} /></span>
					<span class="what">
						<strong>Everything it heard</strong>
						<span>
							{plural(h.detections, 'detection')} of {plural(h.birds, 'bird')}, from {day(h.first)} to {day(h.last)}{withThem}. Insights
							already includes all of it.
						</span>
					</span>
				</li>
			{:else if came.bringing}
				<li class="wait">
					<span class="tick" aria-hidden="true"></span>
					<span class="what"><strong>Its history is still coming over</strong><span>Years of birds can take a few minutes. You can use Wrennie in the meantime.</span></span>
				</li>
			{:else}
				<li class="wait">
					<span class="tick" aria-hidden="true"></span>
					<span class="what">
						<strong>Its history hasn’t come over yet</strong>
						<span>You can bring it over in <a href="/station/settings/advanced#moving-title">Settings → Advanced</a>, under Coming from {old}.</span>
					</span>
				</li>
			{/if}
			{#if came.recordings.count}
				<li>
					<span class="tick" aria-hidden="true"><Icon name="check" size={14} weight={2.6} /></span>
					<span class="what">
						<strong>Its recordings</strong>
						<span>
							{plural(came.recordings.count, 'recording plays', 'recordings play')} here ({bytes(came.recordings.bytes)}), straight from
							{old}’s folder. Nothing was copied, so they don’t take up any extra space.
						</span>
					</span>
				</li>
			{/if}
			{#if came.listening.length}
				<li>
					<span class="tick" aria-hidden="true"><Icon name="check" size={14} weight={2.6} /></span>
					<span class="what">
						<strong>Listening</strong>
						<span>Wrennie now listens to {list(came.listening)} itself. {old} is stopped, so nothing is recorded twice.</span>
					</span>
				</li>
			{/if}
			{#if birdnet}
				<li class:wait={!came.model_ready}>
					<span class="tick" aria-hidden="true">{#if came.model_ready}<Icon name="check" size={14} weight={2.6} />{/if}</span>
					<span class="what">
						<strong>BirdNET, the model that identifies your birds</strong>
						{#if came.model === 'birdnet-3.0'}
							<span>
								It’s still BirdNET, in a newer version. BirdNET+ V3.0 knows nearly 10,000 birds, compared with about 6,500 in the
								version {old} uses. {#if !came.model_ready}It hasn’t been downloaded yet.
								<a href="/station/settings/advanced#files-title">Download it</a> to start listening.{/if}
							</span>
						{:else}
							<span>Still BirdNET, the model {old} uses.</span>
						{/if}
					</span>
				</li>
			{/if}
			{#if came.port_80}
				<li>
					<span class="tick" aria-hidden="true"><Icon name="check" size={14} weight={2.6} /></span>
					<span class="what"><strong>The address you know</strong><span>It now opens Wrennie instead of {old}.</span></span>
				</li>
			{/if}
			{#if settled}
				<li>
					<span class="tick" aria-hidden="true"><Icon name="check" size={14} weight={2.6} /></span>
					<span class="what">
						<strong>How it was set up</strong>
						<span>{settled.brought.length === 1 ? 'One setting is just as you had it' : `${number(settled.brought.length)} settings are just as you had them`}.</span>
						{#if groups.length}
							<details class="all">
								<summary>See {settled.brought.length === 1 ? 'it' : 'them'}</summary>
								{#each groups as g (g.name)}
									<p class="group">{g.name}</p>
									<ul class="set">
										{#each g.items as p (p.key)}
											<li><span class="t">{p.title}</span><span class="v">{p.new}</span></li>
										{/each}
									</ul>
								{/each}
							</details>
						{/if}
					</span>
				</li>
			{/if}
		</ul>

		{#if !settled}
			<div class="offer">
				<p class="say">
					<strong>{old}’s settings haven’t come over yet.</strong> Wrennie can bring over every setting you had changed yourself. Nothing in
					{old} is changed.
				</p>
				<button class="btn btn-ink" type="button" onclick={settle} disabled={busy}>{busy ? 'Bringing them over…' : 'Bring its settings over'}</button>
				{#if error}<p class="form-error" role="alert">{error}</p>{/if}
			</div>
		{/if}

		{#if missed.length}
			<section class="part" aria-labelledby="came-missed">
				<svelte:element this={heading} id="came-missed" class="part-title">What didn’t come over</svelte:element>
				<p class="hint">Each one says why, and where to set it in Wrennie if you want it.</p>
				<ul class="more">
					{#each missed as p (p.key)}
						<li>
							<span class="t">{p.title}</span>
							<span class="was">{old} had: {p.old}</span>
							<span class="why">{p.why}</span>
							{#if p.href}<a class="where" href={p.href}>Open this setting<Icon name="arrowRight" size={13} /></a>{/if}
						</li>
					{/each}
				</ul>
			</section>
		{/if}

		{#if noted.length}
			<section class="part" aria-labelledby="came-noted">
				<svelte:element this={heading} id="came-noted" class="part-title">Worth knowing</svelte:element>
				<ul class="more">
					{#each noted as p (p.key)}
						<li>
							<span class="t">{p.title}</span>
							<span class="why">{p.note}</span>
							{#if p.href}<a class="where" href={p.href}>Open this setting<Icon name="arrowRight" size={13} /></a>{/if}
						</li>
					{/each}
				</ul>
			</section>
		{/if}

		{#if yours}
			<p class="hint foot">
				{yours === 1 ? `One of ${old}’s settings was` : `${number(yours)} of ${old}’s settings were`} still what its installer chose, so
				Wrennie uses its own instead.
				<a href="/station/settings/advanced#its-settings">Look through {yours === 1 ? 'it' : 'them'}</a>
			</p>
		{/if}
		<p class="hint foot">
			{old} is stopped, not removed. Its recordings, history and settings are still there. You can go back to it in
			<a href="/station/settings/advanced#taking-over">Settings → Advanced</a>.
		</p>
	</div>
{/if}

<style>
	.came {
		display: flex;
		flex-direction: column;
		gap: 18px;
		align-self: stretch;
	}
	ul {
		list-style: none;
		margin: 0;
		padding: 0;
	}
	/* What came: a tick, what it is, and the numbers. */
	.got {
		display: flex;
		flex-direction: column;
	}
	.got > li {
		display: grid;
		grid-template-columns: 26px minmax(0, 1fr);
		gap: 12px;
		padding: 13px 0;
		border-top: 1px solid var(--line);
	}
	.got > li:first-child {
		padding-top: 0;
		border-top: 0;
	}
	.tick {
		display: grid;
		place-items: center;
		width: 26px;
		height: 26px;
		border-radius: 50%;
		background: var(--moss-soft);
		color: var(--moss-ink);
	}
	.wait .tick {
		border: 1.5px dashed var(--line-2);
		background: none;
	}
	.what {
		display: flex;
		flex-direction: column;
		gap: 3px;
		min-width: 0;
		font-size: 14px;
		line-height: 1.5;
		color: var(--ink-2);
	}
	.what strong {
		font-size: 15px;
		color: var(--ink);
	}
	.all summary {
		display: inline-flex;
		align-items: center;
		min-height: 44px;
		cursor: pointer;
		font-size: 14px;
		font-weight: 600;
		color: var(--moss-ink);
	}
	.group {
		margin-top: 8px;
		font-size: 12.5px;
		font-weight: 650;
		letter-spacing: 0.04em;
		text-transform: uppercase;
		color: var(--ink-3);
	}
	.set li {
		display: grid;
		grid-template-columns: minmax(0, 5fr) minmax(0, 6fr);
		gap: 4px 16px;
		padding: 8px 0;
		border-top: 1px solid var(--line);
		font-size: 13.5px;
	}
	.set .t {
		color: var(--ink);
	}
	.set .v {
		color: var(--ink-2);
		overflow-wrap: anywhere;
	}
	.offer {
		display: flex;
		flex-direction: column;
		align-items: flex-start;
		gap: 12px;
		padding: 16px 18px;
		border-radius: var(--radius-sm);
		background: var(--sunken);
	}
	.say {
		max-width: 72ch;
		font-size: 14px;
		line-height: 1.5;
		color: var(--ink-2);
	}
	.say strong {
		color: var(--ink);
	}
	.part {
		display: flex;
		flex-direction: column;
		gap: 8px;
		padding-top: 18px;
		border-top: 1px solid var(--line);
	}
	/* (Set whole: in Settings these are a level further down than the app's own heading rules reach.) */
	.part-title {
		margin: 0;
		font-family: var(--sans);
		font-size: 17px;
		font-weight: 650;
		line-height: 1.25;
		letter-spacing: -0.015em;
	}
	.more {
		display: flex;
		flex-direction: column;
	}
	.more li {
		display: flex;
		flex-direction: column;
		gap: 2px;
		padding: 11px 0;
		border-top: 1px solid var(--line);
		font-size: 14px;
		line-height: 1.5;
	}
	.more li:first-child {
		border-top: 0;
	}
	.more .t {
		font-weight: 650;
		color: var(--ink);
	}
	.more .was {
		font-size: 13px;
		color: var(--ink-3);
		overflow-wrap: anywhere;
	}
	.more .why {
		max-width: 72ch;
		color: var(--ink-2);
	}
	.where {
		display: inline-flex;
		align-items: center;
		gap: 4px;
		align-self: flex-start;
		min-height: 32px;
		font-size: 13.5px;
		font-weight: 600;
	}
	.hint {
		max-width: 72ch;
		font-size: 13px;
		line-height: 1.5;
		color: var(--ink-3);
	}
	@media (max-width: 560px) {
		.set li {
			grid-template-columns: minmax(0, 1fr);
		}
	}
</style>
