<script lang="ts">
	/**
	 * Taking BirdNET-Pi's place on the computer, and giving it back. Beside a BirdNET-Pi, Wrennie
	 * only listens to its live stream. When its owner is ready, Wrennie can take the microphone
	 * itself: BirdNET-Pi is stopped (never removed, nothing of it deleted), and "Go back" puts it
	 * all as it was. The app only asks; the station's helper does it and leaves word of how it went,
	 * which is read here until it is done (Wrennie itself restarts along the way).
	 */
	import { onDestroy, onMount } from 'svelte';
	import ConfirmDialog from './ConfirmDialog.svelte';
	import GoingBack from './GoingBack.svelte';
	import { api, ApiError, type SwitchState } from '$lib/api';
	import { oldApp } from '$lib/oldapp';

	// The app this station came from, by the name its owner knows (BirdNET is the model).
	const old = $derived(oldApp());

	let {
		showing = $bindable(false),
		done = $bindable(false)
	}: {
		/** There is a BirdNET-Pi on this computer, so there is something to say here. */
		showing?: boolean;
		/** Wrennie has taken BirdNET-Pi's place (the heading over this card says so). */
		done?: boolean;
	} = $props();

	const DAY = 24 * 3600_000;

	let where = $state<SwitchState | null>(null);
	let choice = $state(''); // the microphone to listen to ('' is what Wrennie already has of its own)
	let asking = $state<'over' | 'back'>('over');
	let askOpen = $state(false);
	let busy = $state(false);
	let refused = $state<string | null>(null);
	let watched = $state(false); // asked for, or seen under way, on this visit
	let leaving = $state(false); // going back was asked for here: the whole screen says how it goes
	let timer: ReturnType<typeof setTimeout> | undefined;

	async function look() {
		try {
			const now = await api.switchState();
			where = now;
			showing = now.beside;
			done = now.switched;
			if (now.under_way) watched = true;
			if (!now.microphones.some((m) => m.device === choice)) choice = now.microphones[0]?.device ?? '';
		} catch {
			// (The station restarts while it is done: it is asked again in a moment.)
		}
		clearTimeout(timer);
		if (where?.under_way) timer = setTimeout(look, 3000);
	}
	onMount(look);
	onDestroy(() => clearTimeout(timer));

	/** What the helper wrote down, set as the app sets its own words. */
	const set = (said: string | undefined) => (said ?? '').replaceAll("'", '’');
	const list = (names: string[]) => (names.length > 1 ? `${names.slice(0, -1).join(', ')} and ${names[names.length - 1]}` : (names[0] ?? ''));
	const own = $derived(list(where?.own ?? []));
	/** What it could listen to: each microphone (two of the same make are told apart), then what it has of its own. */
	const options = $derived.by(() => {
		const mics = where?.microphones ?? [];
		const twice = (name: string) => mics.filter((m) => m.name === name).length > 1;
		return [
			...mics.map((m) => ({ value: m.device, label: twice(m.name) ? `${m.name} (${m.device})` : m.name })),
			...(own ? [{ value: '', label: `No microphone: only ${own}` }] : [])
		];
	});
	const microphone = $derived(options.find((o) => o.value === choice && o.value)?.label ?? null);

	// What names the birds once Wrennie has taken over is BirdNET still (the model; BirdNET-Pi and
	// Wrennie are apps around it), in a newer version than BirdNET-Pi's.
	// Someone leaving BirdNET-Pi is told so wherever this card says BirdNET-Pi stops.
	const still = $derived(where?.model === 'birdnet-3.0');

	const hostname = typeof location === 'undefined' ? '' : location.hostname;
	const last = $derived(where?.last ?? null);
	// What happened is said on the visit it happened, and for a day: after that it is old news.
	const fresh = $derived(!!last && (watched || Date.now() - last.at_utc_ms < DAY));
	const failed = $derived(fresh && last && !last.ok ? last : null);
	const wentBack = $derived(fresh && !!last?.ok && last.action === 'back' && !where?.switched);
	const steps = $derived(where?.switched && last?.ok && last.action === 'over' ? (last.steps ?? []) : []);

	/** Wrennie's own address: the only one that is Wrennie's once the plain one is BirdNET-Pi's again. */
	const ownAddress = $derived(where?.port && typeof location !== 'undefined' ? `${location.hostname}:${where.port}` : null);
	/** This page is open at the computer's plain address, which goes back to BirdNET-Pi. */
	const atPlain = $derived(
		!!where?.port_80 && typeof location !== 'undefined' && location.protocol === 'http:' && (location.port === '' || location.port === '80')
	);

	function ask(action: 'over' | 'back') {
		asking = action;
		refused = null;
		askOpen = true;
	}

	async function go() {
		busy = true;
		try {
			await api.switchAsk(asking, asking === 'over' ? choice : undefined);
			watched = true;
			// Going back: the whole screen waits with its owner, and says where each app is then.
			// (Wrennie stops for a moment on the way, and the plain address stops being its own.)
			if (asking === 'back') leaving = true;
			if (where) where = { ...where, under_way: true, doing: asking, last: null };
			clearTimeout(timer);
			timer = setTimeout(look, 2000);
		} catch (e) {
			refused = e instanceof ApiError ? e.message : 'The station didn’t answer. Try again in a moment.';
			await look();
		} finally {
			busy = false;
			askOpen = false;
		}
	}
</script>

{#if where?.beside}
	{#if where.under_way}
		<p class="working" role="status">
			<span class="dot" aria-hidden="true"></span>
			{#if where.doing === 'back'}
				<span><strong>Going back to {old}.</strong> Its services are starting again as they were. This page may lose touch with the station for a moment.</span>
			{:else}
				<span>
					<strong>Switching over.</strong> {old} finishes what it had recorded, then Wrennie takes the microphone. This takes a few minutes, and
					this page may lose touch with the station for a moment.
				</span>
			{/if}
		</p>
	{:else if where.switched}
		<p class="say">
			<strong class="done">Wrennie has taken {old}’s place.</strong> {old} is stopped, with everything of its own where it was.
			{#if still}Your birds are still named by BirdNET, in its newer version (BirdNET+ V3.0).{/if}
			{#if where.port_80}Wrennie’s pages open at this computer’s plain address too, where {old}’s were.{/if}
		</p>
		{#if failed}<p class="form-error" role="alert">Going back didn’t work. {set(failed.message)}</p>{/if}
		{#if steps.length}
			<details class="only">
				<summary>What was done</summary>
				<ol class="steps">
					{#each steps as step (step)}<li>{set(step)}</li>{/each}
				</ol>
			</details>
		{/if}
		<div class="row">
			<button class="btn btn-line" type="button" onclick={() => ask('back')}>Go back to {old}</button>
		</div>
	{:else}
		{#if wentBack}<p class="said" role="status">{old} is back as it was, and Wrennie listens beside it again.</p>{/if}
		{#if failed}<p class="form-error" role="alert">{failed.action === 'back' ? 'Going back' : 'Switching over'} didn’t work. {set(failed.message)}</p>{/if}
		<!-- Where things stand comes first: whoever reads this is in Wrennie already, and may take it for
		     the station, when it is BirdNET-Pi that has the microphone. Then why one would switch (what
		     Wrennie is, said by what it has: nothing here is a promise it can't keep), then how it goes. -->
		<p class="now">
			<strong>Right now, both are running on this computer.</strong> {old} is still the one in charge: it has the microphone, and
			carries on as it always has. Wrennie is running beside it for you to try, and never takes the microphone from it: it hears what
			{old}’s live stream carries.
		</p>
		<p class="say">
			<strong>Switch over, and Wrennie runs your station by itself.</strong> It is a completely new app, built from the ground up: a live
			view of who is singing right now, a journal of every day, a page for each of your birds, and insights that say how they were
			measured, on your computer, your phone, or a screen on the wall.
		</p>
		{#if still}
			<p class="say">
				<strong>Your birds are still named by BirdNET, in its newer version.</strong> Wrennie listens with BirdNET+ V3.0, which knows nearly
				10,000 birds, where the one {old} uses knows about 6,500.
			</p>
		{/if}
		<p class="say">
			Wrennie then listens to the microphone itself. {old} is stopped, not removed: its recordings, its history and its settings stay
			where they are, and you can go back whenever you like.
		</p>
		{#if !where.available}
			<p class="hint">This station wasn’t set up by Wrennie’s installer, so it can’t do that by itself.</p>
		{:else if !options.length}
			<p class="hint">
				No microphone was found on this computer, and Wrennie has nothing else of its own to listen to. Plug a microphone in, or
				<a href="/station/settings/listening">add a stream</a>.
			</p>
		{:else}
			{#if options.length > 1}
				<label class="field">
					<span class="label">Wrennie will listen to</span>
					<select bind:value={choice}>
						{#each options as o (o.value)}<option value={o.value}>{o.label}</option>{/each}
					</select>
				</label>
			{:else if microphone}
				<p class="say">Wrennie will listen to <strong>{microphone}</strong>.</p>
			{:else}
				<p class="say">Wrennie will listen to <strong>{own}</strong>, as it does now.</p>
			{/if}
			<div class="row">
				<button class="btn btn-ink" type="button" onclick={() => ask('over')}>Switch over to Wrennie</button>
			</div>
		{/if}
	{/if}
	{#if refused}<p class="form-error" role="alert">{set(refused)}</p>{/if}
{/if}

<ConfirmDialog
	bind:open={askOpen}
	title={asking === 'over' ? 'Switch over to Wrennie?' : `Go back to ${old}?`}
	action={asking === 'over' ? 'Switch over' : 'Go back'}
	{busy}
	onconfirm={go}
>
	{#if asking === 'over'}
		<!-- What you get comes first, then what happens. (Short enough to fit a phone held upright, whole.) -->
		<ul class="happens">
			<li>
				<strong>Wrennie runs your station by itself.</strong> A completely new app, built from the ground up: a live view of who is singing, a journal
				of every day, a page for each of your birds, and insights into them.
			</li>
			{#if still}
				<li>
					<strong>Your birds are still named by BirdNET</strong>, in its newer version: it knows nearly 10,000 birds, where {old}’s knows
					about 6,500.
				</li>
			{/if}
			{#if microphone}
				<li>
					Wrennie listens to <strong>{microphone}</strong> itself. It is tried first: if it gives no sound, {old} is put back as it was.
				</li>
			{:else}
				<li>Wrennie listens only to <strong>{own}</strong>, as it does now.</li>
			{/if}
			<li>
				The {old} app stops recording, after finishing what it had recorded (a few minutes). Wrennie’s pages open where its pages were.
			</li>
			<li>Nothing of {old}’s is deleted. <strong>Go back to {old}</strong>, on this page, undoes all of it.</li>
		</ul>
	{:else}
		<ul class="happens">
			<li>{old}’s services start again as they were, and it takes the microphone back. Its pages open where they did.</li>
			<li>Wrennie carries on beside it, listening to {old}’s live stream, and keeps everything it has heard.</li>
			<li>{old} has nothing for the time Wrennie was in its place.</li>
		</ul>
		{#if ownAddress}
			<!-- The one thing to take away: where Wrennie is afterwards. (Its owner went back, and then
			     couldn't find the way to Wrennie from the old app's pages.) -->
			<p class="way-back">
				<strong>To come back to Wrennie afterwards, open {ownAddress}.</strong>
				{#if atPlain}This address ({hostname}) goes back to {old}.{:else}That is this address: it stays Wrennie’s.{/if}
				It’s worth a bookmark.
			</p>
		{/if}
	{/if}
</ConfirmDialog>

{#if leaving}
	<GoingBack
		{old}
		port={where?.port ?? null}
		onstay={() => {
			leaving = false;
			look();
		}}
	/>
{/if}

<style>
	.say {
		max-width: 72ch;
		font-size: 14px;
		line-height: 1.5;
		color: var(--ink-2);
	}
	.say strong {
		color: var(--ink);
	}
	.say .done {
		color: var(--moss-ink);
	}
	/* Where things stand, before anything is offered. */
	.now {
		max-width: 72ch;
		padding: 12px 14px;
		border-radius: var(--radius-sm);
		background: var(--sunken);
		font-size: 14px;
		line-height: 1.5;
		color: var(--ink-2);
	}
	.now strong {
		color: var(--ink);
	}
	.hint {
		max-width: 72ch;
		font-size: 13px;
		line-height: 1.45;
		color: var(--ink-3);
	}
	.row {
		display: flex;
		align-items: center;
		flex-wrap: wrap;
		gap: 10px 14px;
	}
	.field {
		max-width: 420px;
	}
	/* Under way: one line that says so, with a dot that breathes while it is. */
	.working {
		display: flex;
		align-items: flex-start;
		gap: 12px;
		max-width: 72ch;
		padding: 12px 14px;
		border-radius: var(--radius-sm);
		background: var(--moss-soft);
		font-size: 14px;
		line-height: 1.5;
		color: var(--ink-2);
	}
	.working strong {
		color: var(--ink);
	}
	.dot {
		flex-shrink: 0;
		width: 10px;
		height: 10px;
		margin-top: 6px;
		border-radius: 50%;
		background: var(--moss);
		animation: pulse 1.6s ease-in-out infinite;
	}
	@media (prefers-reduced-motion: reduce) {
		.dot {
			animation: none;
		}
	}
	/* Something that just happened, worth knowing once. */
	.said {
		padding: 10px 14px;
		border-radius: var(--radius-sm);
		background: var(--moss-soft);
		font-size: 14px;
		line-height: 1.45;
		color: var(--moss-ink);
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
	.steps,
	.happens {
		margin: 0;
		padding-left: 20px;
		display: flex;
		flex-direction: column;
		gap: 8px;
	}
	.steps {
		max-width: 72ch;
		padding-bottom: 4px;
		font-size: 14px;
		line-height: 1.5;
		color: var(--ink-2);
	}
	.happens strong {
		color: var(--ink);
	}
	.way-back {
		margin-top: 12px;
		padding: 11px 14px;
		border-radius: var(--radius-sm);
		background: var(--moss-soft);
		font-size: 14px;
		line-height: 1.5;
		color: var(--ink-2);
	}
	.way-back strong {
		display: block;
		color: var(--ink);
	}
</style>
