<script lang="ts">
	import { onMount, untrack } from 'svelte';
	import { goto } from '$app/navigation';
	import BirdArt from '$components/BirdArt.svelte';
	import Icon from '$components/Icon.svelte';
	import { choices } from '$lib/address.svelte';
	import { api, type BirdsHeard, type BirdsPeriod, type FoundBird, type Movement, type SpeciesItem, type SpeciesList } from '$lib/api';
	import { notOnList } from '$lib/search';
	import { saveCsv, stamp, toCsv } from '$lib/csv';
	import { fold, monthYear, number, plural, shiftDate, shortDate, time } from '$lib/format';
	import { presenceLabel } from '$lib/presence';
	import { tips } from '$lib/tip';
	import { auth } from '$lib/auth.svelte';
	import { station } from '$lib/station.svelte';

	const SHOWS = ['all', 'week', 'new', 'confirmed', 'unconfirmed', 'once', 'night', 'favorites'] as const;
	type Show = (typeof SHOWS)[number];
	const SORTS = ['count', 'recent', 'first', 'name'] as const;
	type Sort = (typeof SORTS)[number];
	const SPANS = ['any', '24h', '7d', '30d', '90d', '1y'] as const;
	type Span = (typeof SPANS)[number];
	/** The stretch of time the page is about: every bird ever heard, or only those heard lately. */
	const PERIODS: { key: Span; label: string; said: string }[] = [
		{ key: 'any', label: 'Any time', said: '' },
		{ key: '24h', label: 'Last 24 hours', said: 'in the last 24 hours' },
		{ key: '7d', label: 'Last 7 days', said: 'in the last 7 days' },
		{ key: '30d', label: 'Last 30 days', said: 'in the last 30 days' },
		{ key: '90d', label: 'Last 90 days', said: 'in the last 90 days' },
		{ key: '1y', label: 'Last 12 months', said: 'in the last 12 months' }
	];
	/** How many birds are shown before "Show all". */
	const FIRST = 24;

	// Which birds, heard when, in what order, the find box and whether the whole list is open: all
	// in the address (lib/address.svelte.ts), so Back returns to the list as it was left and a link
	// can open it filtered ("/birds?show=new"). Most heard first: the yard's regulars at the top.
	const c = choices({ show: 'all' as Show, heard: 'any' as Span, sort: 'count' as Sort, q: '', all: false as boolean }, { show: SHOWS, heard: SPANS, sort: SORTS });
	const show = $derived(c.value.show);
	const period = $derived(c.value.heard);
	const sort = $derived(c.value.sort);
	const query = $derived(c.value.q);

	let list = $state<SpeciesList | null>(null);
	// Which birds are new or back comes from Insights → Seasons (where the comings and goings
	// themselves are told), so the “New and returning” filter here and Insights always agree.
	let movement = $state<Movement | null>(null);
	let error = $state<string | null>(null);
	/** What each bird did in the chosen stretch (nothing while it is "any time", or still on its way). */
	let heard = $state<BirdsHeard | null>(null);
	let search = $state<HTMLInputElement | null>(null);
	// Typed into the find box, a name also finds birds that aren't on the list: any bird the BirdNET
	// model knows, each said to be not heard here yet (or heard, not counted). They stand under the
	// station's own, never among them. (For anyone with an account.)
	const OTHERS = 6;
	let others = $state<FoundBird[]>([]);
	let asking = 0;
	let soon: ReturnType<typeof setTimeout> | null = null;
	let opening = $state<string | null>(null);
	$effect(() => {
		const text = query.trim();
		const may = auth.can('viewer');
		if (soon) clearTimeout(soon);
		const mine = ++asking;
		if (!may || text.length < 2) {
			others = [];
			return;
		}
		soon = setTimeout(() => {
			api.searchBirds(text).then(
				(found) => {
					if (mine === asking) others = found.items.filter((b) => !b.heard_here).slice(0, OTHERS);
				},
				() => {}
			);
		}, 200);
	});
	/** Open a bird that isn't on the list: one never heard is given its page first. */
	async function open(b: FoundBird) {
		if (opening) return;
		opening = b.sci_name;
		try {
			const id = b.species_id ?? (await api.lookUpBird(b.sci_name)).species_id;
			await goto(`/birds/${id}`);
		} catch {
			toast = `Couldn’t open the ${b.common_name}. Try again.`;
			setTimeout(() => (toast = null), 4000);
		} finally {
			opening = null;
		}
	}
	// Under "Identified by BirdNET": the birds said yes to just now. Each stays where it is, with its Undo,
	// until the list is left.
	let said = $state<Record<number, 'saving' | 'yes' | 'undoing'>>({});
	let toast = $state<string | null>(null);

	onMount(() => {
		// Links from before the choices had these names ("?filter=…", "?period=…") still open the same list.
		const old = new URLSearchParams(location.search);
		if (old.has('filter') || old.has('period')) {
			const was = old.get('filter') ?? '';
			if (was === 'possible') {
				// Birds that don't count are in Review now, under "Set aside".
				void goto('/review/set-aside', { replaceState: true });
				return;
			}
			const now = ({ arrivals: 'new', check: 'unconfirmed', unchecked: 'unconfirmed' } as Record<string, string>)[was] ?? was;
			const stretch = old.get('period') ?? '';
			old.delete('filter');
			old.delete('period');
			if ((SHOWS as readonly string[]).includes(now) && now !== 'all') old.set('show', now);
			if ((SPANS as readonly string[]).includes(stretch) && stretch !== 'any') old.set('heard', stretch);
			const text = old.toString();
			void goto(`/birds${text ? `?${text}` : ''}`, { replaceState: true, noScroll: true, keepFocus: true });
		}
		api.species().then(
			(v) => (list = v),
			(e) => (error = e instanceof Error ? e.message : String(e))
		);
		api.movement().then(
			(v) => (movement = v),
			() => {}
		);
		const onKey = (e: KeyboardEvent) => {
			const typing = e.target instanceof HTMLElement && e.target.closest('input, textarea, select');
			if (e.key === '/' && !typing) {
				e.preventDefault();
				search?.focus();
			}
		};
		window.addEventListener('keydown', onKey);
		return () => window.removeEventListener('keydown', onKey);
	});

	// The stretch of time: ask the station what each bird did in it.
	$effect(() => {
		const p = period;
		untrack(() => {
			if (p === 'any') {
				heard = null;
				return;
			}
			api.birdsHeard(p as BirdsPeriod).then(
				(v) => {
					if (period === p) heard = v;
				},
				(e) => {
					if (period === p) error = e instanceof Error ? e.message : String(e);
				}
			);
		});
	});

	function say(message: string) {
		toast = message;
		setTimeout(() => {
			if (toast === message) toast = null;
		}, 2600);
	}

	const tz = $derived(station.tz);
	const canSay = $derived(auth.can('member'));
	const byPeriod = $derived(period !== 'any' && heard?.period === period ? new Map(heard.birds.map((b) => [b.species_id, b])) : null);
	/** Still waiting to hear what the birds did in the stretch just chosen. */
	const waiting = $derived(period !== 'any' && !byPeriod);
	// Every bird, or only those heard in the stretch.
	const items = $derived((list?.items ?? []).filter((s) => !byPeriod || byPeriod.has(s.species_id)));
	/** A bird's numbers for the stretch being shown. */
	const numbers = (s: SpeciesItem) => {
		const p = byPeriod?.get(s.species_id);
		return p ? { events: p.events, days: p.days, best: p.best_conf, first: p.first_utc_ms, last: p.last_utc_ms } : { events: s.events, days: s.days, best: s.best_conf, first: null, last: s.last_utc_ms };
	};
	const span = $derived(PERIODS.find((p) => p.key === period)?.said ?? '');
	const arrivalById = $derived(new Map((movement?.arrivals ?? []).map((a) => [a.species_id, a])));
	const goneById = $derived(new Map((movement?.departed ?? []).map((g) => [g.species_id, g])));

	const tests: Record<Show, (s: SpeciesItem) => boolean> = {
		all: () => true,
		week: (s) => s.days_last_7 > 0,
		new: (s) => arrivalById.has(s.species_id),
		confirmed: (s) => s.confirmed,
		unconfirmed: (s) => !s.confirmed,
		once: (s) => s.days === 1,
		night: (s) => s.night,
		favorites: (s) => s.favorite
	};
	const pillDefs: { key: Show; label: string }[] = [
		{ key: 'all', label: 'All' },
		{ key: 'week', label: 'This week' },
		{ key: 'new', label: 'New and returning' },
		{ key: 'confirmed', label: 'Confirmed by you' },
		{ key: 'unconfirmed', label: 'Identified by BirdNET' },
		{ key: 'once', label: 'Heard once' },
		{ key: 'night', label: 'Night' },
		{ key: 'favorites', label: 'Favorites' }
	];
	// A group with no bird in it isn't offered (unless it is the one being shown).
	const pills = $derived(pillDefs.map((p) => ({ ...p, n: items.filter(tests[p.key]).length })).filter((p) => p.key === show || p.key === 'all' || p.n > 0));
	/**
	 * "Identified by BirdNET" (the birds nobody has said yes to; the owner's name for it) is where several birds can be confirmed quickly, one press each.
	 */
	const quick = $derived(show === 'unconfirmed' && canSay);

	const shown = $derived.by(() => {
		const q = fold(query.trim());
		// (A bird said yes to just now stays in "Identified by BirdNET" until the list is left, so its Undo does.)
		const out = items.filter((s) => (tests[show](s) || (show === 'unconfirmed' && said[s.species_id] !== undefined)) && (!q || fold(s.common_name).includes(q) || fold(s.sci_name).includes(q)));
		const by: Record<Sort, (a: SpeciesItem, b: SpeciesItem) => number> = {
			recent: (a, b) => b.last_utc_ms - a.last_utc_ms,
			count: (a, b) => numbers(b).events - numbers(a).events,
			first: (a, b) => b.first_date.localeCompare(a.first_date) || b.last_utc_ms - a.last_utc_ms,
			name: (a, b) => a.common_name.localeCompare(b.common_name)
		};
		return out.sort(by[sort]);
	});
	const visible = $derived(c.value.all ? shown : shown.slice(0, FIRST));

	// The line the page opens with: how many birds, and since when. It is short on purpose (no
	// paragraph where the page opens): how many a person has confirmed is on
	// the filter of that name, and the birds that wait stand apart on a pill of their own, since
	// they are not among the ones counted here.
	const summary = $derived.by(() => {
		if (!list) return null;
		if (period !== 'any') return byPeriod ? { text: `${plural(items.length, 'species', 'species')} heard ${span}, of ${number(list.total)} in all.`, waits: 0 } : null;
		const since = list.first_listening_date ? ` since ${monthYear(list.first_listening_date)}` : '';
		return { text: `${plural(list.total, 'species', 'species')}${since}`, waits: canSay ? list.waiting : 0 };
	});

	// On a phone the groups run off the side of the screen: the chosen one is brought into view
	// (a link from another page may have chosen it).
	let pillRow = $state<HTMLElement>();
	$effect(() => {
		void show;
		void pills.length;
		const on = pillRow?.querySelector<HTMLElement>('button.on');
		if (!pillRow || !on || pillRow.scrollWidth <= pillRow.clientWidth) return;
		const from = on.getBoundingClientRect().left - pillRow.getBoundingClientRect().left;
		pillRow.scrollLeft += from - (pillRow.clientWidth - on.offsetWidth) / 2;
	});

	/** Another group of birds: from its top, with nothing carried over from the last one. */
	function choose(key: Show) {
		said = {};
		c.set({ show: key, all: false });
	}

	/** "Yes, I have this bird": your word on the whole bird, with nothing to listen to. */
	async function sayYes(s: SpeciesItem) {
		if (said[s.species_id]) return;
		said[s.species_id] = 'saving';
		try {
			await api.setVerdict(s.species_id, 'here');
			s.confirmed = true;
			said[s.species_id] = 'yes';
		} catch {
			delete said[s.species_id];
			say('Couldn’t save that. Is the station online?');
		}
	}

	async function takeBack(s: SpeciesItem) {
		if (said[s.species_id] !== 'yes') return;
		said[s.species_id] = 'undoing';
		try {
			await api.clearVerdict(s.species_id);
			s.confirmed = false;
			delete said[s.species_id];
		} catch {
			said[s.species_id] = 'yes';
			say('Couldn’t undo that. Is the station online?');
		}
	}

	/** The birds on the page, in its order, as a spreadsheet: what is shown is what is saved. */
	function exportCsv() {
		if (!list) return;
		const rows: (string | number)[][] = [['Common name', 'Scientific name', 'Detections', 'Days heard', 'Clearest score', 'First heard', 'Last heard', 'Confirmed by you']];
		for (const s of shown) {
			const n = numbers(s);
			// Over all time a bird's first day is known, not the minute.
			rows.push([s.common_name, s.sci_name, n.events, n.days, n.best.toFixed(2), n.first === null ? s.first_date : stamp(n.first, tz), stamp(n.last, tz), s.confirmed ? 'yes' : 'no']);
		}
		saveCsv(`birds-${period === 'any' ? 'all-time' : period}-${list.today}.csv`, toCsv(rows));
	}

	/** What each card says of its bird beyond its name: a word when it is news, and one line of when. */
	function told(s: SpeciesItem, today: string) {
		const status = presenceLabel(s, s.last_date, { arrival: arrivalById.get(s.species_id), gone: goneById.get(s.species_id) });
		// New here, first confirmed, back after a while: Seasons' calls, in gold.
		const news = status.tone === 'ember' ? status.text : '';
		const near = s.last_date === today ? 'Heard today' : s.last_date === shiftDate(today, -1) ? 'Heard yesterday' : '';
		let when = near ? `${near}, ${time(s.last_utc_ms, tz)}` : `Last heard ${shortDate(s.last_date)}`;
		if (status.tone === 'quiet' && goneById.has(s.species_id)) when = `${status.text} · last heard ${shortDate(s.last_date)}`;
		else if (!s.heard_today && s.days_last_7 > 0) when += ` · ${s.days_last_7} of the last 7 days`;
		return { news, when };
	}

	// Which month each week of the year falls in, by its middle day (weeks run from January 1).
	const monthOfWeek = $derived.by(() => {
		const year = list?.year ?? new Date().getFullYear();
		return Array.from({ length: 52 }, (_, i) => new Date(Date.UTC(year, 0, 4 + i * 7)).getUTCMonth());
	});
	/**
	 * A bird's year as twelve bars: in each month, the share of the days the station listened that
	 * it was heard on. A month the station didn't listen in (or still to come) is a faint stub.
	 */
	function year(s: SpeciesItem) {
		const heardDays = Array(12).fill(0);
		const listened = Array(12).fill(0);
		monthOfWeek.forEach((m, i) => {
			heardDays[m] += s.weeks[i] ?? 0;
			listened[m] += list?.listening_weeks[i] ?? 0;
		});
		const yearNow = list?.year ?? new Date().getFullYear();
		return heardDays.map((days, m) => {
			const month = new Date(Date.UTC(yearNow, m, 1)).toLocaleDateString(undefined, { timeZone: 'UTC', month: 'long', year: 'numeric' });
			if (!listened[m]) return { h: 3, cls: 'off', said: `Not listening\n${month}` };
			const share = Math.min(1, days / listened[m]);
			return days
				? { h: 5 + share * 21, cls: 'on', said: `Heard on ${share >= 0.995 ? 'every day' : `about ${Math.max(1, Math.round(share * 100))}% of days`}\n${month}` }
				: { h: 3, cls: '', said: `Not heard\n${month}` };
		});
	}
</script>

<svelte:head><title>Birds · Wrennie</title></svelte:head>

<header class="page-top">
	<div>
		<h1 class="page-title">Birds</h1>
		{#if summary}
			<p class="lede">
				{summary.text}
				{#if summary.waits}<a class="waits" href="/review">{number(summary.waits)} more {summary.waits === 1 ? 'needs' : 'need'} your yes<Icon name="arrowRight" size={14} /></a>{/if}
			</p>
		{/if}
	</div>
	<div class="page-tools">
		<button class="btn btn-line" type="button" onclick={exportCsv} disabled={!shown.length || waiting} title="Save the birds shown here as a spreadsheet (CSV)">
			<Icon name="download" size={16} />Export
		</button>
	</div>
</header>

{#if error}
	<p class="card word">Couldn’t load the birds: {error}</p>
{:else if !list}
	<div class="birds" aria-hidden="true">
		{#each Array(8) as _, i (i)}<div class="skeleton waiting-card"></div>{/each}
	</div>
{:else if list.total === 0}
	<section class="card none">
		<h2 class="section-title">No birds yet</h2>
		<p>Once the station hears its first bird, its page appears here, and grows into a record of your yard through the seasons.</p>
		{#if canSay && list.waiting}
			<p><a class="more-link" href="/review">{plural(list.waiting, 'bird')} heard so far {list.waiting === 1 ? 'waits' : 'wait'} for your yes<Icon name="arrowRight" size={15} /></a></p>
		{/if}
	</section>
{:else}
	<div class="finder">
		<label class="find">
			<Icon name="search" size={18} />
			<input
				bind:this={search}
				value={query}
				type="search"
				placeholder="Find a bird"
				aria-label="Find a bird"
				oninput={(e) => c.set({ q: e.currentTarget.value, all: false }, { soon: true })}
			/>
			<kbd aria-hidden="true">/</kbd>
		</label>
		<label class="choose" style:--word="68px">
			<span>Heard</span>
			<select value={period} aria-label="Heard when" onchange={(e) => c.set({ heard: e.currentTarget.value as Span, all: false })}>
				{#each PERIODS as p (p.key)}<option value={p.key}>{p.label}</option>{/each}
			</select>
		</label>
		<label class="choose" style:--word="56px">
			<span>Sort</span>
			<select value={sort} aria-label="Sort birds" onchange={(e) => c.set({ sort: e.currentTarget.value as Sort })}>
				<option value="count">Most heard</option>
				<option value="recent">Latest heard</option>
				<option value="first">Newest to your list</option>
				<option value="name">A to Z</option>
			</select>
		</label>
	</div>

	<div class="pills" role="group" aria-label="Filter birds" bind:this={pillRow}>
		{#each pills as p (p.key)}
			<button class:on={show === p.key} aria-pressed={show === p.key} onclick={() => choose(p.key)}>
				<span>{p.label}</span><span class="count mono">{p.n}</span>
			</button>
		{/each}
	</div>

	{#if quick && shown.length}
		<p class="aside-note">These all count already. If you know you have a bird, say so here: there’s nothing to listen to.</p>
	{/if}

	{#if waiting}
		<div class="birds" aria-hidden="true">
			{#each Array(4) as _, i (i)}<div class="skeleton waiting-card"></div>{/each}
		</div>
	{:else if shown.length === 0}
		<p class="card word">
			{#if query}No birds {others.length ? 'on your list ' : ''}match “{query}”{period !== 'any' ? ` ${span}` : ''}.
			{:else if period !== 'any' && show === 'all'}No birds were heard {span}.
			{:else if show === 'unconfirmed'}You’ve confirmed every bird{period !== 'any' ? ` heard ${span}` : ' on your list'}.
			{:else}No birds in this group{period !== 'any' ? ` ${span}` : ' yet'}.{/if}
			<button class="link" onclick={() => ((said = {}), c.set({ q: '', show: 'all', heard: 'any', all: false }))}>Show all birds</button>
		</p>
	{:else}
		<div class="birds">
			{#each visible as s (s.species_id)}
				{@const t = told(s, list.today)}
				{@const n = numbers(s)}
				<article class="bird card">
					<div class="art"><BirdArt sci={s.sci_name} w={320} h={240} radius={0} fluid /></div>
					<div class="body">
						<div class="told">
							<p class="name-line">
								<a class="name bird-name" href="/birds/{s.species_id}">{s.common_name}</a>
								{#if s.favorite}<span class="fav" title="One of your favorites"><Icon name="starFilled" size={16} label="A favorite" /></span>{/if}
							</p>
							<span class="latin">{s.sci_name}</span>
							<p class="when">
								{#if s.heard_today}<span class="dot" aria-hidden="true"></span>{/if}
								<span>{t.when}</span>
							</p>
							{#if t.news || s.night}
								<p class="news">
									{#if t.news}<span class="chip {t.news === 'New here' ? 'chip-new' : 'chip-ember'}">{t.news}</span>{/if}
									{#if s.night}<span class="chip chip-quiet"><Icon name="moon" size={12} />Night bird</span>{/if}
								</p>
							{/if}
						</div>
						<div class="foot">
							<div class="tally">
								<span class="mark" class:yes={s.confirmed}>
									{#if s.confirmed}<Icon name="check" size={13} weight={2.4} />Confirmed by you{:else}Identified by BirdNET{/if}
								</span>
								<span class="nums">
									<span><strong class="mono">{number(n.events)}</strong> heard ·</span>
									<span><strong class="mono">{number(n.days)}</strong> {n.days === 1 ? 'day' : 'days'}</span>
								</span>
							</div>
							<!-- Its year, January to December: how often it was heard each month. (Each month has
							     the whole height of the chart to be pointed at. The chart stands over the card's
							     link so that it can be, and so a press on it opens the bird as the rest of the
							     card does.) -->
							<!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_static_element_interactions -->
							<div class="year" aria-hidden="true" use:tips onclick={() => goto(`/birds/${s.species_id}`)}>
								{#each year(s) as m, i (i)}<span class="month" data-tip={m.said}><i class={m.cls} style:height="{m.h}px"></i></span>{/each}
							</div>
						</div>
						{#if quick}
							{#if said[s.species_id] === 'yes' || said[s.species_id] === 'undoing'}
								<button class="btn btn-quiet sm say" type="button" disabled={said[s.species_id] === 'undoing'} onclick={() => takeBack(s)} aria-label="Undo: the {s.common_name} isn’t confirmed">
									<Icon name="undo" size={15} />Undo
								</button>
							{:else}
								<button class="btn btn-line sm say ask" type="button" disabled={said[s.species_id] === 'saving'} onclick={() => sayYes(s)} aria-label="Yes, I have this bird: {s.common_name}">
									<Icon name="check" size={15} weight={2.2} />Yes, I have this bird
								</button>
							{/if}
						{/if}
					</div>
				</article>
			{/each}
		</div>
		{#if !c.value.all && shown.length > FIRST}
			<button class="btn btn-line all" onclick={() => c.set({ all: true })}>
				Show all {shown.length} birds <Icon name="chevDown" size={16} />
			</button>
		{/if}
	{/if}

	{#if others.length && !waiting}
		<section class="others" aria-labelledby="others-title">
			<h2 class="overline" id="others-title">Not on your list</h2>
			<ul>
				{#each others as b (b.sci_name)}
					<li>
						<button class="other" type="button" disabled={opening !== null} onclick={() => open(b)}>
							<BirdArt sci={b.sci_name} size={44} radius={11} />
							<span class="who">
								<span class="bird-name">{b.common_name}</span>
								<span class="latin">{b.sci_name}</span>
							</span>
							<span class="chip chip-quiet">{notOnList(b)}</span>
							<Icon name="chevRight" size={17} />
						</button>
					</li>
				{/each}
			</ul>
		</section>
	{/if}
{/if}

{#if toast}<div class="toast" role="status">{toast}</div>{/if}

<style>
	/* Find, when and in what order: one line above the filters. */
	.finder {
		display: flex;
		align-items: center;
		gap: 10px;
		flex-wrap: wrap;
		margin-bottom: 12px;
	}
	.find,
	.choose {
		display: flex;
		align-items: center;
		gap: 10px;
		height: 44px;
		padding: 0 16px;
		border: 1px solid var(--line-2);
		border-radius: 999px;
		background: var(--surface);
		color: var(--ink-3);
	}
	.find {
		flex: 0 1 340px;
		min-width: 0;
		margin-right: auto;
	}
	.find:focus-within,
	.choose:focus-within {
		outline: 2px solid var(--moss);
		outline-offset: 1px;
		border-color: transparent;
	}
	.find input {
		flex: 1 1 auto;
		min-width: 0;
		border: 0;
		outline: 0;
		background: transparent;
		font-size: 14.5px;
		color: var(--ink);
	}
	.find input::placeholder {
		color: var(--ink-3);
	}
	kbd {
		padding: 1px 7px;
		border: 1px solid var(--line-2);
		border-radius: 6px;
		font-family: var(--sans);
		font-size: 11.5px;
		font-weight: 500;
		color: var(--ink-3);
	}
	/* The whole pill opens its list, its word and its edges too: the list itself is laid over all
	   of it, and the word ("Heard", "Sort") is drawn on top of that without taking the press. (The
	   word and the rim used to open nothing: only the middle did.) */
	.choose {
		position: relative;
		padding: 0;
		font-size: 13.5px;
	}
	.choose > span {
		position: absolute;
		left: 16px;
		top: 50%;
		transform: translateY(-50%);
		pointer-events: none;
	}
	.choose select {
		height: 100%;
		padding: 0 12px 0 var(--word);
		border: 0;
		border-radius: inherit;
		outline: 0;
		background: transparent;
		font-size: 14px;
		font-weight: 600;
		color: var(--ink);
		cursor: pointer;
	}
	/* (The link in the opening line stays in one piece.) */
	/* The birds that wait for a yes: not among the ones counted here, so set apart from them. */
	.waits {
		display: inline-flex;
		align-items: center;
		gap: 6px;
		margin-left: 8px;
		padding: 4px 12px;
		border-radius: 999px;
		background: var(--ember-soft);
		color: var(--ember);
		font-size: 14px;
		font-weight: 700;
		text-decoration: none;
		white-space: nowrap;
	}
	.waits:hover {
		text-decoration: underline;
	}
	.pills {
		margin-bottom: 16px;
	}
	/* What the buttons on the cards are for, said once above them. */
	/* Birds that aren't on the list, found by name: a short list under the station's own. */
	.others {
		margin-top: 28px;
	}
	.others ul {
		display: grid;
		gap: 8px;
		margin: 10px 0 0;
		padding: 0;
		list-style: none;
		max-width: 640px;
	}
	.other {
		display: grid;
		grid-template-columns: 44px minmax(0, 1fr) auto auto;
		align-items: center;
		gap: 14px;
		width: 100%;
		min-height: 62px;
		padding: 8px 14px 8px 9px;
		border: 1px solid var(--line);
		border-radius: 16px;
		background: var(--surface);
		color: var(--ink-3);
		font: inherit;
		text-align: left;
		cursor: pointer;
	}
	.other:hover:not(:disabled) {
		border-color: var(--line-2);
		box-shadow: var(--shadow-sm);
	}
	.other .who {
		display: flex;
		flex-direction: column;
		gap: 1px;
		min-width: 0;
		line-height: 1.25;
	}
	.other .bird-name {
		font-size: 18px;
		color: var(--ink);
	}
	.other .latin {
		font-size: 14px;
		color: var(--ink-3);
	}
	.other .chip {
		white-space: nowrap;
	}
	@media (max-width: 520px) {
		.other {
			grid-template-columns: 44px minmax(0, 1fr) auto;
			row-gap: 4px;
		}
		.other .chip {
			grid-column: 2;
			grid-row: 2;
			justify-self: start;
		}
		.other :global(svg:last-child) {
			grid-column: 3;
			grid-row: 1 / span 2;
		}
	}
	.aside-note {
		max-width: 64ch;
		margin: -4px 0 16px;
		font-size: 14px;
		line-height: 1.45;
		color: var(--ink-2);
	}
	.birds {
		display: grid;
		grid-template-columns: repeat(auto-fill, minmax(250px, 1fr));
		gap: 20px;
	}
	.waiting-card {
		height: 372px;
		border-radius: var(--radius-lg);
	}
	.bird {
		position: relative;
		display: flex;
		flex-direction: column;
		overflow: hidden;
		transition:
			transform 0.2s ease,
			box-shadow 0.2s ease,
			border-color 0.2s ease;
	}
	.bird:hover {
		transform: translateY(-2px);
		border-color: var(--line-2);
		box-shadow: var(--shadow);
	}
	.art {
		position: relative;
		background: var(--sunken);
	}
	.body {
		display: flex;
		flex: 1 1 auto;
		flex-direction: column;
		padding: 14px 16px 14px;
	}
	/* What is said of the bird, above the line; the foot of the card sits under it. */
	.told {
		display: flex;
		flex-direction: column;
		margin-bottom: auto;
		padding-bottom: 12px;
	}
	.name-line {
		display: flex;
		align-items: baseline;
		gap: 6px;
	}
	.name {
		min-width: 0;
		font-size: 20px;
		line-height: 1.2;
		color: var(--ink);
	}
	.fav {
		flex: none;
		align-self: center;
		display: inline-flex;
		color: var(--gold);
	}
	/* The whole card opens the bird: its name is the link, stretched over it. */
	.name::after {
		content: '';
		position: absolute;
		inset: 0;
		border-radius: var(--radius-lg);
	}
	.name:hover {
		color: var(--moss-ink);
	}
	.name:focus-visible {
		outline: none;
	}
	.name:focus-visible::after {
		outline: 2px solid var(--moss);
		outline-offset: -2px;
	}
	.latin {
		font-size: 13.5px;
		line-height: 1.35;
	}
	.when {
		display: flex;
		align-items: baseline;
		flex-wrap: wrap;
		gap: 2px 7px;
		margin-top: 10px;
		font-size: 13px;
		line-height: 1.4;
		color: var(--ink-2);
	}
	.dot {
		align-self: center;
		width: 7px;
		height: 7px;
		border-radius: 50%;
		background: var(--moss);
	}
	/* What is news about it, in words under when it was heard (nothing is laid over its photo). */
	.news {
		display: flex;
		flex-wrap: wrap;
		gap: 6px;
		margin-top: 8px;
	}
	.news .chip {
		padding: 2px 9px;
		font-size: 12px;
	}
	/* The foot of every card in a row sits on one line, however many lines are above it. */
	.foot {
		display: flex;
		align-items: flex-end;
		justify-content: space-between;
		gap: 12px;
		padding-top: 12px;
		border-top: 1px solid var(--line);
	}
	.tally {
		display: flex;
		flex-direction: column;
		gap: 2px;
		min-width: 0;
	}
	/* Whose word the bird rests on: every card says one or the other. */
	.mark {
		display: flex;
		align-items: center;
		gap: 5px;
		min-height: 18px;
		font-size: 12.5px;
		font-weight: 500;
		line-height: 18px;
		white-space: nowrap;
		color: var(--ink-3);
	}
	.mark::before {
		content: '';
		flex: none;
		width: 10px;
		height: 10px;
		border: 1.5px dashed var(--ink-3);
		border-radius: 50%;
	}
	.mark.yes {
		font-weight: 600;
		color: var(--moss-ink);
	}
	.mark.yes::before {
		content: none;
	}
	/* (In a narrow card the days go under the detections, rather than under the bars.) */
	.nums {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: 0 4px;
		min-height: 20px;
		font-size: 13px;
		color: var(--ink-3);
	}
	.nums span {
		white-space: nowrap;
	}
	.nums strong {
		font-size: 14px;
		font-weight: 650;
		color: var(--ink);
	}
	.year {
		position: relative;
		z-index: 1;
		cursor: pointer;
		display: flex;
		flex: 0 0 auto;
		align-items: stretch;
		height: 26px;
	}
	.month {
		display: flex;
		align-items: flex-end;
		padding: 0 1px;
	}
	.month i {
		width: 5px;
		border-radius: 2px;
		background: var(--line-2);
	}
	.month i.on {
		background: var(--moss);
	}
	.month i.off {
		background: var(--line);
	}
	.month:hover i {
		background: var(--ink-3);
	}
	.month:hover i.on {
		background: var(--ink);
	}
	/* "Yes, I have this bird", under "Identified by BirdNET": above the card's link, so it is the button that is pressed. */
	.say {
		position: relative;
		z-index: 1;
		align-self: flex-start;
		margin-top: 12px;
	}
	.all {
		display: flex;
		margin: 28px auto 0;
	}
	.word,
	.none {
		padding: 22px 24px;
		color: var(--ink-2);
	}
	.none {
		display: flex;
		flex-direction: column;
		gap: 8px;
		max-width: 560px;
	}
	.link {
		border: 0;
		background: none;
		padding: 0 0 0 6px;
		color: var(--moss-ink);
		font-weight: 600;
	}
	/* Above the player at the foot of the app when a recording is playing. */
	.toast {
		position: fixed;
		left: 50%;
		bottom: calc(28px + var(--player-room));
		z-index: 60;
		transform: translateX(-50%);
		max-width: calc(100vw - 32px);
		padding: 10px 18px;
		border-radius: 999px;
		background: var(--deep);
		color: var(--on-deep);
		font-size: 14px;
		font-weight: 500;
		box-shadow: var(--shadow-lg);
	}
	/* (Up to here the app's tabs run along the foot of the screen.) */
	@media (max-width: 1023px) {
		.toast {
			bottom: calc(96px + var(--player-room) + env(safe-area-inset-bottom));
		}
	}

	@media (max-width: 760px) {
		.find {
			flex: 1 1 100%;
		}
		/* "Heard" and "Sort" side by side, each taking what room there is. */
		.choose {
			flex: 1 1 140px;
			min-width: 0;
		}
		.choose select {
			flex: 1 1 auto;
			min-width: 0;
			text-overflow: ellipsis;
		}
		kbd {
			display: none;
		}
		/* The filters in one line that slides sideways, so the birds stay in the first screen. */
		.pills {
			flex-wrap: nowrap;
			margin-inline: -16px;
			padding: 0 16px 2px;
			overflow-x: auto;
			overflow-y: hidden;
			scrollbar-width: none;
		}
		.pills button {
			flex: none;
			height: 44px;
		}
		.aside-note {
			font-size: 13.5px;
		}
		.birds {
			grid-template-columns: repeat(2, minmax(0, 1fr));
			gap: 12px;
		}
		.body {
			padding: 12px 12px 12px;
		}
		.name {
			font-size: 17px;
		}
		.latin {
			font-size: 12.5px;
		}
		.when {
			font-size: 12.5px;
		}
		/* The year's strip under the numbers, as wide as the card. */
		.foot {
			flex-direction: column;
			align-items: stretch;
			gap: 8px;
		}
		.nums {
			white-space: normal;
			flex-wrap: wrap;
		}
		.year {
			height: 22px;
		}
		.year span {
			flex: 1 1 0;
		}
		.news .chip {
			white-space: normal;
		}
		.mark {
			white-space: normal;
		}
		/* As wide as the card, and tall enough for a thumb. */
		.say {
			align-self: stretch;
			height: auto;
			min-height: 44px;
			padding: 6px 8px;
			white-space: normal;
			text-wrap: balance;
		}
		/* (Two cards across leave the words just room for themselves.) */
		.say.ask :global(svg) {
			display: none;
		}
	}
</style>
