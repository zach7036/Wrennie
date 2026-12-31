<script lang="ts">
	import { onMount, tick } from 'svelte';
	import AlertInvite from '$components/AlertInvite.svelte';
	import BirdArt from '$components/BirdArt.svelte';
	import HourBars from '$components/HourBars.svelte';
	import HourGrid from '$components/HourGrid.svelte';
	import Icon from '$components/Icon.svelte';
	import WeatherCredit from '$components/WeatherCredit.svelte';
	import DayChart from '$components/DayChart.svelte';
	import DaySpark from '$components/DaySpark.svelte';
	import Meter from '$components/Meter.svelte';
	import Note from '$components/Note.svelte';
	import PlayButton from '$components/PlayButton.svelte';
	import { choices } from '$lib/address.svelte';
	import { api, type Checklist, type NewsBird, type NowSpecies, type NowSummary } from '$lib/api';
	import { ago, dayWord, fold, hourLabel, localMinutes, number, plural, shiftDate, shortDate, time, weekdayDate } from '$lib/format';
	import { auth } from '$lib/auth.svelte';
	import { live } from '$lib/live.svelte';
	import { nowPlaying, type Playing } from '$lib/nowplaying.svelte';
	import { photos } from '$lib/photos.svelte';
	import { station } from '$lib/station.svelte';
	import { degrees, tempUnit, weatherIcon, weatherWord } from '$lib/weather';
	import { oldApp } from '$lib/oldapp';
	import { hourSpan } from '$lib/tip';

	// The app this station came from, by the name its owner knows (BirdNET is the model).
	const old = $derived(oldApp());

	let now = $state<NowSummary | null>(null);
	let error = $state<string | null>(null);
	// "Heard today" as it was left: its order, what is being looked for, and whether the whole list is
	// open, kept in the page's address (see lib/address.svelte.ts), so Back returns to it.
	const chosen = choices({ sort: 'active' as 'active' | 'name', find: '', all: false as boolean }, { sort: ['active', 'name'] });
	const sort = $derived(chosen.value.sort);
	const showAll = $derived(chosen.value.all);
	/** "Heard today" as a list, or as a grid of the day's hours. Kept on this device. */
	let view = $state<'list' | 'grid'>('list');
	const VIEW_KEY = 'wrennie.now.view'; // (named from when this page was called Now: the choice people have made stays theirs)
	/** "Find a bird": only the birds whose name holds this are shown. */
	const find = $derived(chosen.value.find);
	let windowHeight = $state(900);
	let windowWidth = $state(1440);
	/** This device's clock, ticking: a visit stops being "now" as time passes, bird or no bird. */
	let clock = $state(Date.now());
	let arrived = Date.now(); // when the answer on screen came

	function setView(next: 'list' | 'grid') {
		view = next;
		chosen.set({ all: false });
		try {
			localStorage.setItem(VIEW_KEY, next);
		} catch {
			/* a private window: the choice lasts as long as the page */
		}
	}
	/** What is left to set up, for whoever runs the station: shown in full while the station
	 * needs something, and as one quiet line once only the extras are left. */
	let checklist = $state<Checklist | null>(null);
	let checklistOpen = $state(false);
	/** The picture that wouldn't load (a camera that isn't answering), so it isn't shown as a hole. */
	let pictureFailed = $state<number | null>(null);

	async function putChecklistAway() {
		await api.putChecklistAway().catch(() => {});
		checklist = null;
	}

	/** "Not now" to alerts on a phone: nothing else takes the card's place until the page is opened again. */
	let laterAlerts = $state(false);
	function putAlertsAway() {
		laterAlerts = true;
		void api.putAlertsAway().catch(() => {});
	}

	async function refresh() {
		try {
			now = await api.now();
			arrived = clock = Date.now();
			error = null;
		} catch (e) {
			error = e instanceof Error ? e.message : String(e);
		}
	}

	onMount(() => {
		try {
			if (localStorage.getItem(VIEW_KEY) === 'grid') view = 'grid';
		} catch {
			/* no storage here: the list, then */
		}
		refresh();
		if (auth.can('admin'))
			api
				.checklist()
				.then((c) => (checklist = c))
				.catch(() => {});
		let pending: ReturnType<typeof setTimeout> | null = null;
		const off = live.subscribe(() => {
			pending ??= setTimeout(() => {
				pending = null;
				refresh();
			}, 1500);
		});
		const timer = setInterval(refresh, 60_000);
		const beat = setInterval(() => (clock = Date.now()), 20_000);
		return () => {
			off();
			clearInterval(timer);
			clearInterval(beat);
			if (pending) clearTimeout(pending);
		};
	});

	const tz = $derived(station.tz);
	const sunrise = $derived(station.info?.sun?.sunrise_utc_ms ?? null);
	const minutesNow = $derived(now ? localMinutes(now.generated_utc_ms, tz) : 0);
	const phone = $derived(windowWidth < 760);

	// Heard today, by how much each bird was heard or by its name. (Never by which was heard last:
	// with the station listening, that order moves under the reader's eyes. Live activity is where
	// the latest is.) "Most active" is the most detections, the number the list shows; birds level
	// there keep to the alphabet, so nothing changes places without a reason that can be seen.
	const sorted = $derived.by(() => {
		if (!now) return [];
		const byName = (a: NowSpecies, b: NowSpecies) => a.common_name.localeCompare(b.common_name);
		const byMost = (a: NowSpecies, b: NowSpecies) => b.events - a.events;
		return [...now.species].sort(sort === 'name' ? byName : (a, b) => byMost(a, b) || byName(a, b));
	});
	const wanted = $derived(fold(find.trim()));
	const matching = $derived(wanted ? sorted.filter((s) => fold(s.common_name).includes(wanted) || fold(s.sci_name).includes(wanted)) : sorted);
	// The list starts with ten birds; the grid, where a bird is one thin row, with two dozen. It
	// is cut short only where that saves something: a button to show one or two more birds is
	// more to read than the birds.
	const limit = $derived(view === 'grid' ? 24 : 10);
	const folds = $derived(matching.length > limit + 4);
	const visible = $derived(showAll || wanted || !folds ? matching : matching.slice(0, limit));

	// Whether anything is listening right now: "ok" means the engine checked in within the last minute.
	const listening = $derived(station.engine === 'ok' && !station.starting);
	const beforeSunrise = $derived(!!sunrise && !!now && now.generated_utc_ms < sunrise);

	/** "today", "yesterday" or "on Sep 20", for a local date. */
	const whenDay = (day: string) => (!now ? '' : day === now.local_date ? 'today' : day === shiftDate(now.local_date, -1) ? 'yesterday' : `on ${shortDate(day)}`);

	// The page's headline is the day's biggest news; on a day without news, it is how the day is
	// going. It never names a bird: the bird in the big picture under it is the one singing now,
	// and a name in the headline read as that bird's. The birds that are
	// news stand on small pills under the headline, each with its photo and what it is. The first
	// kind of news the day has, in this order, is the one the headline leads with. There are these
	// three kinds and no more: a bird back after a while away isn't one;
	// its line in the list under this still says "Back".
	const NEWS: NewsBird['kind'][] = ['first_ever', 'rare', 'unusual_here'];
	const NEWS_LABEL: Record<NewsBird['kind'], string> = {
		first_ever: 'New bird',
		rare: 'Rare visitor',
		unusual_here: 'Unusual for here'
	};
	const news = $derived.by((): NewsBird[] => {
		if (!now) return [];
		// (An answer kept from before the station sent every bird has the few its stories name.)
		const ids = new Map(now.species.map((s) => [s.sci_name, s.species_id]));
		// (Nor does one kept from before a kind of news was dropped show that kind.)
		const all: NewsBird[] =
			now.news?.filter((n) => NEWS.includes(n.kind)) ??
			now.stories
				.filter((s) => s.sci_name && s.common_name && (NEWS as string[]).includes(s.kind))
				.map((s) => ({ kind: s.kind as NewsBird['kind'], species_id: ids.get(s.sci_name ?? '') ?? null, sci_name: s.sci_name ?? '', common_name: s.common_name ?? '', utc_ms: s.utc_ms }));
		return [...all].sort((a, b) => NEWS.indexOf(a.kind) - NEWS.indexOf(b.kind) || a.utc_ms - b.utc_ms);
	});
	const lead = $derived(news.filter((n) => n.kind === news[0].kind));
	/** How many pills stand under the headline before "more". */
	const PILLS = 4;
	let allNews = $state(false);
	let newsList = $state<HTMLUListElement>();
	/** The rest of the pills, with the first of them taking the place of the button that asked for them. */
	async function showAllNews() {
		const shown = pills.length;
		allNews = true;
		await tick();
		newsList?.querySelectorAll<HTMLElement>('a.news-item')[shown]?.focus();
	}
	const pills = $derived(allNews || news.length <= PILLS + 1 ? news : news.slice(0, PILLS));
	const several = (n: number) => ['', '', 'Two', 'Three', 'Four', 'Five', 'Six', 'Seven', 'Eight', 'Nine', 'Ten'][n] ?? String(n);

	const headline = $derived.by(() => {
		if (!now) return '';
		if (lead.length) {
			const n = lead.length;
			switch (lead[0].kind) {
				case 'first_ever':
					return n > 1 ? `${several(n)} new birds today.` : 'A new bird today.';
				case 'rare':
					return n > 1 ? `${several(n)} rare visitors today.` : 'A rare visitor today.';
				default:
					return n > 1 ? `${several(n)} unusual birds today.` : 'An unusual bird today.';
			}
		}
		const n = now.today.species;
		const part = minutesNow < 300 ? 'night' : minutesNow < 720 ? 'morning' : minutesNow < 1020 ? 'afternoon' : minutesNow < 1260 ? 'evening' : 'night';
		if (n === 0) {
			if (station.engine === 'paused') return station.pause?.by === 'pause' ? 'Listening is paused.' : 'Nothing is listening.';
			if (station.engine && !listening) return station.starting || station.engine === 'idle' || station.engine === 'waiting' ? 'Not listening yet.' : 'Not listening right now.';
			return beforeSunrise ? 'Listening through the night.' : 'Listening for the first bird.';
		}
		return `A ${n >= 20 ? 'busy' : n >= 8 ? 'lively' : 'quiet'} ${part}.`;
	});

	const listed = (names: string[]) => (names.length <= 2 ? names.join(' and ') : `${names.slice(0, -1).join(', ')} and ${names[names.length - 1]}`);

	// The one sentence under the headline is for a day without news: which birds the day belongs
	// to. On a day with news the pills stand there instead, and nothing else (a paragraph is not
	// what the page should open on). The day's numbers have their own place.
	const lede = $derived.by(() => {
		if (!now) return '';
		if (now.today.species === 0) {
			if (station.engine && !listening) return `Detections will appear here once the station ${station.starting || station.engine === 'idle' || station.engine === 'waiting' ? 'starts listening' : 'is listening again'}.`;
			return beforeSunrise ? 'The dawn chorus usually starts before sunrise.' : '';
		}
		if (news.length) return '';
		const most = [...now.species].sort((a, b) => b.events - a.events || a.common_name.localeCompare(b.common_name)).slice(0, 3);
		const names = listed(most.map((s) => s.common_name));
		if (now.species.length === 1) return `${names} is the only bird so far.`;
		if (now.species.length === 2) return `${names} are the only birds so far.`;
		return `${names} have been heard most.`;
	});

	// Live activity: the day's latest visits, a line each. A visit is "now" while the station is
	// listening and the bird could call again and still be in it (the station's own gap between
	// visits), reckoned on the station's clock as this device's ticks on.
	const stationNow = $derived(now ? now.generated_utc_ms + (clock - arrived) : 0);
	// Beside the latest bird the feed has that card's height to fill: a line fewer in a short window.
	const SIDE_BY_SIDE = 1180; // the width from which the two sit side by side (see the styles)
	const lines = $derived(phone ? 3 : windowWidth >= SIDE_BY_SIDE && windowHeight < 706 ? 4 : 5);
	const feed = $derived.by(() => {
		const activity = now?.activity; // (an answer kept from before the feed existed has none)
		if (!now || !activity) return [];
		return activity.visits.slice(0, lines).map((v) => ({ ...v, ongoing: listening && stationNow - v.end_utc_ms <= activity.gap_ms }));
	});
	/** The birds with a visit under way: their line in the list says "Now" where the others say a time. */
	const singing = $derived.by(() => {
		const ids = new Set<number>();
		const activity = now?.activity;
		if (!activity || !listening) return ids;
		for (const v of activity.visits) if (stationNow - v.end_utc_ms <= activity.gap_ms) ids.add(v.species_id);
		return ids;
	});

	// The latest bird's recording, and each bird's latest of the day, for the player at the foot of
	// the app. (Nothing plays until its button is pressed.)
	const heroClip = $derived.by((): Playing | null => {
		const hero = now?.hero;
		if (!now || !hero?.clip) return null;
		return { src: hero.clip.url, title: hero.common_name, sub: `${dayWord(hero.local_date, now.local_date)}, ${time(hero.start_utc_ms, tz)}`, sci: hero.sci_name, detection: hero.id };
	});
	function clipOf(s: NowSpecies): Playing | null {
		if (!s.clip_event_id) return null;
		return { src: `/api/v2/clips/${s.clip_event_id}`, title: s.common_name, sub: `Today, ${time(s.clip_utc_ms ?? s.last_utc_ms, tz)}`, sci: s.sci_name, detection: s.clip_event_id };
	}
	/** The latest bird's photo again, out of focus, behind its card. */
	const heroPhoto = $derived.by(() => {
		const pic = now?.hero ? photos.get(now.hero.sci_name) : undefined;
		return pic ? photos.url(pic, 'large') : null;
	});

	// The day so far in four figures: today's, or yesterday's while today has nothing to show.
	type Figure = { label: string; main: string; unit?: string; note?: string; bird?: boolean; to?: { main: string; unit?: string } };
	/** "6:31 AM" as its figure and its unit, so the unit can be written small. */
	const clockParts = (text: string) => {
		const m = /^(.+?)\s(AM|PM)$/.exec(text);
		return m ? { main: m[1], unit: m[2] } : { main: text };
	};
	const ofYesterday = $derived(!!now && now.today.species === 0 && now.yesterday.species > 0);
	const figures = $derived.by((): Figure[] => {
		if (!now) return [];
		const today = now.today;
		if (ofYesterday) {
			const y = now.yesterday;
			const out: Figure[] = [
				{ label: 'Species', main: number(y.species) },
				{ label: 'Detections', main: number(y.events), note: `in ${plural(y.visits, 'visit')}` }
			];
			if (y.top) out.push({ label: 'Came most often', main: y.top.common_name, note: plural(y.top.visits, 'visit'), bird: true });
			return out;
		}
		if (today.species === 0) return [];
		const out: Figure[] = [
			{ label: 'Species', main: number(today.species) },
			{ label: 'Detections', main: number(today.events), note: `in ${plural(today.visits, 'visit')}` }
		];
		const first = today.first_song;
		if (first) {
			const early = sunrise && first.utc_ms < sunrise ? Math.round((sunrise - first.utc_ms) / 60000) : 0;
			out.push({ label: 'First song', ...clockParts(time(first.utc_ms, tz)), note: `${first.common_name}${early > 0 && early < 120 ? `, ${plural(early, 'minute')} before sunrise` : ''}` });
		} else {
			// (The day's first song is a daytime bird's, sung once the night is over: an owl at 1 AM
			// isn't it. Until there is one, the place says so, and keeps its place.)
			out.push({ label: 'First song', main: 'Not yet', note: 'Only night birds so far' });
		}
		const hour = today.busiest_hour;
		if (hour !== null) {
			const from = clockParts(hourLabel(hour));
			const to = clockParts(hourLabel(hour + 1));
			// "7 – 8 AM" where both ends share their half of the day; "11 AM – Noon" where they don't.
			// (The longer one may be too wide for its place on a phone: there it goes onto two lines,
			// and only after its dash, never inside "11 AM".)
			const shared = from.unit && from.unit === to.unit ? from.unit : undefined;
			const birds = now.species.filter((s) => s.hours[hour] > 0).length;
			out.push({
				label: 'Busiest hour',
				main: shared ? `${from.main} – ${to.main}` : from.main,
				unit: shared ?? from.unit,
				to: shared ? undefined : to,
				note: `${plural(birds, 'species', 'species')} in the hour`
			});
		}
		return out;
	});
	/** What a bar of a bird's own small chart is, for whoever points at it: how much, and when. */
	function sparkSaid(n: number, from: number, to: number): string {
		const day = now?.day;
		if (!now || !day) return '';
		const start = day.start_utc_ms + from * day.bin_ms;
		const end = Math.min(day.end_utc_ms, day.start_utc_ms + to * day.bin_ms);
		const when = `${time(start, tz)} to ${end >= day.end_utc_ms ? 'midnight' : time(end, tz)}`;
		return `${start > now.generated_utc_ms ? 'Still to come' : n ? plural(n, 'detection') : 'Not heard'}\n${when}`;
	}

	const badgeText = { new: 'New here', back: 'Back' } as const;
	const badgeClass = { new: 'chip-new', back: 'chip-moss' } as const;

	// The weather this hour, said after the time (when the station keeps a record of it).
	const weatherNow = $derived.by(() => {
		const w = station.info?.weather;
		if (!w || w.temp_c === null) return null;
		const word = weatherWord(w.condition_code);
		return { icon: weatherIcon(w.condition_code, w.is_day), text: `${degrees(w.temp_c)}${tempUnit()}${word ? `, ${word.toLowerCase()}` : ''}` };
	});
	// The station's picture: a camera's still is fetched afresh each minute, a photo when it changes.
	const picture = $derived.by(() => {
		const p = station.info?.picture;
		if (!p) return null;
		const version = p.kind === 'camera' ? Math.floor((now?.generated_utc_ms ?? 0) / 60_000) : p.version;
		return { ...p, version };
	});
	const pictureShown = $derived(!!picture && pictureFailed !== picture.version);
	const sofarShown = $derived(figures.length > 0 || !!now?.day?.counts.some((n) => n > 0));
</script>

<svelte:head><title>{station.info ? `${station.info.name} · Wrennie` : 'Wrennie'}</title></svelte:head>
<svelte:window bind:innerHeight={windowHeight} bind:innerWidth={windowWidth} />

{#if error && !now}
	<p class="card plain-card">Couldn't load today: {error}</p>
{:else if !now}
	<div class="loading">
		<div class="skeleton" style="height: 120px"></div>
		<div class="skeleton" style="height: 340px"></div>
	</div>
{:else}
	{#if checklist?.phone_alerts}
		{#if !laterAlerts}<AlertInvite onlater={putAlertsAway} />{/if}
	{:else if checklist?.show}
		{@const full = checklist.needed_left > 0 || checklistOpen}
		<section class="card checklist" class:slim={!full} aria-labelledby="checklist-title">
			<div class="checklist-head">
				<div class="checklist-text">
					<h2 id="checklist-title">{checklist.needed_left ? 'Finish setting up the station' : 'Make the most of your station'}</h2>
					<p class="hint">
						{#if checklist.needed_left}
							{checklist.done} of {checklist.total} done.
							{#if !checklist.wizard_finished}<a href="/setup/station">Go through setup step by step</a>{/if}
						{:else}
							Everything it needs is set up. There {checklist.total - checklist.done === 1 ? 'is one more thing' : `are ${checklist.total - checklist.done} more things`} you can turn on if you like.
						{/if}
					</p>
				</div>
				{#if !checklist.needed_left}
					<span class="checklist-actions">
						<button class="btn btn-line sm" type="button" aria-expanded={checklistOpen} onclick={() => (checklistOpen = !checklistOpen)}>
							{checklistOpen ? 'Show less' : 'Show them'}
						</button>
						<button class="btn btn-quiet sm" type="button" onclick={putChecklistAway}>Hide this</button>
					</span>
				{/if}
			</div>
			{#if full}
				<ul>
					{#each checklist.items as item (item.key)}
						<li class:done={item.done}>
							<span class="tick" aria-hidden="true">{#if item.done}<Icon name="check" size={13} weight={2.6} />{/if}</span>
							{#if item.done}
								<span class="what"><span class="visually-hidden">Done: </span><span class="t">{item.title}</span></span>
							{:else}
								<a class="what" href={item.href}><span class="t">{item.title}</span><span class="d">{item.text}</span></a>
							{/if}
						</li>
					{/each}
				</ul>
			{/if}
		</section>
	{:else if auth.me?.setup_finished === false && !checklist}
		<a class="card setup-nudge" href="/setup/station">
			<span class="icon-tile"><Icon name="settings" size={18} /></span>
			<span class="nudge-text"><strong>Finish setting up the station</strong><span>BirdNET, microphones, and any {old} history.</span></span>
			<Icon name="chevRight" size={18} />
		</a>
	{/if}

	<header class="today-top">
		<p class="when">
			<span class="when-parts">
				<span>{weekdayDate(now.generated_utc_ms, tz)}</span>
				<span>{time(now.generated_utc_ms, tz)}</span>
				{#if weatherNow}<span class="weather"><Icon name={weatherNow.icon} size={15} />{weatherNow.text}</span>{/if}
			</span>
		</p>
		<h1 class="headline">{headline}</h1>
		{#if news.length}
			<ul class="news" aria-label="Today’s news" bind:this={newsList}>
				{#each pills as n (n.sci_name)}
					<li>
						<svelte:element this={n.species_id === null ? 'span' : 'a'} class="news-item" href={n.species_id === null ? undefined : `/birds/${n.species_id}`}>
							<BirdArt sci={n.sci_name} size={34} radius={17} />
							<span><b>{NEWS_LABEL[n.kind]}</b> {n.common_name}</span>
						</svelte:element>
					</li>
				{/each}
				{#if pills.length < news.length}
					<li><button class="news-item more" type="button" onclick={showAllNews}>{news.length - pills.length} more</button></li>
				{/if}
			</ul>
		{:else if lede}
			<p class="lede">{lede}</p>
		{/if}
	</header>

	{#if station.info?.note}
		<section class="card station-note" aria-label="A note from the station">
			<Note text={station.info.note} />
		</section>
	{/if}

	<div class="first-row" class:alone={!now.hero}>
		{#if now.hero}
			{@const hero = now.hero}
			<section class="latest on-deep" aria-labelledby="latest-name">
				{#if heroPhoto}<img class="latest-bg" src={heroPhoto} alt="" />{/if}
				<div class="latest-shade"></div>
				<div class="latest-in">
					<!-- (The photo opens the bird for a mouse; "About this bird" is the one link to it for a keyboard.) -->
					<a class="latest-art" href="/birds/{hero.species_id}" tabindex="-1" aria-hidden="true">
						<BirdArt sci={hero.sci_name} size={300} radius={18} />
					</a>
					<div class="latest-text">
						<span class="chip glass">
							{#if hero.seconds_ago < 600}<span class="pulse"></span>{/if}
							<!-- (Two parts with a dot between them; where they wrap, the dot goes out of sight.) -->
							<span class="heard">
								<span class="heard-parts">
									<span>
										{#if hero.seconds_ago < 600}
											Singing now
										{:else if hero.local_date === now.local_date}
											Last heard {ago(hero.seconds_ago)}
										{:else}
											Last heard {whenDay(hero.local_date)}
										{/if}
									</span>
									<span><span class="visually-hidden">, </span>{time(hero.start_utc_ms, tz)}</span>
								</span>
							</span>
						</span>
						<h2 id="latest-name" class="bird-name">{hero.common_name}</h2>
						<span class="latin">{hero.sci_name}</span>
						<div class="latest-facts">
							<Meter conf={hero.max_conf} word={hero.confidence_word} />
							<span><Icon name="clock" size={15} />{plural(hero.day_events, 'detection')} in {plural(hero.day_visits, 'visit')} {whenDay(hero.local_date)}</span>
						</div>
					</div>
					<div class="latest-acts">
						{#if heroClip}
							{@const playing = nowPlaying.is(heroClip.src)}
							<button class="btn btn-gold" type="button" onclick={() => nowPlaying.toggle(heroClip)}>
								<Icon name={playing ? 'pause' : 'play'} size={16} />{playing ? 'Stop' : 'Hear it'}<span class="visually-hidden">: {hero.common_name}, {heroClip.sub}</span>
							</button>
						{/if}
						<a class="btn glass" href="/birds/{hero.species_id}">About this bird</a>
						{#if !heroClip}<span class="no-clip">No recording was kept for this one.</span>{/if}
					</div>
				</div>
			</section>
		{/if}

		<!-- What is happening: the day's latest visits, newest first, a line each however often the bird
		     called; one still under way says "now". (BirdNET-Pi's Live Activity, in Wrennie's hand.) -->
		<section class="live-card panel-deep on-deep" aria-labelledby="feed-title">
			<h2 id="feed-title"><span class="pulse" class:off={!listening}></span>Live activity</h2>
			{#if feed.length}
				<ol class="feed">
					{#each feed as v (`${v.species_id}:${v.start_utc_ms}`)}
						<li>
							<a class="feed-row" href="/birds/{v.species_id}">
								<BirdArt sci={v.sci_name} size={34} radius={17} />
								<span class="feed-text">
									<span class="feed-name bird-name">{v.common_name}</span>
									<span class="feed-meta">
										<Meter conf={v.max_conf} word={v.confidence_word} size="sm" />
										{#if v.events > 1}<span class="feed-count" title="{plural(v.events, 'detection')} in this visit"><span aria-hidden="true">×{v.events}</span><span class="visually-hidden">, {plural(v.events, 'detection')}</span></span>{/if}
									</span>
								</span>
								{#if v.ongoing}
									<span class="feed-when now"><span class="pulse"></span>now</span>
								{:else}
									<span class="feed-when mono">{time(v.end_utc_ms, tz)}</span>
								{/if}
							</a>
						</li>
					{/each}
				</ol>
			{:else}
				<p class="feed-none">{listening ? 'Nothing yet today. Birds appear here the moment they’re heard.' : 'Nothing yet today.'}</p>
			{/if}
			<a class="live-link" href="/live">Open the live view <Icon name="arrowRight" size={15} /></a>
		</section>
	</div>

	{#if sofarShown || picture}
		<div class="sofar-row" class:with-picture={sofarShown && pictureShown}>
			{#if sofarShown}
				<section class="card sofar" aria-labelledby="sofar-title">
					<div class="sofar-head">
						<h2 class="section-title" id="sofar-title">{ofYesterday ? 'Yesterday' : 'The day so far'}</h2>
						{#if ofYesterday}
							<a class="more-link" href="/journal/{now.yesterday.local_date}">Replay yesterday in the Journal <Icon name="arrowRight" size={15} /></a>
						{:else}
							<a class="more-link" href="/journal/{now.local_date}">Today in the Journal <Icon name="arrowRight" size={15} /></a>
						{/if}
					</div>
					{#if figures.length}
						<dl class="figures" style:--count={figures.length}>
							{#each figures as f (f.label)}
								<div>
									<dt class="overline">{f.label}</dt>
									<dd class={f.bird ? 'bird-name' : 'figure'}>
										{f.main}{#if f.unit}<span class="unit">&nbsp;{f.unit}</span>{/if}{#if f.to}&nbsp;– {f.to.main}{#if f.to.unit}<span class="unit">&nbsp;{f.to.unit}</span>{/if}{/if}
									</dd>
									{#if f.note}<dd class="figure-note">{f.note}</dd>{/if}
								</div>
							{/each}
						</dl>
					{/if}
					{#if now.day}
						<h3 class="chart-title">Hour by hour</h3>
						<DayChart day={now.day} now={now.generated_utc_ms} {tz} />
					{/if}
				</section>
			{/if}
			{#if picture && pictureShown}
				<figure class="card picture">
					<!-- (All of the picture shows, whatever its shape; what it leaves of its frame is filled
					     with the picture itself, out of focus.) -->
					<div class="picture-frame" style:--picture="url('/api/v2/station/picture?v={picture.version}')">
						<img
							src="/api/v2/station/picture?v={picture.version}"
							alt={picture.caption || (picture.kind === 'camera' ? 'The station’s camera' : 'The station')}
							onerror={() => (pictureFailed = picture.version)}
						/>
					</div>
					{#if picture.caption || picture.kind === 'camera'}
						<figcaption>
							{picture.caption}{#if picture.kind === 'camera'}<span class="from">{picture.caption ? ' · ' : ''}from the camera, a minute ago at most</span>{/if}
						</figcaption>
					{/if}
				</figure>
			{:else if picture?.kind === 'camera'}
				<p class="camera-quiet">The station’s camera isn’t responding right now.</p>
			{/if}
		</div>
	{/if}

	<section class="page-section" aria-labelledby="heard-title">
		<div class="section-head">
			<div>
				<h2 class="section-title" id="heard-title">Heard today</h2>
				{#if wanted}
					<p class="find-count" role="status">{matching.length} of {plural(sorted.length, 'bird')}</p>
				{:else if sorted.length > 1}
					<p>{view === 'grid' ? 'A row for each bird, a square for each hour.' : `One line for each bird, ${sort === 'name' ? 'in the order of the alphabet' : 'the busiest first'}.`}</p>
				{/if}
			</div>
			{#if sorted.length > 1}
				<div class="heard-tools">
					<label class="find">
						<Icon name="search" size={16} />
						<input
							value={find}
							oninput={(e) => chosen.set({ find: e.currentTarget.value }, { soon: true })}
							type="search"
							placeholder="Find a bird in this day"
							aria-label="Find a bird in this day"
						/>
					</label>
					<!-- The order and the view share a line, the order first: one above the other, the two
					     never lined up (they are not the same width). -->
					<div class="heard-choices">
						<div class="seg" role="group" aria-label="Sort birds">
							<button class:on={sort === 'active'} aria-pressed={sort === 'active'} onclick={() => chosen.set({ sort: 'active' })}>Most active</button>
							<button class:on={sort === 'name'} aria-pressed={sort === 'name'} onclick={() => chosen.set({ sort: 'name' })}>A–Z</button>
						</div>
						<div class="seg as" role="group" aria-label="Show the birds as">
							<button class:on={view === 'list'} aria-pressed={view === 'list'} onclick={() => setView('list')} title="A list showing each bird’s detections and when it was last heard">
								<Icon name="list" size={15} /><span class="as-word">List</span>
							</button>
							<button class:on={view === 'grid'} aria-pressed={view === 'grid'} onclick={() => setView('grid')} title="A grid of the day, hour by hour. The deeper the green, the more a bird was heard.">
								<Icon name="grid" size={15} /><span class="as-word">Heatmap</span>
							</button>
						</div>
					</div>
				</div>
			{/if}
		</div>
		{#if sorted.length === 0}
			<p class="card plain-card">No birds yet today. The first one will appear here the moment it’s heard.</p>
			{#if now.night.calls > 0}
				<div class="card plain-card recap">
					<span class="overline">{minutesNow < 300 ? 'Tonight so far' : 'Last night'}</span>
					<p>
						{plural(now.night.calls, 'call')} after dark:
						{now.night.species.map((s) => `${s.common_name} (${s.calls})`).join(', ')}.
					</p>
				</div>
			{/if}
		{:else if !matching.length}
			<p class="card plain-card">
				No bird heard today matches “{find.trim()}”.
				<button class="text-button" type="button" onclick={() => chosen.set({ find: '' })}>Show them all</button>
			</p>
		{:else if view === 'grid'}
			<div class="card birds">
				<HourGrid
					birds={visible}
					current={Math.floor(minutesNow / 60)}
					sunrise={sunrise ? localMinutes(sunrise, tz) / 60 : null}
					sunset={station.info?.sun?.sunset_utc_ms ? localMinutes(station.info.sun.sunset_utc_ms, tz) / 60 : null}
				/>
				{#if !wanted && folds}
					<button class="more" onclick={() => chosen.set({ all: !showAll })}>
						{showAll ? 'Show fewer' : `Show all ${matching.length} birds`}
						<Icon name="chevDown" size={16} />
					</button>
				{/if}
			</div>
		{:else}
			<div class="card birds">
				<!-- (The headings are for the eye: each line says its own figures in words to a screen
				     reader, which reads it as one link.) -->
				<div class="birds-head cols" aria-hidden="true">
					<span>Bird</span>
					<!-- (The small charts run from midnight to midnight: the heading is their scale.) -->
					<span class="col-day day-scale"><span>{hourLabel(0)}</span><span>{hourLabel(12)}</span><span>{hourLabel(0)}</span></span>
					<span class="col-dets">Detections</span>
					<span class="col-last">Last heard</span>
					<span class="col-sure">How sure</span>
				</div>
				<ul class="bird-rows">
					{#each visible as s (s.species_id)}
						{@const clip = clipOf(s)}
						{@const here = singing.has(s.species_id)}
						<li class="bird-row">
							<a class="bird-link cols" href="/birds/{s.species_id}">
								<span class="who">
									<BirdArt sci={s.sci_name} size={48} radius={12} />
									<span class="who-text">
										<span class="bird-name">{s.common_name}</span>
										<span class="latin">{s.sci_name}</span>
										<!-- (On a phone, where there are no columns, when and how much are said under the name.) -->
										<span class="phone-line">{here ? 'Now' : time(s.last_utc_ms, tz)} · {plural(s.events, 'detection')}</span>
									</span>
									{#if s.badge && badgeText[s.badge]}<span class="chip {badgeClass[s.badge]}">{badgeText[s.badge]}</span>{/if}
								</span>
								<span class="col-day">
									{#if now.day && s.quarters}
										<DaySpark counts={s.quarters} per={phone ? 4 : 2} height={phone ? 22 : 24} said={sparkSaid} />
									{:else}
										<HourBars hours={s.hours} current={Math.floor(minutesNow / 60)} height={24} said={(n, h) => `${n ? plural(n, 'detection') : 'Not heard'}\n${hourSpan(h, hourLabel)}`} />
									{/if}
								</span>
								<!-- How many times it was detected, with the visits those came in said beside the
								     number: two bare numbers side by side would say nothing about which is which. -->
								<span class="col-dets">
									<span class="mono count">{number(s.events)}<span class="visually-hidden">{s.events === 1 ? ' detection' : ' detections'}</span></span>
									<span class="in-visits">in {plural(s.visits, 'visit')}<span class="visually-hidden">, last heard</span></span>
								</span>
								<span class="col-last mono">
									{#if here}<span class="chip chip-moss"><span class="pulse"></span>Now</span>{:else}{time(s.last_utc_ms, tz)}{/if}
								</span>
								<span class="col-sure"><Meter conf={s.max_conf} word={s.confidence_word} size="sm" /></span>
							</a>
							<span class="col-play">
								{#if clip}<PlayButton {clip} size={phone ? 44 : 36} label="{s.common_name} from {time(s.clip_utc_ms ?? s.last_utc_ms, tz)}" />{/if}
							</span>
						</li>
					{/each}
				</ul>
				{#if !wanted && folds}
					<button class="more" onclick={() => chosen.set({ all: !showAll })}>
						{showAll ? 'Show fewer' : `Show all ${matching.length} birds`}
						<Icon name="chevDown" size={16} />
					</button>
				{/if}
			</div>
		{/if}
	</section>

	{#if weatherNow && station.info?.weather?.open_meteo}<p class="weather-from"><WeatherCredit /></p>{/if}
{/if}

<style>
	.weather-from {
		margin: 20px 0 0;
		line-height: 1.4;
	}
	.loading {
		display: grid;
		gap: 20px;
	}
	.plain-card {
		padding: 20px 22px;
		color: var(--ink-2);
	}

	/* ---- the top of the page: when it is, one sentence about the day, and one more ---- */
	.today-top {
		padding: 10px 0 24px;
	}
	.when {
		margin-bottom: 12px;
		overflow: hidden;
		font-size: 13.5px;
		font-weight: 600;
		color: var(--ink-3);
	}
	/* A dot stands before each part, and the first on a line has its dot outside the paragraph,
	   out of sight: so a line never starts with one, however the parts wrap. */
	.when-parts {
		display: flex;
		flex-wrap: wrap;
		gap: 2px 0;
		margin-left: -25px;
	}
	.when-parts > span {
		position: relative;
		display: inline-flex;
		align-items: center;
		gap: 7px;
		padding-left: 25px;
	}
	.when-parts > span::before {
		content: '';
		position: absolute;
		left: 11px;
		top: 50%;
		width: 3px;
		height: 3px;
		margin-top: -1.5px;
		border-radius: 50%;
		background: var(--line-2);
	}
	.today-top .lede {
		margin-top: 12px;
	}
	/* The day's news: a pill for each bird, right under the headline. */
	.news {
		display: flex;
		flex-wrap: wrap;
		gap: 10px;
		margin: 16px 0 0;
		padding: 0;
		list-style: none;
	}
	.news-item {
		display: inline-flex;
		align-items: center;
		gap: 10px;
		min-height: 44px;
		padding: 4px 16px 4px 5px;
		border: 1px solid var(--line-2);
		border-radius: 999px;
		background: var(--surface);
		color: var(--ink-2);
		font: inherit;
		font-size: 14px;
		line-height: 1.25;
		text-decoration: none;
	}
	.news-item b {
		margin-right: 4px;
		color: var(--ink);
		font-weight: 700;
	}
	a.news-item:hover,
	.news-item.more:hover {
		border-color: var(--ink-3);
		box-shadow: var(--shadow-sm);
	}
	.news-item.more {
		padding: 4px 16px;
		font-weight: 650;
		cursor: pointer;
	}
	.station-note {
		margin: -4px 0 22px;
		padding: 16px 20px;
		color: var(--ink-2);
	}

	/* ---- the latest bird, and live activity beside it ---- */
	/* Both cards are dark in either theme. Inside them the page's own colours for words and marks
	   are swapped for the ones made to stand on the dark, so what is drawn there (how sure the
	   station was, a quiet line of text) needs no second set of rules. */
	.on-deep {
		--ink: var(--on-deep);
		--ink-2: var(--on-deep-2);
		--ink-3: var(--on-deep-2);
		--moss: var(--on-deep);
		--moss-ink: var(--on-deep);
		--line: var(--deep-line);
		--line-2: color-mix(in srgb, var(--on-deep) 30%, transparent);
		color: var(--on-deep);
	}
	.first-row {
		/* As tall as the window lets it be while the top of the page and both cards stay in view. */
		--hero-h: clamp(300px, calc(100vh - 350px), 356px);
		display: grid;
		grid-template-columns: minmax(0, 1.5fr) minmax(0, 1fr);
		gap: 20px;
	}
	.first-row.alone {
		grid-template-columns: minmax(0, 1fr);
	}
	.latest {
		position: relative;
		min-height: var(--hero-h);
		border-radius: 24px;
		overflow: hidden;
		isolation: isolate;
		background: var(--deep);
		container-type: inline-size;
	}
	.latest-bg {
		position: absolute;
		inset: -40px;
		width: calc(100% + 80px);
		height: calc(100% + 80px);
		object-fit: cover;
		filter: blur(30px) saturate(1.15);
		opacity: 0.9;
	}
	/* The words stand on the photo's colours, darkened enough to read them on any bird. */
	.latest-shade {
		position: absolute;
		inset: 0;
		background: linear-gradient(100deg, color-mix(in srgb, var(--deep) 42%, transparent), color-mix(in srgb, var(--deep) 84%, transparent) 60%);
	}
	.latest-in {
		position: relative;
		display: grid;
		grid-template-columns: auto minmax(0, 1fr);
		grid-template-areas:
			'art text'
			'art acts';
		gap: 22px 30px;
		min-height: var(--hero-h);
		padding: 28px;
	}
	.latest-art {
		grid-area: art;
		align-self: center;
		border-radius: 18px;
		box-shadow: 0 18px 40px rgb(0 0 0 / 0.35);
	}
	.latest-art :global(.plate) {
		width: calc(var(--hero-h) - 56px) !important;
		height: calc(var(--hero-h) - 56px) !important;
	}
	.latest-text {
		grid-area: text;
		align-self: end;
		display: flex;
		flex-direction: column;
		align-items: flex-start;
		min-width: 0;
	}
	.glass {
		background: color-mix(in srgb, var(--on-deep) 16%, transparent);
		color: var(--on-deep);
		backdrop-filter: blur(8px);
	}
	.btn.glass {
		border-color: color-mix(in srgb, var(--on-deep) 24%, transparent);
	}
	.btn.glass:hover {
		background: color-mix(in srgb, var(--on-deep) 24%, transparent);
		color: var(--on-deep);
	}
	.chip.glass {
		gap: 8px;
		padding: 4px 12px;
	}
	.heard {
		overflow: hidden;
		min-width: 0;
	}
	.heard-parts {
		display: flex;
		flex-wrap: wrap;
		margin-left: -13px;
	}
	.heard-parts > span {
		position: relative;
		padding-left: 13px;
		white-space: nowrap;
	}
	.heard-parts > span::before {
		content: '';
		position: absolute;
		left: 5px;
		top: 50%;
		width: 3px;
		height: 3px;
		margin-top: -1.5px;
		border-radius: 50%;
		background: currentColor;
		opacity: 0.75;
	}
	.latest h2 {
		margin-top: 14px;
		font-size: clamp(28px, 6cqw, 44px);
		line-height: 1.04;
		letter-spacing: -0.015em;
		overflow-wrap: anywhere;
	}
	.latest .latin {
		margin-top: 6px;
		font-size: 18px;
		color: color-mix(in srgb, var(--on-deep) 76%, transparent);
	}
	.latest-facts {
		display: flex;
		flex-wrap: wrap;
		gap: 8px 20px;
		margin-top: 18px;
		font-size: 14.5px;
		color: var(--on-deep);
	}
	.latest-facts > span {
		display: inline-flex;
		align-items: center;
		gap: 8px;
	}
	.latest-facts :global(.word) {
		font-size: 14.5px;
		color: var(--on-deep);
	}
	.latest-acts {
		grid-area: acts;
		align-self: start;
		display: flex;
		align-items: center;
		flex-wrap: wrap;
		gap: 10px;
	}
	.no-clip {
		flex: 1 1 100%;
		font-size: 13.5px;
		color: color-mix(in srgb, var(--on-deep) 80%, transparent);
	}

	.live-card {
		display: flex;
		flex-direction: column;
		min-width: 0;
		padding: 22px 24px;
	}
	.live-card h2 {
		display: flex;
		align-items: center;
		gap: 10px;
		font-size: 15.5px;
		font-weight: 650;
		letter-spacing: -0.005em;
	}
	.feed {
		display: flex;
		flex-direction: column;
		margin: 10px 0 0;
		padding: 0;
		list-style: none;
	}
	.feed li {
		animation: rise 0.35s ease both;
	}
	.feed-row {
		display: grid;
		grid-template-columns: 34px minmax(0, 1fr) auto;
		align-items: center;
		gap: 12px;
		padding: 5px 0;
		color: var(--on-deep);
	}
	.feed-text {
		display: flex;
		flex-direction: column;
		min-width: 0;
	}
	.feed-name {
		font-size: 15.5px;
		line-height: 1.25;
		white-space: nowrap;
		overflow: hidden;
		text-overflow: ellipsis;
	}
	a.feed-row:hover .feed-name {
		text-decoration: underline;
	}
	.feed-meta {
		display: flex;
		align-items: center;
		gap: 7px;
		min-width: 0;
		font-size: 12.5px;
		line-height: 16px;
		color: var(--on-deep-2);
		white-space: nowrap;
	}
	.feed-meta :global(.word) {
		font-size: 12.5px;
	}
	.feed-count {
		flex: none;
		font-variant-numeric: tabular-nums;
	}
	.feed-when {
		font-size: 13px;
		color: var(--on-deep-2);
		white-space: nowrap;
	}
	.feed-when.now {
		display: inline-flex;
		align-items: center;
		gap: 7px;
		font-weight: 650;
		color: var(--on-deep);
	}
	.feed-when.now .pulse {
		width: 7px;
		height: 7px;
	}
	.feed-none {
		margin-top: 14px;
		font-size: 14px;
		color: var(--on-deep-2);
	}
	/* The way to the page that is all about now: quiet, at the foot of what it continues. */
	.live-link {
		display: inline-flex;
		align-items: center;
		align-self: flex-start;
		gap: 7px;
		margin-top: auto;
		padding-top: 10px;
		font-size: 14px;
		font-weight: 650;
		color: var(--on-deep);
	}
	.live-link:hover {
		color: var(--on-deep);
		text-decoration: underline;
	}

	/* ---- the day so far: its figures, and the day hour by hour as a chart ---- */
	.sofar-row {
		display: grid;
		grid-template-columns: minmax(0, 1fr);
		gap: 20px;
		margin-top: 20px;
	}
	.sofar-row.with-picture {
		grid-template-columns: minmax(0, 1fr) minmax(240px, 320px);
	}
	.sofar {
		min-width: 0;
		padding: 22px 26px 20px;
		container-type: inline-size;
	}
	.sofar-head {
		display: flex;
		align-items: baseline;
		justify-content: space-between;
		gap: 8px 16px;
		flex-wrap: wrap;
		margin-bottom: 20px;
	}
	.figures {
		display: grid;
		grid-template-columns: repeat(var(--count), minmax(0, 1fr));
		margin: 0 0 24px;
	}
	.figures div {
		display: flex;
		flex-direction: column;
		min-width: 0;
		padding: 0 24px;
		border-left: 1px solid var(--line);
	}
	.figures div:first-child {
		padding-left: 0;
		border-left: 0;
	}
	.figures dd {
		margin: 0;
	}
	.figures .figure {
		margin-top: 8px;
		white-space: nowrap;
	}
	.figures .bird-name {
		margin-top: 8px;
		font-size: 24px;
		line-height: 30px;
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}
	.unit {
		font-size: 17px;
		font-weight: 600;
		letter-spacing: 0;
	}
	.figures .figure-note {
		margin-top: 7px;
		font-size: 13.5px;
		line-height: 1.35;
		color: var(--ink-3);
	}
	.chart-title {
		margin-bottom: 8px;
		font-size: 13.5px;
		font-weight: 650;
		letter-spacing: 0;
		color: var(--ink-2);
	}
	@container (max-width: 640px) {
		.figures {
			grid-template-columns: repeat(2, minmax(0, 1fr));
			gap: 18px 0;
		}
		.figures div:nth-child(odd) {
			padding-left: 0;
			border-left: 0;
		}
		.figures div {
			padding-right: 12px;
			padding-left: 18px;
		}
		/* Two to a row, a longer figure ("11 AM – Noon") has no room on one line: it takes two, and
		   never runs off its card. */
		.figures .figure {
			white-space: normal;
			overflow-wrap: anywhere;
			line-height: 1.1;
		}
	}
	.picture {
		display: flex;
		flex-direction: column;
		margin: 0;
		overflow: hidden;
	}
	/* Beside the day's card the picture is as tall as that card and no taller: all of it shows,
	   whatever its shape. */
	.picture-frame {
		position: relative;
		flex: 1 1 0;
		min-height: 180px;
		overflow: hidden;
		background: var(--sunken);
	}
	.picture-frame::before {
		content: '';
		position: absolute;
		inset: -28px;
		background: var(--picture) center / cover no-repeat;
		filter: blur(22px);
		opacity: 0.8;
	}
	.picture img {
		position: absolute;
		inset: 0;
		display: block;
		width: 100%;
		height: 100%;
		object-fit: contain;
	}
	.picture figcaption {
		padding: 10px 16px 12px;
		font-size: 13.5px;
		color: var(--ink-2);
	}
	.picture .from {
		color: var(--ink-3);
	}
	.camera-quiet {
		font-size: 13.5px;
		color: var(--ink-3);
	}

	/* ---- heard today: one line for each bird ---- */
	.heard-tools {
		display: flex;
		align-items: center;
		flex-wrap: wrap;
		gap: 10px;
	}
	.heard-choices {
		display: flex;
		align-items: center;
		gap: 10px;
	}
	.find {
		display: flex;
		align-items: center;
		gap: 8px;
		width: 230px;
		height: 38px;
		padding: 0 14px;
		border: 1px solid var(--line-2);
		border-radius: 999px;
		background: var(--surface);
		color: var(--ink-3);
	}
	.find:focus-within {
		border-color: var(--moss);
		box-shadow: 0 0 0 3px var(--moss-soft);
	}
	.find input {
		flex: 1;
		min-width: 0;
		border: 0;
		outline: 0;
		background: transparent;
		color: var(--ink);
		font-size: 14px;
	}
	.text-button {
		border: 0;
		padding: 0;
		background: none;
		color: var(--moss-ink);
		font-weight: 600;
		text-decoration: underline;
	}
	.recap {
		display: flex;
		flex-direction: column;
		gap: 6px;
		margin-top: 16px;
	}
	.recap p {
		font-size: 15px;
	}
	.birds {
		overflow: hidden;
	}
	/* A bird's line: its picture and name, its day from midnight to midnight, its detections, when
	   it was last heard, how sure the station was, and its latest recording to play. Every column's
	   heading starts where the column does. The day's small chart takes whatever room the names
	   leave: its bars are wide enough to tell apart and to point at. */
	.cols {
		display: grid;
		grid-template-columns: minmax(230px, 1fr) minmax(150px, 1.35fr) 104px 92px 132px;
		gap: 16px;
		align-items: center;
	}
	/* The heading over the small charts is their scale: midnight, noon, midnight. */
	.day-scale {
		display: flex;
		justify-content: space-between;
		font-weight: 500;
	}
	.birds-head {
		/* (As wide as a line's link, which stops short of the play button beside it.) */
		padding: 12px calc(20px + 36px + 16px) 12px 20px;
		border-bottom: 1px solid var(--line);
		font-size: 12.5px;
		font-weight: 600;
		color: var(--ink-3);
		white-space: nowrap;
	}
	.bird-rows {
		margin: 0;
		padding: 0;
		list-style: none;
	}
	.bird-row {
		display: grid;
		grid-template-columns: minmax(0, 1fr) 36px;
		gap: 16px;
		align-items: center;
		padding-right: 20px;
		border-top: 1px solid var(--line);
		transition: background-color 0.16s ease;
	}
	.bird-row:first-child {
		border-top: 0;
	}
	.bird-row:hover {
		background: color-mix(in oklab, var(--sunken) 55%, var(--surface));
	}
	.bird-link {
		padding: 12px 0 12px 20px;
		color: var(--ink);
	}
	.bird-link:focus-visible {
		outline-offset: -2px;
		border-radius: 12px;
	}
	.who {
		display: flex;
		align-items: center;
		gap: 14px;
		min-width: 0;
	}
	.who-text {
		display: flex;
		flex-direction: column;
		min-width: 0;
	}
	/* (A name is never cut short: it takes a second line where it must.) */
	.who .bird-name {
		font-size: 17px;
		line-height: 1.2;
		overflow-wrap: anywhere;
	}
	.who .latin {
		font-size: 13.5px;
		line-height: 1.3;
		overflow-wrap: anywhere;
	}
	.who .chip {
		flex: none;
	}
	.phone-line {
		display: none;
	}
	.col-dets {
		display: flex;
		flex-direction: column;
		min-width: 0;
		line-height: 1.3;
	}
	.count {
		font-size: 15px;
		font-weight: 600;
	}
	.in-visits {
		font-size: 12.5px;
		color: var(--ink-3);
		white-space: nowrap;
	}
	.bird-link .col-last {
		font-size: 14px;
		color: var(--ink-2);
		white-space: nowrap;
	}
	.col-last .chip {
		gap: 7px;
	}
	.col-last .pulse {
		width: 7px;
		height: 7px;
	}
	.col-play {
		display: grid;
		place-items: center;
	}
	.more {
		display: flex;
		align-items: center;
		justify-content: center;
		gap: 6px;
		width: 100%;
		height: 50px;
		border: 0;
		border-top: 1px solid var(--line);
		background: transparent;
		color: var(--moss-ink);
		font-size: 14px;
		font-weight: 600;
	}
	.more:hover {
		background: var(--sunken);
	}

	/* ---- what is left to set up (for whoever runs the station) ---- */
	.checklist {
		display: flex;
		flex-direction: column;
		gap: 14px;
		margin-bottom: 22px;
		padding: 20px 22px;
		border-color: var(--moss);
	}
	.checklist-head {
		display: flex;
		align-items: flex-start;
		justify-content: space-between;
		gap: 12px 20px;
		flex-wrap: wrap;
	}
	.checklist-text {
		display: flex;
		flex-direction: column;
		gap: 4px;
	}
	.checklist h2 {
		font-size: 21px;
	}
	.hint {
		font-size: 13.5px;
		color: var(--ink-3);
	}
	.checklist.slim {
		padding: 14px 18px;
		border-color: var(--line);
	}
	.checklist.slim h2 {
		font-size: 15px;
		font-weight: 650;
		letter-spacing: -0.005em;
	}
	.checklist-actions {
		display: flex;
		gap: 8px;
		flex-wrap: wrap;
	}
	.checklist ul {
		list-style: none;
		margin: 0;
		padding: 0;
		display: grid;
		grid-template-columns: repeat(auto-fill, minmax(260px, 1fr));
		gap: 10px 24px;
	}
	.checklist li {
		display: grid;
		grid-template-columns: 22px minmax(0, 1fr);
		gap: 10px;
		align-items: start;
	}
	.tick {
		display: grid;
		place-items: center;
		width: 22px;
		height: 22px;
		border: 1.5px solid var(--line-2);
		border-radius: 999px;
	}
	.done .tick {
		border-color: transparent;
		background: var(--moss-soft);
		color: var(--moss-ink);
	}
	.what {
		display: flex;
		flex-direction: column;
		gap: 2px;
		color: var(--ink);
	}
	.what .t {
		font-size: 14.5px;
		font-weight: 600;
		line-height: 22px;
	}
	.what .d {
		font-size: 13px;
		color: var(--ink-3);
	}
	.done .what .t {
		font-weight: 400;
		color: var(--ink-3);
	}
	a.what:hover .t {
		text-decoration: underline;
	}
	.setup-nudge {
		display: flex;
		align-items: center;
		gap: 14px;
		margin-bottom: 22px;
		padding: 14px 18px;
		color: var(--ink);
	}
	.setup-nudge:hover {
		border-color: var(--line-2);
	}
	.nudge-text {
		flex: 1;
		display: flex;
		flex-direction: column;
		gap: 2px;
		font-size: 14px;
	}
	.nudge-text span {
		color: var(--ink-3);
	}

	/* ---- narrower windows ---- */
	/* Under this width the latest bird has the row to itself, and live activity comes after it. */
	@media (max-width: 1179px) {
		.first-row {
			--hero-h: 300px;
			grid-template-columns: minmax(0, 1fr);
		}
		.sofar-row.with-picture {
			grid-template-columns: minmax(0, 1fr);
		}
		.picture-frame {
			flex: none;
			min-height: 0;
		}
		.picture img {
			position: relative;
			height: auto;
			max-height: 440px;
		}
		.cols {
			grid-template-columns: minmax(0, 1.5fr) minmax(100px, 1fr) 92px 84px 92px;
		}
		/* How sure the station was is said under its bars here, and what a bird is marked with goes
		   under its name: so that the names keep their room. */
		.bird-link .col-sure :global(.meter) {
			flex-direction: column;
			align-items: flex-start;
			gap: 4px;
		}
		.bird-link .col-sure :global(.word) {
			font-size: 12.5px;
		}
		.who {
			display: grid;
			grid-template-columns: 48px minmax(0, 1fr);
			gap: 4px 14px;
		}
		.who :global(.plate) {
			grid-row: 1 / span 2;
		}
		.who .chip {
			grid-column: 2;
			justify-self: start;
		}
	}
	@media (max-width: 760px) {
		.today-top {
			padding: 4px 0 18px;
		}
		.when {
			font-size: 12.5px;
			margin-bottom: 8px;
		}
		.first-row {
			gap: 14px;
		}
		.latest {
			min-height: 0;
			border-radius: 22px;
		}
		.latest-in {
			grid-template-columns: 118px minmax(0, 1fr);
			grid-template-areas:
				'art text'
				'acts acts';
			gap: 16px;
			min-height: 0;
			padding: 16px;
		}
		.latest-art {
			border-radius: 16px;
			box-shadow: 0 10px 24px rgb(0 0 0 / 0.3);
		}
		.latest-art :global(.plate) {
			width: 118px !important;
			height: 118px !important;
			border-radius: 16px !important;
		}
		.latest-text {
			align-self: center;
		}
		/* (When it was heard may need two lines beside the photo.) */
		.chip.glass {
			border-radius: 14px;
			white-space: normal;
		}
		.latest h2 {
			margin-top: 9px;
			font-size: 25px;
			line-height: 1.08;
		}
		.latest .latin {
			margin-top: 3px;
			font-size: 14px;
		}
		.latest-facts {
			gap: 5px 14px;
			margin-top: 9px;
			font-size: 13px;
		}
		.latest-facts :global(.word) {
			font-size: 13px;
		}
		.latest-acts .btn-gold {
			flex: 1 1 auto;
		}
		.live-card {
			padding: 18px;
		}
		.sofar-row {
			margin-top: 14px;
		}
		.sofar {
			padding: 18px 18px 16px;
		}
		.heard-tools {
			flex: 1 1 100%;
		}
		.find {
			flex: 1 1 100%;
			width: auto;
			height: 44px;
		}
		/* The find box has a line to itself, and the two choices share the next: the order at its
		   start, the view at its end. */
		.heard-choices {
			flex: 1 1 100%;
			justify-content: space-between;
		}
		.heard-choices .seg {
			flex: none;
		}
		.heard-choices .seg button {
			height: 44px;
			padding: 0 10px;
		}
		.birds-head {
			display: none;
		}
		/* (The small chart is a bar for each hour here: 24 of them, a pixel and a half each.) */
		.cols {
			grid-template-columns: minmax(0, 1fr) 59px;
			gap: 10px;
		}
		.bird-row {
			grid-template-columns: minmax(0, 1fr) 44px;
			gap: 8px;
			padding-right: 8px;
		}
		.bird-link {
			padding: 10px 0 10px 14px;
		}
		.col-dets,
		.col-last,
		.bird-link .col-sure,
		.who .latin {
			display: none;
		}
		.who {
			gap: 4px 12px;
		}
		.who .bird-name {
			font-size: 16px;
		}
		.phone-line {
			display: block;
			font-size: 12.5px;
			line-height: 1.35;
			color: var(--ink-3);
			white-space: nowrap;
			overflow: hidden;
			text-overflow: ellipsis;
		}
	}
	/* On the narrowest phones the view's two buttons keep their pictures and lose their words (a
	   screen reader still says them), so that the two choices go on sharing a line. */
	@media (max-width: 389px) {
		.seg.as button {
			width: 44px;
			justify-content: center;
			position: relative;
		}
		.as-word {
			position: absolute;
			width: 1px;
			height: 1px;
			overflow: hidden;
			clip-path: inset(50%);
			white-space: nowrap;
		}
	}
</style>
