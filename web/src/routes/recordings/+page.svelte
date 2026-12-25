<script lang="ts">
	/**
	 * Recordings: every recording the station kept, by time, by bird or by day. A row plays in the
	 * app's player; opened up, it shows the recording's picture (whose ⋯ menu has speed, listening
	 * aids and downloads) and what can be done with it: pin it, say it's a different bird, delete
	 * it (which keeps things for thirty days). Ticking rows brings up what can be done with several.
	 */
	import { goto } from '$app/navigation';
	import { page } from '$app/state';
	import { onMount, untrack } from 'svelte';
	import BirdArt from '$components/BirdArt.svelte';
	import BirdPicker from '$components/BirdPicker.svelte';
	import DeleteChoice from '$components/DeleteChoice.svelte';
	import Icon from '$components/Icon.svelte';
	import Meter from '$components/Meter.svelte';
	import PlayButton from '$components/PlayButton.svelte';
	import Spectrogram from '$components/Spectrogram.svelte';
	import { activity } from '$lib/activity.svelte';
	import { api, ApiError, requestId, type FoundBird, type Recording, type RecordingBird, type RecordingsQuery } from '$lib/api';
	import { auth } from '$lib/auth.svelte';
	import { bytes, confidenceWord, longDate, monthYear, number, plural, shortDate, time } from '$lib/format';
	import { nowPlaying } from '$lib/nowplaying.svelte';
	import { station } from '$lib/station.svelte';

	type View = 'latest' | 'birds' | 'days';
	type BirdSort = 'name' | 'count' | 'room' | 'clearest' | 'recent';
	type Answer = NonNullable<RecordingsQuery['answer']>;

	const params = $derived(page.url.searchParams);
	const view = $derived<View>(params.get('view') === 'birds' ? 'birds' : params.get('view') === 'days' ? 'days' : 'latest');
	const filters = $derived({
		bird: params.get('bird') ? Number(params.get('bird')) : null,
		from: params.get('from') ?? '',
		to: params.get('to') ?? '',
		conf: params.get('conf') ? Number(params.get('conf')) : 0,
		pinned: params.get('pinned') === '1',
		answer: (params.get('answer') ?? 'any') as Answer,
		sort: (params.get('sort') ?? 'newest') as NonNullable<RecordingsQuery['sort']>
	});
	const filtered = $derived(!!(filters.bird || filters.from || filters.to || filters.conf || filters.pinned || filters.answer !== 'any'));
	// How many of the filters a phone folds away are in use (the pills are always in view).
	const foldedCount = $derived([filters.bird, filters.from, filters.to, filters.conf, filters.sort !== 'newest'].filter(Boolean).length);

	let items = $state<Recording[]>([]);
	let next = $state<string | null>(null);
	let total = $state<{ recordings: number; bytes: number } | null>(null);
	let all = $state<{ recordings: number; bytes: number; pinned: number } | null>(null);
	let formats = $state<string[]>(['original', 'wav']);
	let birds = $state<RecordingBird[]>([]);
	let days = $state<{ local_date: string; recordings: number; species: number }[]>([]);
	let daysNext = $state<string | null>(null);
	let loading = $state(true);
	let more = $state(false);
	let error = $state<string | null>(null);
	// These too are in the address, so Back from a detection's page returns to the list as it was
	// left: the order of the birds, the rows opened up to their picture, and how much further down
	// the list "Show more" had gone.
	const BIRD_SORTS: BirdSort[] = ['name', 'count', 'room', 'clearest', 'recent'];
	const birdSort = $derived<BirdSort>(BIRD_SORTS.includes(params.get('order') as BirdSort) ? (params.get('order') as BirdSort) : 'name');
	const opened = $derived(
		new Set(
			(params.get('open') ?? '')
				.split('.')
				.map(Number)
				.filter((id) => Number.isInteger(id) && id > 0)
		)
	);
	const further = $derived(Math.min(40, Math.max(0, Math.floor(Number(params.get('more')) || 0))));
	let selected = $state<Set<number>>(new Set());
	let notice = $state<{ text: string; undo?: () => Promise<void> } | null>(null);
	let changing = $state<Recording | null>(null);
	let pickerOpen = $state(false);
	// Deleting asks first: the detections with their recordings, or only the recordings.
	let deleting = $state<number[]>([]);
	let deleteOpen = $state(false);
	let deleteBusy = $state(false);
	let asked = 0;
	// On a phone the finer filters fold away, so the recordings themselves are on the first screen.
	let filtersOpen = $state(false);

	const tz = $derived(station.tz);
	const canPin = $derived(auth.can('member'));
	const canDelete = $derived(auth.can('admin'));
	const canZip = $derived(auth.can('viewer'));

	/** Change the address (and so what's shown): one place for every filter. */
	function set(changes: Record<string, string | number | boolean | null>) {
		const q = new URLSearchParams(params);
		// Another filter is another list: nothing of the last one is open in it, or further down it.
		if (!('open' in changes) && !('more' in changes) && !('order' in changes)) {
			q.delete('open');
			q.delete('more');
		}
		for (const [key, value] of Object.entries(changes)) {
			if (value === null || value === '' || value === false || value === 0 || value === 'any' || (key === 'sort' && value === 'newest') || (key === 'view' && value === 'latest') || (key === 'order' && value === 'name'))
				q.delete(key);
			else q.set(key, value === true ? '1' : String(value));
		}
		const text = q.toString();
		goto(`/recordings${text ? `?${text}` : ''}`, { replaceState: true, keepFocus: true, noScroll: true });
	}

	const query = (): RecordingsQuery => ({
		species_id: filters.bird ?? undefined,
		from: filters.from || undefined,
		to: filters.to || undefined,
		min_conf: filters.conf || undefined,
		pinned: filters.pinned || undefined,
		answer: filters.answer,
		sort: filters.sort
	});

	async function load() {
		const mine = ++asked;
		loading = true;
		error = null;
		selected = new Set();
		try {
			const first = await api.recordings(query());
			if (mine !== asked) return;
			let got = first.items;
			let cursor = first.next;
			// As far down the list as it had been taken (the address says), so Back finds the same rows.
			for (let i = 0; i < further && cursor; i++) {
				const more_ = await api.recordings({ ...query(), cursor });
				if (mine !== asked) return;
				got = [...got, ...more_.items];
				cursor = more_.next;
			}
			items = got;
			next = cursor;
			total = first.total ?? null;
			all = first.all ?? null;
			formats = first.formats ?? formats;
			checking = first.sound_check ?? false;
		} catch (e) {
			if (mine === asked) error = e instanceof Error ? e.message : String(e);
		} finally {
			if (mine === asked) loading = false;
		}
	}

	async function loadMore() {
		if (!next || more) return;
		const mine = asked;
		more = true;
		try {
			const page_ = await api.recordings({ ...query(), cursor: next });
			if (mine !== asked) return; // (another filter was chosen meanwhile: these belong to the list before it)
			items = [...items, ...page_.items];
			next = page_.next;
			set({ more: further + 1 });
		} catch (e) {
			if (mine === asked) error = e instanceof Error ? e.message : String(e);
		} finally {
			more = false;
		}
	}

	async function loadBirds() {
		try {
			const answer = await api.recordingBirds();
			birds = answer.items;
			all = answer.all;
		} catch {
			/* the list still works without the bird filter */
		}
	}

	async function loadDays(before?: string) {
		try {
			const answer = await api.recordingDays(before);
			days = before ? [...days, ...answer.items] : answer.items;
			daysNext = answer.next;
		} catch (e) {
			error = e instanceof Error ? e.message : String(e);
		}
	}

	onMount(loadBirds);

	// What the address asks for, shown: the list again whenever a filter changes, and only then.
	// (Fetching shuts the opened rows and clears what was ticked. Whatever else the fetch reads on
	// its way, such as who is signed in and how they like recordings played, is not a reason to:
	// choosing a lower pitch in an opened row's menu must leave that row open.)
	const wanted = $derived(view === 'latest' ? JSON.stringify(filters) : null);
	$effect(() => {
		if (wanted !== null) untrack(load);
	});
	$effect(() => {
		if (view === 'days' && !days.length) loadDays();
	});

	const birdName = $derived(birds.find((b) => b.species_id === filters.bird)?.common_name ?? null);
	const sortedBirds = $derived.by(() => {
		const by: Record<BirdSort, (a: RecordingBird, b: RecordingBird) => number> = {
			name: (a, b) => a.common_name.localeCompare(b.common_name),
			count: (a, b) => b.recordings - a.recordings,
			room: (a, b) => b.bytes - a.bytes,
			clearest: (a, b) => b.best_conf - a.best_conf,
			recent: (a, b) => b.last_utc_ms - a.last_utc_ms
		};
		return [...birds].sort(by[birdSort]);
	});
	const months = $derived.by(() => {
		const out: { month: string; days: typeof days }[] = [];
		for (const d of days) {
			const month = d.local_date.slice(0, 7);
			const last = out[out.length - 1];
			if (last?.month === month) last.days.push(d);
			else out.push({ month, days: [d] });
		}
		return out;
	});

	const heading = $derived.by(() => {
		if (!all) return '';
		if (!all.recordings) return 'The station has kept no recordings yet.';
		return `What the station kept: ${plural(all.recordings, 'recording')}, ${bytes(all.bytes)} in all${all.pinned ? `; ${number(all.pinned)} pinned` : ''}.`;
	});
	const matching = $derived(total && filtered ? `${plural(total.recordings, 'recording')} match, ${bytes(total.bytes)}` : null);

	const STATUS: Record<string, { text: string; cls: string } | null> = {
		confirmed: null,
		verified: { text: 'You said yes', cls: 'chip-moss' },
		rejected: { text: 'You said no', cls: 'chip-ember' },
		already: { text: 'Counted already', cls: 'chip-quiet' }, // moved to a bird with its own detection then
		under: { text: 'Under its score', cls: 'chip-quiet' }, // held back by the bird's own score
		unconfirmed: { text: 'Heard faintly', cls: 'chip-quiet' }
	};
	const when = (r: Recording) => `${shortDate(r.local_date)} · ${time(r.start_utc_ms, tz)}`;

	// -- what can be done with them ----------------------------------------------------------------

	function say(text: string, undo?: () => Promise<void>) {
		notice = { text, undo };
	}

	/** Take back what was just done. If that doesn't work, it is said, and can be tried again. */
	async function takeBack() {
		const undo = notice?.undo;
		try {
			await undo?.();
		} catch (e) {
			say(e instanceof ApiError ? e.message : 'That didn’t work. Try again.', undo);
		}
	}

	async function pin(ids: number[], pinned: boolean) {
		try {
			await api.pinRecordings(ids, pinned);
			const set_ = new Set(ids);
			items = items.map((r) => (set_.has(r.id) ? { ...r, clip: { ...r.clip, pinned } } : r));
			if (all) all = { ...all, pinned: Math.max(0, all.pinned + (pinned ? 1 : -1) * ids.length) };
			if (ids.length > 1) say(pinned ? `${plural(ids.length, 'recording')} pinned: they’re never tidied away.` : `${plural(ids.length, 'recording')} unpinned.`);
		} catch (e) {
			say(e instanceof ApiError ? e.message : 'That didn’t work. Try again.');
		}
	}

	function remove(ids: number[]) {
		deleting = ids;
		deleteOpen = true;
	}

	async function reallyRemove(what: 'detections' | 'recordings') {
		const ids = deleting;
		const only = what === 'recordings';
		deleteBusy = true;
		try {
			const done = only ? await api.deleteRecordings(ids) : await api.deleteDetections(ids);
			deleteOpen = false;
			const gone = new Set(ids);
			items = items.filter((r) => !gone.has(r.id));
			selected = new Set();
			say(`${plural(done.deleted, only ? 'recording' : 'detection')} deleted. ${done.days} days to change your mind.`, async () => {
				if (only) await api.restoreRecordings({ deleted_utc_ms: done.deleted_utc_ms });
				else await api.restoreDeleted({ deleted_utc_ms: done.deleted_utc_ms });
				await Promise.all([load(), loadBirds()]);
				say('Put back.');
			});
			loadBirds();
		} catch (e) {
			deleteOpen = false;
			say(e instanceof ApiError ? e.message : 'That didn’t work. Try again.');
		} finally {
			deleteBusy = false;
		}
	}

	function askBird(r: Recording) {
		changing = r;
		pickerOpen = true;
	}

	async function changeBird(bird: FoundBird) {
		const r = changing;
		if (!r) return;
		try {
			const done = await api.changeBird(r.id, bird.sci_name, requestId());
			const fresh = await api.detection(r.id);
			nowPlaying.named(r.id, fresh.event);
			activity.again();
			items = items.map((x) => (x.id === r.id ? ({ ...x, ...fresh.event, clip: { ...x.clip, ...fresh.event.clip } } as Recording) : x));
			say(`Now a ${bird.common_name}. BirdNET’s answer (${r.common_name}) is kept with it.`, async () => {
				await api.undoReview(done.review_id);
				const back = await api.detection(r.id);
				nowPlaying.named(r.id, back.event);
				activity.again();
				items = items.map((x) => (x.id === r.id ? ({ ...x, ...back.event, clip: { ...x.clip, ...back.event.clip } } as Recording) : x));
				say(`Back to ${back.event.common_name}.`);
			});
			loadBirds();
		} catch (e) {
			say(e instanceof ApiError ? e.message : 'That didn’t work. Try again.');
		}
	}

	const flip = (set_: Set<number>, id: number) => {
		const copy = new Set(set_);
		if (copy.has(id)) copy.delete(id);
		else copy.add(id);
		return copy;
	};
	const chosen = $derived([...selected]);
	const zipUrl = $derived(`/api/v2/recordings.zip?ids=${chosen.join(',')}`);
	const selectable = $derived(canPin || canZip || canDelete);
	// Whether the bar for the ticked rows is up.
	const ticked = $derived(view === 'latest' && selected.size > 0);

	/** The sound check is on: what it labels has a mark, and a pill of its own. */
	let checking = $state(false);
	const ANSWERS = $derived<{ value: Answer; label: string; title?: string }[]>([
		{ value: 'any', label: 'All' },
		{ value: 'counted', label: 'Counted' },
		{ value: 'yes', label: 'You said yes' },
		{ value: 'no', label: 'You said no' },
		{ value: 'waiting', label: 'Heard faintly', title: 'Heard faintly, not counted' },
		...(checking || filters.answer === 'not_bird' ? [{ value: 'not_bird' as const, label: 'Might not be a bird', title: 'What the sound check labels, and nobody has answered yet' }] : [])
	]);
	const CONFS = [
		{ value: 0, label: 'However sure' },
		{ value: 0.6, label: 'Likely or better' },
		{ value: 0.75, label: 'Very likely or better' },
		{ value: 0.9, label: 'Almost certain' }
	];
</script>

<svelte:head><title>Recordings · Wrennie</title></svelte:head>

<header class="page-top">
	<div>
		<h1 class="page-title">{birdName && view === 'latest' ? `${birdName} recordings` : 'Recordings'}</h1>
		{#if all}<p class="lede">{heading}</p>{/if}
	</div>
	<div class="page-tools">
		<div class="seg" role="group" aria-label="How recordings are laid out">
			<button class:on={view === 'latest'} aria-pressed={view === 'latest'} onclick={() => set({ view: 'latest' })}>All</button>
			<button class:on={view === 'birds'} aria-pressed={view === 'birds'} onclick={() => set({ view: 'birds' })}>By bird</button>
			<button class:on={view === 'days'} aria-pressed={view === 'days'} onclick={() => set({ view: 'days' })}>By day</button>
		</div>
		{#if canDelete}<a class="btn btn-line deleted" href="/recordings/deleted"><Icon name="trash" size={16} />Recently deleted</a>{/if}
	</div>
</header>

{#if view === 'latest'}
	<section class="filters" aria-label="Which recordings">
		<div class="pills which" role="group" aria-label="Which recordings, by what was said of them">
			{#each ANSWERS as a (a.value)}
				<button class:on={filters.answer === a.value} aria-pressed={filters.answer === a.value} title={a.title} type="button" onclick={() => set({ answer: a.value })}>{a.label}</button>
			{/each}
			<span class="rule" aria-hidden="true"></span>
			<button class:on={filters.pinned} aria-pressed={filters.pinned} type="button" onclick={() => set({ pinned: !filters.pinned })}><Icon name="pin" size={15} />Pinned</button>
		</div>
		<button class="btn btn-line sm fold" type="button" aria-expanded={filtersOpen} aria-controls="recording-filters" onclick={() => (filtersOpen = !filtersOpen)}>
			<Icon name="filter" size={16} />Filter and order{foldedCount ? ` · ${foldedCount} on` : ''}
			<span class="chev" class:up={filtersOpen}><Icon name="chevDown" size={15} /></span>
		</button>
		<div class="finer" class:open={filtersOpen} id="recording-filters">
			<select class="choice" class:set={!!filters.bird} aria-label="Bird" value={filters.bird ?? ''} onchange={(e) => set({ bird: e.currentTarget.value || null })}>
				<option value="">Every bird</option>
				{#each birds as b (b.species_id)}<option value={b.species_id}>{b.common_name} ({number(b.recordings)})</option>{/each}
			</select>
			<select class="choice" class:set={!!filters.conf} aria-label="How sure" value={filters.conf} onchange={(e) => set({ conf: Number(e.currentTarget.value) })}>
				{#each CONFS as c (c.value)}<option value={c.value}>{c.label}</option>{/each}
			</select>
			<label class="dated">
				<span>From</span>
				<input class="choice" class:set={!!filters.from} type="date" value={filters.from} max={filters.to || undefined} onchange={(e) => set({ from: e.currentTarget.value })} />
			</label>
			<label class="dated">
				<span>To</span>
				<input class="choice" class:set={!!filters.to} type="date" value={filters.to} min={filters.from || undefined} onchange={(e) => set({ to: e.currentTarget.value })} />
			</label>
			<select class="choice order" class:set={filters.sort !== 'newest'} aria-label="Order" value={filters.sort} onchange={(e) => set({ sort: e.currentTarget.value })}>
				<option value="newest">Newest first</option>
				<option value="oldest">Oldest first</option>
				<option value="clearest">Clearest first</option>
			</select>
		</div>
		{#if filters.answer === 'not_bird'}
			<p class="labels-say">
				These sound like ones marked “No bird at all”, or BirdNET heard something else in them.
				{#if canPin}<strong>If you do hear the bird in one, open it and say yes:</strong> Wrennie learns from that too.{/if}
				{#if canDelete}<a href="/station/sound-check#learn">How the labels learn</a>{/if}
			</p>
		{/if}
		{#if filtered}
			<p class="filter-foot">
				{#if matching}<span class="matching">{matching}</span>{/if}
				{#if filters.bird && canDelete}<a href="/birds/{filters.bird}#data">Delete or limit {birdName ? `the ${birdName}’s` : 'this bird’s'} recordings</a>{/if}
				<button type="button" onclick={() => goto('/recordings', { replaceState: true, noScroll: true })}>Show every recording</button>
			</p>
		{/if}
	</section>

	{#if error}
		<p class="card empty">Couldn’t load the recordings: {error}</p>
	{:else if loading && !items.length}
		<div class="skeleton" style="height: 420px; border-radius: 20px" aria-hidden="true"></div>
	{:else if !items.length}
		<section class="card empty">
			<h2 class="section-title">{filtered ? 'Nothing matches' : 'No recordings yet'}</h2>
			<p>
				{filtered
					? 'No recording fits all of these. Loosen one, or show every recording.'
					: 'The station keeps a recording of what it detects (never one with voices in it). They appear here as birds are heard.'}
			</p>
		</section>
	{:else}
		<ul class="list card">
			{#each items as r (r.clip.url + r.id)}
				{@const status = r.flags.includes('counted_already') ? STATUS.already : r.status === 'unconfirmed' && r.flags.includes('under_score') ? STATUS.under : STATUS[r.status]}
				{@const open = opened.has(r.id)}
				<li class="rec" class:picked={selected.has(r.id)} class:open>
					<div class="line" class:unticked={!selectable}>
						{#if selectable}
							<label class="tick">
								<input type="checkbox" checked={selected.has(r.id)} onchange={() => (selected = flip(selected, r.id))} />
								<span class="visually-hidden">Select the {r.common_name} from {when(r)}</span>
							</label>
						{/if}
						<a class="who" href="/birds/{r.species_id}">
							<BirdArt sci={r.sci_name} size={44} radius={12} />
							<span class="who-text">
								<span class="name bird-name">{r.common_name}</span>
								<span class="when mono">{when(r)}</span>
							</span>
						</a>
						<div class="sure">
							<Meter conf={r.max_conf} word={r.confidence_word} size="sm" />
							{#if status}<span class="chip {status.cls}">{status.text}</span>{/if}
							{#if r.might_not}
								<span class="chip chip-ember">{r.might_not.sounds_like ? `Sounds like ${r.might_not.sounds_like}` : 'Might not be a bird'}</span>
							{/if}
							{#if r.clip.pinned}<span class="chip chip-quiet"><Icon name="pin" size={12} />Pinned</span>{/if}
						</div>
						<div class="ends">
							<PlayButton clip={{ src: r.clip.url, title: r.common_name, sub: when(r), sci: r.sci_name, detection: r.id }} size={40} label="the {r.common_name} from {when(r)}" />
							<button class="opener" type="button" aria-expanded={open} aria-controls="rec-{r.id}" title={open ? 'Close' : 'Its picture, and what you can do with it'} onclick={() => set({ open: [...flip(opened, r.id)].join('.') })}>
								<span class="visually-hidden">{open ? 'Close' : 'Open up'} the {r.common_name} from {when(r)}</span>
								<span class="chev" class:up={open}><Icon name="chevDown" size={18} /></span>
							</button>
						</div>
					</div>
					{#if open}
						<div class="inside" id="rec-{r.id}">
							<Spectrogram src={r.clip.url} height={120} axis menu info={r.clip} detection={r.id} {formats} label="{r.common_name}, {when(r)}" />
							<div class="ways">
								{#if canPin}
									<button class="btn btn-line sm" type="button" onclick={() => pin([r.id], !r.clip.pinned)} aria-pressed={r.clip.pinned} title="A pinned recording is never tidied away.">
										<Icon name="pin" size={15} /><span>{r.clip.pinned ? 'Unpin' : 'Pin'}<span class="visually-hidden">{' '}the {r.common_name} from {when(r)}</span></span>
									</button>
									<button class="btn btn-line sm" type="button" onclick={() => askBird(r)}>
										<Icon name="birds" size={15} /><span>It’s a different bird…<span class="visually-hidden">{' '}(the {r.common_name} from {when(r)})</span></span>
									</button>
								{/if}
								<a class="more-link" href="/detections/{r.id}"><span>Open the detection<span class="visually-hidden">{' '}of the {r.common_name} from {when(r)}</span></span><Icon name="arrowRight" size={15} /></a>
								{#if canDelete}
									<button class="btn btn-danger sm apart" type="button" onclick={() => remove([r.id])}>
										<Icon name="trash" size={15} /><span>Delete<span class="visually-hidden">{' '}the {r.common_name} from {when(r)}</span>…</span>
									</button>
								{/if}
							</div>
						</div>
					{/if}
				</li>
			{/each}
		</ul>
		{#if next}
			<button class="btn btn-line further" type="button" onclick={loadMore} disabled={more}>{more ? 'Loading…' : 'Show more'}</button>
		{/if}
	{/if}
{:else if view === 'birds'}
	{#if !birds.length}
		<section class="card empty"><h2 class="section-title">No recordings yet</h2><p>Birds appear here once the station has kept a recording of them.</p></section>
	{:else}
		<div class="order-row">
			<select class="choice" aria-label="Order" value={birdSort} onchange={(e) => set({ order: e.currentTarget.value })}>
				<option value="name">A to Z</option>
				<option value="count">Most recordings first</option>
				<option value="room">Most room taken first</option>
				<option value="clearest">Clearest first</option>
				<option value="recent">Most recent first</option>
			</select>
		</div>
		<ul class="bird-grid">
			{#each sortedBirds as b (b.species_id)}
				<li>
					<a class="bird card" href="/recordings?bird={b.species_id}">
						<BirdArt sci={b.sci_name} size={64} radius={16} />
						<span class="bird-text">
							<span class="name bird-name">{b.common_name}</span>
							<span class="meta">{plural(b.recordings, 'recording')} · {bytes(b.bytes)}</span>
							<span class="meta">Latest {shortDate(new Date(b.last_utc_ms).toLocaleDateString('en-CA', { timeZone: tz }))}</span>
							<span class="meta clearest">Clearest <Meter conf={b.best_conf} word={confidenceWord(b.best_conf)} size="sm" /></span>
						</span>
					</a>
				</li>
			{/each}
		</ul>
	{/if}
{:else if error}
	<p class="card empty">Couldn’t load the days: {error}</p>
{:else if !days.length}
	<section class="card empty"><h2 class="section-title">No recordings yet</h2><p>Days appear here once the station has kept a recording.</p></section>
{:else}
	{#each months as m (m.month)}
		<section class="month" aria-label={monthYear(`${m.month}-01`)}>
			<h2 class="section-title">{monthYear(`${m.month}-01`)}</h2>
			<ul class="day-list card">
				{#each m.days as d (d.local_date)}
					<li>
						<a class="day" href="/recordings?from={d.local_date}&to={d.local_date}">
							<span class="day-name">{longDate(d.local_date)}</span>
							<span class="meta">{plural(d.recordings, 'recording')} of {plural(d.species, 'bird')}</span>
							<Icon name="chevRight" size={16} />
						</a>
					</li>
				{/each}
			</ul>
		</section>
	{/each}
	{#if daysNext}<button class="btn btn-line further" type="button" onclick={() => loadDays(daysNext ?? undefined)}>Earlier days</button>{/if}
{/if}

<!-- What was just done, and what can be done with the ticked rows, come to the reader: they stay
     at the foot of the window, so the list never moves under a hand. -->
<!-- (While it waits for an answer, what floats over the page, like the card for a new bird, keeps
     out of its way: data-asking. The card watches for that word being set, so the tray itself is
     always in the page, and empty when there is nothing to say.) -->
<div class="tray" class:up={!!notice || ticked} data-asking={ticked || notice?.undo ? '' : undefined}>
	{#if notice}
		<p class="notice" role="status">
			<span>{notice.text}</span>
			{#if notice.undo}<button class="btn btn-line sm" type="button" onclick={takeBack}><Icon name="undo" size={14} />Undo</button>{/if}
			<button class="dismiss" type="button" onclick={() => (notice = null)} aria-label="Dismiss"><Icon name="x" size={15} /></button>
		</p>
	{/if}
	{#if ticked}
		<div class="bulk" role="region" aria-label="What to do with the selected recordings">
			<span class="bulk-count">{plural(selected.size, 'recording')} selected</span>
			<div class="bulk-ways">
				{#if canPin}
					<button class="btn btn-line sm" type="button" onclick={() => pin(chosen, true)}><Icon name="pin" size={14} />Pin</button>
					<button class="btn btn-line sm" type="button" onclick={() => pin(chosen, false)}>Unpin</button>
				{/if}
				{#if canZip}<a class="btn btn-line sm" href={zipUrl} download><Icon name="download" size={14} /><span>Download<span class="zip">{' '}(ZIP)</span></span></a>{/if}
				{#if canDelete}<button class="btn btn-danger sm" type="button" onclick={() => remove(chosen)}><Icon name="trash" size={14} />Delete…</button>{/if}
			</div>
			<button class="btn btn-quiet sm" type="button" onclick={() => (selected = new Set())}>Clear</button>
		</div>
	{/if}
</div>

<DeleteChoice bind:open={deleteOpen} count={deleting.length} busy={deleteBusy} onconfirm={reallyRemove} />

<BirdPicker
	bind:open={pickerOpen}
	title="Which bird is it?"
	lead={changing ? `BirdNET called this a ${changing.common_name}. Choose what it really was; its answer is kept alongside yours.` : ''}
	exclude={changing?.sci_name ?? ''}
	onchoose={changeBird}
/>

<style>
	/* Which recordings: the quick choices as pills, the finer ones in a row under them. */
	.filters {
		display: flex;
		flex-direction: column;
		gap: 12px;
		margin-bottom: 18px;
	}
	.which {
		align-items: center;
	}
	.which .rule {
		width: 1px;
		height: 22px;
		margin: 0 4px;
		background: var(--line-2);
	}
	.fold {
		display: none;
		align-self: flex-start;
	}
	.chev {
		display: inline-flex;
		transition: transform 0.16s ease;
	}
	.chev.up {
		transform: rotate(180deg);
	}
	.finer,
	.order-row {
		display: flex;
		align-items: center;
		gap: 8px;
		flex-wrap: wrap;
	}
	.order-row {
		justify-content: flex-end;
		margin-bottom: 16px;
	}
	.choice {
		height: 36px;
		max-width: 100%;
		padding: 0 12px;
		border: 1px solid var(--line-2);
		border-radius: 999px;
		background: var(--surface);
		color: var(--ink-2);
		font: inherit;
		font-size: 13.5px;
		font-weight: 600;
	}
	.choice:hover {
		border-color: var(--ink-3);
		color: var(--ink);
	}
	/* A filter that is narrowing the list says so. */
	.choice.set {
		border-color: var(--moss);
		background: var(--moss-soft);
		color: var(--moss-ink);
	}
	select.choice {
		max-width: 260px;
		cursor: pointer;
	}
	.dated {
		display: inline-flex;
		align-items: center;
		gap: 8px;
		font-size: 13.5px;
		font-weight: 600;
		color: var(--ink-3);
	}
	.order {
		margin-left: auto;
	}
	.filter-foot {
		display: flex;
		align-items: center;
		gap: 6px 18px;
		flex-wrap: wrap;
		font-size: 13.5px;
		color: var(--ink-2);
	}
	.matching {
		font-weight: 600;
		color: var(--ink);
	}
	.filter-foot a,
	.filter-foot button {
		padding: 0;
		border: 0;
		background: none;
		font-weight: 600;
		color: var(--moss-ink);
		text-decoration: underline;
		text-underline-offset: 3px;
	}

	/* The list: one card, a row to a recording. */
	.list {
		list-style: none;
		margin: 0;
		padding: 0;
	}
	.rec + .rec {
		border-top: 1px solid var(--line);
	}
	/* (The card doesn't clip its rows, so a recording's menu can open past its foot: the first and
	   last rows take the card's corners themselves.) */
	.rec:first-child {
		border-top-left-radius: calc(var(--radius-lg) - 1px);
		border-top-right-radius: calc(var(--radius-lg) - 1px);
	}
	.rec:last-child {
		border-bottom-left-radius: calc(var(--radius-lg) - 1px);
		border-bottom-right-radius: calc(var(--radius-lg) - 1px);
	}
	.rec.picked {
		background: var(--moss-soft);
	}
	.line {
		display: grid;
		grid-template-columns: auto minmax(0, 1.2fr) minmax(0, 1fr) auto;
		align-items: center;
		gap: 16px;
		min-height: 68px;
		padding: 10px 14px 10px 20px;
	}
	/* (For someone who can't select: the same row without its tick.) */
	.line.unticked {
		grid-template-columns: minmax(0, 1.2fr) minmax(0, 1fr) auto;
	}
	.tick {
		display: grid;
		place-items: center;
		width: 28px;
		height: 44px;
		cursor: pointer;
	}
	.tick input {
		width: 18px;
		height: 18px;
		accent-color: var(--moss);
		cursor: pointer;
	}
	.who {
		display: flex;
		align-items: center;
		gap: 14px;
		min-width: 0;
		color: inherit;
	}
	.who-text {
		display: flex;
		flex-direction: column;
		gap: 2px;
		min-width: 0;
	}
	.name {
		font-size: 18px;
		line-height: 1.2;
		overflow-wrap: anywhere;
	}
	.who:hover .name {
		text-decoration: underline;
		text-underline-offset: 3px;
	}
	.when {
		font-size: 13px;
		color: var(--ink-3);
	}
	.sure {
		display: flex;
		align-items: center;
		gap: 8px 12px;
		flex-wrap: wrap;
		min-width: 0;
	}
	.ends {
		display: flex;
		align-items: center;
		gap: 6px;
	}
	.opener {
		display: grid;
		place-items: center;
		width: 44px;
		height: 44px;
		border: 0;
		border-radius: 50%;
		background: none;
		color: var(--ink-3);
	}
	.opener:hover,
	.opener[aria-expanded='true'] {
		background: var(--sunken);
		color: var(--ink);
	}
	.rec.picked .opener:hover,
	.rec.picked .opener[aria-expanded='true'] {
		background: var(--surface);
	}
	/* A row opened up: the recording's picture, then what can be done with it. */
	.inside {
		display: flex;
		flex-direction: column;
		gap: 12px;
		padding: 2px 20px 18px;
	}
	.ways {
		display: flex;
		align-items: center;
		gap: 8px 10px;
		flex-wrap: wrap;
	}
	.ways .btn[aria-pressed='true'] {
		background: var(--moss-soft);
		border-color: transparent;
		color: var(--moss-ink);
	}
	.ways .more-link {
		margin-left: 8px;
	}
	.ways .apart {
		margin-left: auto;
	}
	.further {
		display: flex;
		margin: 18px auto 0;
	}

	.empty {
		display: flex;
		flex-direction: column;
		gap: 8px;
		padding: 28px;
		font-size: 15px;
		line-height: 1.5;
		color: var(--ink-2);
	}
	.empty h2 {
		color: var(--ink);
	}

	/* By bird. */
	.bird-grid {
		list-style: none;
		margin: 0;
		padding: 0;
		display: grid;
		grid-template-columns: repeat(auto-fill, minmax(290px, 1fr));
		gap: 14px;
	}
	.bird {
		display: flex;
		align-items: center;
		gap: 16px;
		height: 100%;
		padding: 16px 18px;
		color: inherit;
		transition: border-color 0.16s ease;
	}
	.bird:hover,
	.day:hover {
		border-color: var(--ink-3);
	}
	.bird-text {
		display: flex;
		flex-direction: column;
		gap: 3px;
		min-width: 0;
	}
	.meta {
		font-size: 13.5px;
		color: var(--ink-3);
	}
	.clearest {
		display: inline-flex;
		align-items: center;
		gap: 8px;
		flex-wrap: wrap;
	}

	/* By day: a card to a month, a row to a day. */
	.month + .month {
		margin-top: 28px;
	}
	.month h2 {
		margin-bottom: 12px;
	}
	.day-list {
		list-style: none;
		margin: 0;
		padding: 0;
		overflow: hidden;
	}
	.day-list li + li {
		border-top: 1px solid var(--line);
	}
	.day {
		display: flex;
		align-items: center;
		gap: 16px;
		min-height: 52px;
		padding: 8px 16px 8px 20px;
		color: inherit;
	}
	.day:hover {
		background: var(--sunken);
	}
	.day-name {
		flex: 1;
		min-width: 0;
		font-size: 15px;
		font-weight: 600;
	}
	.day :global(svg) {
		flex: none;
		color: var(--ink-3);
	}

	/* What was just done, and what to do with the ticked rows: at the foot of the window, above the
	   app's player (and on a phone above its tabs), resting under the list at the page's end. */
	.tray {
		position: sticky;
		bottom: max(16px, calc(var(--player-room) + 4px));
		z-index: 5;
		display: none;
		flex-direction: column;
		gap: 8px;
		margin-top: 16px;
	}
	.tray.up {
		display: flex;
	}
	.notice,
	.bulk {
		display: flex;
		align-items: center;
		gap: 8px 10px;
		flex-wrap: wrap;
		padding: 10px 12px 10px 18px;
		border-radius: var(--radius);
		box-shadow: var(--shadow-lg);
		font-size: 14.5px;
	}
	.notice {
		background: var(--deep);
		color: var(--on-deep);
		font-weight: 500;
	}
	.notice span {
		flex: 1 1 140px;
		min-width: 0;
		overflow-wrap: anywhere;
	}
	.dismiss {
		display: grid;
		place-items: center;
		width: 36px;
		height: 36px;
		border: 0;
		border-radius: 50%;
		background: none;
		color: var(--on-deep-2);
	}
	.dismiss:hover {
		color: var(--on-deep);
	}
	.bulk {
		border: 1px solid var(--line-2);
		background: var(--surface);
	}
	.bulk-count {
		flex: 1 1 160px;
		font-weight: 650;
	}
	.bulk-ways {
		display: flex;
		align-items: center;
		gap: 8px;
		flex-wrap: wrap;
	}

	@media (max-width: 760px) {
		/* The pills stay in one row and slide sideways; the finer filters fold away. */
		.which {
			flex-wrap: nowrap;
			overflow-x: auto;
			overflow-y: hidden;
			scrollbar-width: none;
		}
		.which > * {
			flex: none;
		}
		.which button {
			height: 44px;
		}
		.fold {
			display: inline-flex;
			height: 44px;
		}
		.finer {
			display: none;
		}
		.finer.open {
			display: grid;
			grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
			gap: 10px;
		}
		.finer.open .choice {
			width: 100%;
			max-width: none;
			height: 44px;
		}
		.dated {
			flex-direction: column;
			align-items: stretch;
			gap: 4px;
		}
		.order {
			grid-column: 1 / -1;
			margin-left: 0;
		}
		.order-row .choice {
			height: 44px;
		}
		.line {
			grid-template-columns: auto minmax(0, 1fr) auto;
			gap: 4px 10px;
			padding: 10px 8px 10px 10px;
		}
		.who {
			gap: 12px;
		}
		.name {
			font-size: 17px;
		}
		/* How sure sits under the name, in the same column. */
		.sure {
			grid-column: 2;
			grid-row: 2;
			padding-left: 56px;
		}
		.ends {
			grid-column: 3;
			grid-row: 1 / span 2;
			gap: 2px;
		}
		.line.unticked {
			grid-template-columns: minmax(0, 1fr) auto;
		}
		.unticked .sure {
			grid-column: 1;
		}
		.unticked .ends {
			grid-column: 2;
		}
		.inside {
			padding: 2px 12px 16px;
		}
		.ways .btn {
			height: 44px;
		}
		.ways .more-link {
			min-height: 44px;
			margin-left: 0;
		}
		.day {
			flex-wrap: wrap;
			gap: 2px 12px;
			padding: 10px 12px 10px 16px;
		}
		.day-name {
			flex-basis: calc(100% - 30px);
		}
		/* In the heading, the way to the deleted ones is a plain link beside the three views. */
		.deleted {
			height: 44px;
			padding: 0 4px;
			border-color: transparent;
			background: none;
			color: var(--moss-ink);
		}
		.deleted :global(svg) {
			display: none;
		}
		/* The ticked rows' bar in two lines: how many (and "Clear"), then what to do with them. */
		.bulk {
			display: grid;
			grid-template-columns: minmax(0, 1fr) auto;
			padding: 10px 12px 12px 16px;
		}
		.bulk-ways {
			grid-column: 1 / -1;
			grid-row: 2;
			flex-wrap: nowrap;
			gap: 6px;
		}
		.bulk .btn,
		.notice .btn {
			height: 44px;
		}
		.bulk-ways .btn {
			padding: 0 12px;
		}
		.bulk-ways :global(svg) {
			display: none;
		}
		.zip {
			position: absolute;
			width: 1px;
			height: 1px;
			overflow: hidden;
			clip-path: inset(50%);
			white-space: nowrap;
		}
	}
	@media (max-width: 1023px) {
		.tray {
			bottom: calc(82px + env(safe-area-inset-bottom) + var(--player-room));
		}
	}
	/* What the label means, where only the labelled ones are shown. */
	.labels-say {
		max-width: 88ch;
		padding: 10px 14px;
		border-radius: 12px;
		background: var(--ember-soft);
		font-size: 14px;
		line-height: 1.45;
	}
	.labels-say a {
		font-weight: 600;
		white-space: nowrap;
		text-decoration: underline;
		text-underline-offset: 2px;
	}
</style>
