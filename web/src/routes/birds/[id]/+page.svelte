<script lang="ts">
	import { untrack } from 'svelte';
	import { page } from '$app/state';
	import BirdArt from '$components/BirdArt.svelte';
	import BirdAtStation from '$components/BirdAtStation.svelte';
	import PhotoCredit from '$components/PhotoCredit.svelte';
	import Icon, { type IconName } from '$components/Icon.svelte';
	import Meter from '$components/Meter.svelte';
	import PlayButton from '$components/PlayButton.svelte';
	import ShowMore, { capped, overLimit } from '$components/ShowMore.svelte';
	import Spectrogram from '$components/Spectrogram.svelte';
	import BirdDetails from '$components/insights/BirdDetails.svelte';
	import { choices } from '$lib/address.svelte';
	import { api, ApiError, type BirdEvent, type BirdVisit, type SpeciesDetail } from '$lib/api';
	import { dismissable } from '$lib/dismiss';
	import { copyText } from '$lib/copy';
	import { confidenceWord, dayWord, fixed, hourLabel, isoDay, localMinutes, number, plural, shiftDate, shortDate, time } from '$lib/format';
	import { hourSpan, tips } from '$lib/tip';
	import { insights, type BirdInsights } from '$lib/insights';
	import { nowPlaying, type Playing } from '$lib/nowplaying.svelte';
	import { auth } from '$lib/auth.svelte';
	import { photos } from '$lib/photos.svelte';
	import { presenceLabel, type Moves } from '$lib/presence';
	import { station } from '$lib/station.svelte';

	let d = $state<SpeciesDetail | null>(null);
	let moves = $state<Moves>({});
	// Its patterns (streaks, how sure its IDs usually are): one of the opening facts, and the Patterns part.
	let details = $state<BirdInsights | null>(null);
	let detailsError = $state<string | null>(null);
	let error = $state<string | null>(null);
	let missing = $state(false);
	let noteText = $state('');
	let saving = $state(false);
	let confirmDelete = $state<number | null>(null);
	let armedAt = 0;
	let toast = $state<string | null>(null);
	let visits = $state<BirdVisit[]>([]);
	let visitGap = $state(5);

	// Which part of the page is open, and whether the week's visits are shown whole: in the address
	// (lib/address.svelte.ts), so Back returns to the bird as it was left and a link can open a part.
	const c = choices({ tab: 'overview', visits: false as boolean });

	const id = $derived(Number(page.params.id));
	const tz = $derived(station.tz);

	$effect(() => {
		const wanted = id;
		d = null;
		moves = {};
		details = null;
		detailsError = null;
		error = null;
		missing = false;
		visits = [];
		api.birdVisits(wanted).then(
			(v) => {
				if (wanted !== id) return;
				visits = v.items;
				visitGap = v.gap_minutes;
			},
			() => {}
		);
		// New here, back or gone quiet: Migration's call, the same lists the Birds page shows.
		api.movement().then(
			(m) => {
				if (wanted === id)
					moves = { arrival: m.arrivals.find((a) => a.species_id === wanted), gone: m.departed.find((g) => g.species_id === wanted) };
			},
			() => {}
		);
		insights.bird(wanted).then(
			(v) => {
				if (wanted === id) details = v;
			},
			(e) => {
				if (wanted === id) detailsError = e instanceof Error ? e.message : String(e);
			}
		);
		api.speciesDetail(wanted).then(
			(v) => {
				if (wanted === id) d = v;
			},
			(e) => {
				if (wanted !== id) return;
				if (e instanceof ApiError && e.status === 404) missing = true;
				else error = e instanceof Error ? e.message : String(e);
			}
		);
	});

	/** Its rules or its data changed: read the bird again (and its visits, which deleting can change). */
	async function reload() {
		const wanted = id;
		const [fresh, recent] = await Promise.all([api.speciesDetail(wanted), api.birdVisits(wanted).catch(() => null)]);
		if (wanted !== id) return;
		d = fresh;
		if (recent) visits = recent.items;
	}

	async function togglePin(r: BirdEvent) {
		if (!r.clip) return;
		const at = id;
		try {
			await api.pinRecordings([r.id], !r.clip.pinned);
			const now = await api.speciesDetail(at);
			if (at !== id) return; // gone on to another bird meanwhile
			d = now;
			say(r.clip.pinned ? 'Unpinned' : 'Pinned. It won’t be removed automatically.');
		} catch {
			say('That didn’t work. Try again.');
		}
	}

	/** "Today", "Yesterday" or the date of a moment, on the station's calendar. */
	const dayOf = (ms: number) => dayWord(isoDay(ms, tz), d?.today);

	/** A recording of this bird, for the player at the foot of the app. */
	const clipOf = (src: string | null | undefined, ms: number, detection: number | null, note = ''): Playing | null =>
		src && d ? { src, title: d.species.common_name, sub: `${dayOf(ms)}, ${time(ms, tz)}${note}`, sci: d.species.sci_name, detection } : null;

	function say(message: string) {
		toast = message;
		setTimeout(() => {
			if (toast === message) toast = null;
		}, 2600);
	}

	async function toggleFavorite() {
		if (!d) return;
		const next = d.prefs.favorite ? 0 : 1;
		d.prefs.favorite = next;
		try {
			await api.setPrefs(id, { favorite: next === 1 });
		} catch {
			d.prefs.favorite = next ? 0 : 1;
			say('Couldn’t save that. Is the station online?');
		}
	}

	// The photo: another one, or none, from the round button beside Share (what BirdNET-Pi Enhanced
	// called "Blacklist this image"). What came of it is written over the photo.
	let photoOpen = $state(false);
	let photoBusy = $state(false);
	let photoNote = $state<string | null>(null);
	$effect(() => {
		void id;
		untrack(() => {
			photoOpen = false;
			photoNote = null;
		});
	});

	async function choosePhoto(action: 'another' | 'drawing' | 'photo') {
		if (!d) return;
		const { species_id, sci_name, common_name } = d.species;
		photoBusy = true;
		photoNote = null;
		try {
			const r = await api.choosePhoto(species_id, action);
			photos.put(sci_name, r.photo);
			photoNote = r.same
				? `That’s the only freely licensed photo of the ${common_name} Wrennie could find.`
				: r.status === 'none'
					? `Wrennie couldn’t find a freely licensed photo of the ${common_name}, so it’s shown without one.`
					: null;
			photoOpen = false;
		} catch (e) {
			photoNote = e instanceof Error ? e.message : String(e);
		} finally {
			photoBusy = false;
		}
	}

	async function share() {
		if (!d) return;
		const url = location.href;
		// (A station opened over plain http gets neither a share sheet nor a clipboard from the browser.)
		if (navigator.share) {
			try {
				await navigator.share({ title: d.species.common_name, url });
			} catch {
				/* the viewer closed the share sheet */
			}
		} else say((await copyText(url)) ? 'Link copied' : 'The link couldn’t be copied. Copy it from your browser’s address bar.');
	}

	async function addNote(e: SubmitEvent) {
		e.preventDefault();
		if (!d || !noteText.trim()) return;
		saving = true;
		const at = d;
		try {
			const note = await api.addNote(at.species.species_id, noteText.trim());
			at.notes = [note, ...at.notes];
			noteText = '';
		} catch (err) {
			say(err instanceof Error ? `Couldn’t save the note: ${err.message}` : 'Couldn’t save the note');
		} finally {
			saving = false;
		}
	}

	async function deleteNote(noteId: number) {
		if (!d) return;
		if (confirmDelete !== noteId) {
			confirmDelete = noteId;
			armedAt = Date.now();
			setTimeout(() => {
				if (confirmDelete === noteId) confirmDelete = null;
			}, 4000);
			return;
		}
		if (Date.now() - armedAt < 350) return; // a double-click is not a confirmation
		try {
			await api.deleteNote(noteId);
			d.notes = d.notes.filter((n) => n.id !== noteId);
		} catch {
			say('Couldn’t delete the note');
		}
		confirmDelete = null;
	}

	// ---- derived views -------------------------------------------------------

	const sunriseHour = $derived.by(() => {
		const s = station.info?.sun?.sunrise_utc_ms;
		return s ? localMinutes(s, tz) / 60 : 6.5;
	});
	const sunsetHour = $derived.by(() => {
		const s = station.info?.sun?.sunset_utc_ms;
		return s ? localMinutes(s, tz) / 60 : 19;
	});
	const percent = (share: number) => `${Math.round(share * 100)}%`;

	// When in the day it is heard, over the last 30 days: the finding as a sentence (with the share
	// of its detections that backs it), and the bars that show it.
	const rhythm = $derived.by(() => {
		if (!d) return null;
		const r = d.rhythm;
		const total = r.reduce((a, b) => a + b, 0);
		if (!total) return { total, enough: false, start: 0, bars: r.map((_, h) => ({ h: 3, cls: '', said: `Not heard\n${hourSpan(h, hourLabel)}, over the last 30 days` })), said: ['Not heard in the last 30 days.', '', ''] };
		// Twenty detections on five days is the least that says anything about a daily pattern.
		const since = shiftDate(d.today, -30);
		const recentDays = Object.keys(d.calendar.days).filter((day) => day >= since).length;
		const enough = total >= 20 && recentDays >= 5;
		// Its busiest three hours in a row.
		let start = 0;
		let best = -1;
		for (let h = 0; h < 24; h++) {
			const sum = r[h] + r[(h + 1) % 24] + r[(h + 2) % 24];
			if (sum > best) [best, start] = [sum, h];
		}
		const max = Math.max(...r);
		const inWindow = (h: number) => (h - start + 24) % 24 < 3;
		const nightShare = [21, 22, 23, 0, 1, 2, 3, 4].reduce((a, h) => a + r[h], 0) / total;
		const beforeNoon = r.slice(0, 12).reduce((a, b) => a + b, 0) / total;
		const outside = r.map((v, h) => ({ v, h })).filter(({ h }) => Math.min(Math.abs(h - start - 1), 24 - Math.abs(h - start - 1)) > 3);
		const encore = outside.sort((a, b) => b.v - a.v)[0];
		const from = hourLabel(start);
		const to = hourLabel((start + 3) % 24);
		// [what it is, the part that carries it, the rest]
		let said: [string, string, string];
		if (!enough) said = [`Too few detections in the last 30 days to tell its daily pattern (${plural(total, 'detection')}).`, '', ''];
		else if (nightShare >= 0.6) said = ['A night voice: ', `${percent(nightShare)} of its detections`, ` come between ${hourLabel(21)} and ${hourLabel(5)}.`];
		else if (Math.abs(start + 1 - sunriseHour) <= 2.5)
			said = [
				'A dawn singer: ',
				`${percent(best / total)} of its detections`,
				` come between ${from} and ${to}${encore && encore.v >= max * 0.35 ? `, with a smaller burst around ${hourLabel(encore.h)}` : ''}.`
			];
		else if (beforeNoon >= 0.66) said = ['Mostly a morning bird: ', `${percent(beforeNoon)} of its detections`, ` come before ${hourLabel(12).toLowerCase()}.`];
		else said = ['Busiest from ', `${from} to ${to}`, `: ${percent(best / total)} of its detections.`];
		return {
			total,
			enough,
			start,
			said,
			bars: r.map((v, h) => ({ h: v ? 4 + (v / max) * 116 : 3, cls: v ? (inWindow(h) ? 'top' : 'on') : '', said: `${v ? plural(v, 'detection') : 'Not heard'}\n${hourSpan(h, hourLabel)}, over the last 30 days` }))
		};
	});

	const status = $derived(d?.presence ? presenceLabel(d.presence, d.stats.last_date, moves) : null);
	// Heard, but nothing of it counts: it waits for a yes, is set aside or left out, or was only heard faintly.
	const possibleOnly = $derived(!!d && d.stats.days_heard === 0);

	// Where it stands, in a word or two over its name: only what the facts under the photo don't say.
	// (A bird that doesn't count has no facts there: its name says so, and "At your station" says why.)
	// A bird the station has never heard says so by the station's name, where that is short enough
	// to read as a label ("Not heard at Maple Lane yet").
	const notHeard = $derived.by(() => {
		const name = station.info?.name?.trim() ?? '';
		return name && name.length <= 22 ? `Not heard at ${name} yet` : 'Not heard here yet';
	});

	const tags = $derived.by(() => {
		if (!d) return [];
		const out: { text: string; cls: string; icon?: IconName }[] = [];
		if (possibleOnly) {
			const stands = d.stats.standing;
			out.push(
				stands === 'waits'
					? { text: 'Waits for your approval', cls: 'chip-ember' }
					: stands === 'never'
						? { text: 'Left out', cls: 'chip-quiet' }
						: stands === 'aside' || stands === 'dropped'
							? { text: 'Set aside', cls: 'chip-quiet' }
							: { text: d.stats.detections ? 'Not counted yet' : notHeard, cls: 'chip-quiet' }
			);
			if (d.stats.detections && d.stats.faint_last) out.push({ text: `Last heard ${shortDate(d.stats.faint_last)}`, cls: 'chip-quiet' });
			return out;
		}
		if (status?.tone === 'ember') out.push({ text: status.text, cls: status.text === 'New here' ? 'chip-new' : 'chip-ember' });
		else if (status?.tone === 'quiet' && moves.gone) out.push({ text: status.text, cls: 'chip-quiet' });
		if (d.stats.night) out.push({ text: 'Night bird', cls: 'chip-quiet', icon: 'moon' });
		return out;
	});

	const chips = $derived.by(() => {
		if (!d) return [];
		const s = d.stats;
		const out: { text: string; cls: string; icon?: IconName }[] = [];
		if (s.visits_today) out.push({ text: `${plural(s.visits_today, 'visit')} today`, cls: 'chip-quiet' });
		if (s.rank_30d && s.rank_30d <= 3) out.push({ text: s.rank_30d === 1 ? 'Your #1 singer this month' : `#${s.rank_30d} singer this month`, cls: 'chip-ember' });
		return out;
	});

	const withYear = (iso: string) => {
		const [y, m, day] = iso.split('-').map(Number);
		return new Date(Date.UTC(y, m - 1, day)).toLocaleDateString(undefined, { timeZone: 'UTC', month: 'short', day: 'numeric', year: 'numeric' });
	};
	const daysBetween = (a: string, b: string) => Math.round((Date.parse(`${b}T00:00:00Z`) - Date.parse(`${a}T00:00:00Z`)) / 86400000);

	// The facts that matter, in a strip under the photo: a label, the fact, and a line that places it.
	const strip = $derived.by(() => {
		if (!d || possibleOnly) return [];
		const s = d.stats;
		const out: { label: string; value: string; sub: string }[] = [];
		if (s.first_date) out.push({ label: 'First heard', value: withYear(s.first_date), sub: `${plural(s.events, 'detection')} since` });
		if (s.last_date) {
			const ago = daysBetween(s.last_date, d.today);
			out.push({
				label: 'Last heard',
				value: dayWord(s.last_date, d.today),
				sub:
					ago === 0 && s.last_utc_ms
						? `at ${time(s.last_utc_ms, tz)}`
						: d.presence?.days_last_7
							? `on ${d.presence.days_last_7} of the last 7 days`
							: `${plural(ago, 'day')} ago`
			});
		}
		out.push({ label: 'Days heard', value: number(s.days_heard), sub: `of ${plural(s.days_listening, 'listening day')}` });
		if (rhythm?.enough)
			out.push({
				label: s.night ? 'Calls most' : 'Sings most',
				value: `${hourLabel(rhythm.start)} – ${hourLabel((rhythm.start + 3) % 24)}`,
				sub: 'over the last 30 days'
			});
		return out;
	});

	const LEVELS = ['var(--heat-0)', 'var(--heat-1)', 'var(--heat-2)', 'var(--heat-3)', 'var(--heat-4)'];
	const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
	const MONTH_NAMES = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];
	/** Days heard only faintly: hatched, so they read as kept but not counted. */
	const FAINT = 'repeating-linear-gradient(135deg, var(--heat-2) 0 1.5px, var(--heat-0) 1.5px 4px)';

	const cal = $derived.by(() => {
		// (A bird the station has never heard has no days to show: its year is the one "At your
		// station" draws, of how often it is around.)
		if (!d || (possibleOnly && !d.stats.detections)) return null;
		const year = d.calendar.year;
		const start = Date.UTC(year, 0, 1);
		const lead = new Date(start).getUTCDay();
		const length = (Date.UTC(year + 1, 0, 1) - start) / 86400000;
		const counts = Object.values(d.calendar.days).sort((a, b) => a - b);
		const q = (p: number) => (counts.length ? counts[Math.min(counts.length - 1, Math.floor(p * counts.length))] : 0);
		const cuts = [q(0.25), q(0.5), q(0.75)];
		const first = d.stats.first_listening_date ?? d.today;
		const faintDays = new Set(d.calendar.faint);
		const cells: { date: string; n: number; faint: boolean; bg: string; today: boolean; live: boolean }[] = [];
		for (let i = 0; i < lead; i++) cells.push({ date: '', n: 0, faint: false, bg: '', today: false, live: false });
		let listened = 0;
		let heard = 0;
		let faint = 0;
		for (let i = 0; i < length; i++) {
			const date = new Date(start + i * 86400000).toISOString().slice(0, 10);
			const n = d.calendar.days[date] ?? 0;
			const live = date <= d.today && date >= first;
			const isFaint = !n && faintDays.has(date);
			if (live) {
				listened++;
				if (n) heard++;
				if (isFaint) faint++;
			}
			const level = n === 0 ? 0 : n <= cuts[0] ? 1 : n <= cuts[1] ? 2 : n <= cuts[2] ? 3 : 4;
			cells.push({ date, n, faint: isFaint, bg: isFaint ? FAINT : LEVELS[level], today: date === d.today, live });
		}
		const months = MONTHS.map((label, m) => ({ label, col: Math.floor((lead + (Date.UTC(year, m, 1) - start) / 86400000) / 7) + 1 }));
		// The engine's listening days (as Insights counts them), not every calendar day since the start.
		listened = year === Number(d.today.slice(0, 4)) ? d.stats.days_listening_year : listened;

		// The finding: which months of the year it was heard in, of those the station listened in.
		const thisMonth = year === Number(d.today.slice(0, 4)) ? Number(d.today.slice(5, 7)) - 1 : 11;
		const heardIn = new Set(Object.keys(d.calendar.days).map((day) => Number(day.slice(5, 7)) - 1));
		const listenedIn = (d.monthly[String(year)] ?? []).map((v, m) => (v !== null && m <= thisMonth ? m : -1)).filter((m) => m >= 0);
		const inMonths = listenedIn.filter((m) => heardIn.has(m));
		const oneRun = inMonths.length > 1 && inMonths.every((m, i) => i === 0 || m === inMonths[i - 1] + 1);
		const days = `${number(heard)} of ${plural(listened, 'day')}`;
		let said: [string, string, string];
		if (possibleOnly) said = [d.stats.standing === 'faint' ? 'Heard faintly on ' : 'Heard, not counted, on ', `${number(faint)} of ${plural(listened, 'day')}`, ` the station listened in ${year}.`];
		else if (!heard) said = [`Not heard in ${year}.`, '', ''];
		else if (inMonths.length < 2 || listenedIn.length < 3) said = ['Heard on ', days, ` the station listened in ${year}.`];
		else if (inMonths.length === listenedIn.length) said = ['Here in ', 'every month', ` of ${year}${thisMonth < 11 ? ' so far' : ''}: heard on ${days}.`];
		else if (oneRun) said = ['Heard from ', `${MONTH_NAMES[inMonths[0]]} to ${MONTH_NAMES[inMonths[inMonths.length - 1]]}`, `: on ${days} the station listened in ${year}.`];
		else said = ['Heard in ', `${inMonths.length} of ${listenedIn.length} months`, ` of ${year}, on ${days}.`];
		return { cells, months, cols: Math.ceil(cells.length / 7), listened, heard, faint, year, said };
	});

	// Field guides elsewhere: which, and where each keeps this bird, is the station's to say.
	const links = $derived(d?.links ?? []);

	const best = $derived(d?.best_recordings[0] ?? null);
	const bestClip = $derived(best ? clipOf(best.clip?.url, best.start_utc_ms, best.id, ' · its best recording') : null);
	// Pinned recordings say so; the rest are ranked by the model's confidence.
	const recordingLabels = $derived.by(() => {
		const ranks = ['Best recording', 'Runner-up', 'Also good'];
		let n = 0;
		return (d?.best_recordings ?? []).map((r) => (r.clip?.pinned ? 'Pinned recording' : (ranks[n++] ?? 'Also good')));
	});
	// The photo again, out of focus, as the colour behind its name.
	const glow = $derived.by(() => {
		const pic = d ? photos.get(d.species.sci_name) : undefined;
		return pic ? `url("${photos.url(pic, 'large')}")` : null;
	});

	// The parts of the page, one at a time under its opening. The part is in the address (?tab=…),
	// so a link can open one and Back returns to it.
	const parts = $derived.by(() => {
		if (!d) return [];
		const out: { key: string; label: string; count?: number }[] = [{ key: 'overview', label: 'Overview' }];
		if (d.stats.recordings || d.best_recordings.length || visits.length) out.push({ key: 'recordings', label: 'Recordings', count: d.stats.recordings || undefined });
		if (!possibleOnly) out.push({ key: 'patterns', label: 'Patterns' });
		if (auth.can('viewer')) out.push({ key: 'notes', label: 'Notes', count: d.notes.length || undefined });
		return out;
	});
	const part = $derived(parts.some((p) => p.key === c.value.tab) ? c.value.tab : 'overview');
</script>

<svelte:head><title>{d ? `${d.species.common_name} · Wrennie` : 'Bird · Wrennie'}</title></svelte:head>

<nav class="trail" aria-label="Breadcrumb">
	<a href="/birds">Birds</a>
	{#if d}<Icon name="chevRight" size={14} /><span aria-current="page">{d.species.common_name}</span>{/if}
</nav>

{#if missing}
	<section class="card lost">
		<h1 class="page-title">We don’t know that bird</h1>
		<p>There’s no bird with this address at your station. It may have been renamed or merged after a review.</p>
		<a class="btn btn-ink" href="/birds">See all birds</a>
	</section>
{:else if error}
	<p class="card lost">Couldn’t load this bird: {error}</p>
{:else if !d}
	<div class="skeleton waiting-hero" aria-hidden="true"></div>
	<div class="skeleton waiting-strip" aria-hidden="true"></div>
{:else}
	{@const name = d.species.common_name}
	<section class="hero" aria-label={name}>
		{#if glow}<div class="glow" style:background-image={glow} aria-hidden="true"></div>{/if}
		<a class="round back" href="/birds" aria-label="Back to Birds"><Icon name="chevLeft" size={20} /></a>
		<div class="hero-photo">
			<BirdArt sci={d.species.sci_name} w={420} h={328} radius={18} fluid />
			<PhotoCredit sci={d.species.sci_name} note={photoNote} />
		</div>
		<div class="hero-text">
			{#if tags.length || chips.length}
				<div class="tags">
					{#each tags as t (t.text)}
						<span class="chip {t.cls}">{#if t.icon}<Icon name={t.icon} size={13} />{/if}{t.text}</span>
					{/each}
					{#if chips.length}
						<div class="chips">
							{#each chips as c (c.text)}
								<span class="chip {c.cls}">{#if c.icon}<Icon name={c.icon} size={14} weight={2.4} />{/if}{c.text}</span>
							{/each}
						</div>
					{/if}
				</div>
			{/if}
			<div class="names">
				<h1 class="bird-name">{name}</h1>
				<p class="latin">{d.species.sci_name}</p>
			</div>
			<!-- Wikipedia's own words, as given: shown whole, with whose they are right under them; and
			     under that, whose photo it is (kept off the photo itself). -->
			<div class="about">
				{#if d.about}
					<p class="about-text">{d.about.text}</p>
					<p class="about-credit">
						From <a href={d.about.source_url} target="_blank" rel="noopener">{d.about.source}</a> ·
						<a href={d.about.license_url} target="_blank" rel="noopener">{d.about.license}</a>
					</p>
				{/if}
				<PhotoCredit sci={d.species.sci_name} line />
			</div>
			<div class="actions">
				{#if bestClip}
					{@const playing = nowPlaying.is(bestClip.src)}
					<button class="btn btn-gold lg play-best" type="button" onclick={() => nowPlaying.toggle(bestClip)}>
						<Icon name={playing ? 'pause' : 'play'} size={16} />{playing ? 'Stop its best recording' : 'Play its best recording'}
					</button>
				{/if}
				<div class="rounds">
					{#if auth.can('member')}
						<button
							class="round"
							class:on={!!d.prefs.favorite}
							type="button"
							aria-label="Favorite"
							aria-pressed={!!d.prefs.favorite}
							title={d.prefs.favorite ? 'A favorite. Press to take it off your favorites' : 'Add to favorites'}
							onclick={toggleFavorite}
						>
							<Icon name={d.prefs.favorite ? 'starFilled' : 'star'} size={19} />
						</button>
					{/if}
					<button class="round" type="button" aria-label="Share {name}" title="Share" onclick={share}><Icon name="share" size={19} /></button>
					{#if auth.can('member') && photos.enabled}
						{@const pic = photos.get(d.species.sci_name)}
						<div class="photo-choice" use:dismissable={() => (photoOpen = false)}>
							<button class="round" type="button" aria-label="Change the photo" title="Change the photo" aria-expanded={photoOpen} aria-controls="photo-choice" onclick={() => (photoOpen = !photoOpen)}>
								<Icon name="image" size={19} />
							</button>
							{#if photoOpen}
								<div class="photo-menu" id="photo-choice" role="group" aria-label="The photo">
									{#if pic}
										<button type="button" onclick={() => choosePhoto('another')} disabled={photoBusy}>{photoBusy ? 'Looking…' : 'Show another photo'}</button>
										<button type="button" onclick={() => choosePhoto('drawing')} disabled={photoBusy}>Show no photo</button>
									{:else}
										<button type="button" onclick={() => choosePhoto('photo')} disabled={photoBusy}>{photoBusy ? 'Looking…' : 'Find a photo'}</button>
									{/if}
								</div>
							{/if}
						</div>
					{/if}
				</div>
			</div>
		</div>
	</section>

	{#if strip.length}
		<dl class="strip">
			{#each strip as f (f.label)}
				<div class="cell">
					<dt>{f.label}</dt>
					<dd class="value">{f.value}</dd>
					<dd class="sub">{f.sub}</dd>
				</div>
			{/each}
			<!-- Its place is kept while the bird's patterns load, so nothing shifts when they arrive. -->
			<div class="cell">
				<dt>Typical score</dt>
				{#if details?.confidence.median != null}
					<dd class="value word"><Meter conf={details.confidence.median} />{confidenceWord(details.confidence.median)}</dd>
					<dd class="sub">{fixed(details.confidence.median, 2)} out of 1</dd>
				{:else if details || detailsError}
					<dd class="value word">Not known yet</dd>
					<dd class="sub">too few detections to say</dd>
				{:else}
					<dd class="value"><span class="skeleton waiting-word"></span></dd>
					<dd class="sub">&nbsp;</dd>
				{/if}
			</div>
		</dl>
	{/if}

	{#if parts.length > 1}
		<nav class="tabs" aria-label="Parts of this page">
			{#each parts as p (p.key)}
				<a
					href={p.key === 'overview' ? `/birds/${id}` : `/birds/${id}?tab=${p.key}`}
					class:on={part === p.key}
					aria-current={part === p.key ? 'page' : undefined}
					data-sveltekit-noscroll
					data-sveltekit-replacestate
					data-sveltekit-keepfocus
					onclick={(e) => {
						// (A plain press changes the part in place; with a key held, the browser opens the link.)
						if (e.ctrlKey || e.metaKey || e.shiftKey || e.altKey || e.button !== 0) return;
						e.preventDefault();
						c.set({ tab: p.key, visits: false });
					}}
				>
					{p.label}{#if p.count}<span class="count mono">{number(p.count)}</span>{/if}
				</a>
			{/each}
		</nav>
	{/if}

	{#if part === 'overview'}
		<!-- "At your station" is one box, placed by the layout: beside the bird's days when it counts,
		     and first on the page when it doesn't, where it says why and what a yes would do. -->
		<div class="columns" class:first={possibleOnly}>
			<div class="col main">
				{#if rhythm && !possibleOnly}
					<section class="card pane" aria-labelledby="sings-title">
						<h2 class="overline" id="sings-title">{d.stats.night ? 'When it calls' : 'When it sings'}</h2>
						{#if rhythm.said[1]}
							<p class="finding-line">{rhythm.said[0]}<strong>{rhythm.said[1]}</strong>{rhythm.said[2]}</p>
						{:else}
							<p class="plain">{rhythm.said[0]}</p>
						{/if}
						<div class="day" aria-hidden="true">
							<div class="rhythm" class:faded={!rhythm.enough}>
								<span class="night" style:left="0" style:width="{(sunriseHour / 24) * 100}%"></span>
								<span class="night" style:left="{(sunsetHour / 24) * 100}%" style:right="0"></span>
								<!-- (Each hour has the whole height of the chart to be pointed at.) -->
								<div class="rbars" use:tips>
									{#each rhythm.bars as b, h (h)}<span class="rslot" data-tip={b.said}><i class={b.cls} style:height="{b.h}px"></i></span>{/each}
								</div>
							</div>
							<div class="axis">{#each [0, 6, 12, 18, 24] as h (h)}<span>{hourLabel(h)}</span>{/each}</div>
						</div>
						<p class="caption">
							Detections by hour over the last 30 days. The shaded hours are night.
							{#if d.stats.median_first_song}
								{@const [hh, mm] = d.stats.median_first_song.split(':').map(Number)}
								{@const v = d.stats.first_song_vs_sunrise_min}
								Its first song of the day usually comes around {hh % 12 || 12}:{String(mm).padStart(2, '0')}
								{hh < 12 ? 'AM' : 'PM'}{v === null ? '' : v === 0 ? ', right at sunrise' : `, ${plural(Math.abs(v), 'minute')} ${v < 0 ? 'before' : 'after'} sunrise`}.
							{/if}
						</p>
					</section>
				{/if}

				{#if cal}
					<section class="card pane" aria-labelledby="cal-title">
						<h2 class="overline" id="cal-title">Through the year</h2>
						<p class="finding-line">{cal.said[0]}<strong>{cal.said[1]}</strong>{cal.said[2]}</p>
						<div class="cal" style:--cols={cal.cols}>
							<div class="cal-months" aria-hidden="true">
								{#each cal.months as m (m.label)}<span style:grid-column="{m.col} / span 4">{m.label[0]}<span class="rest">{m.label.slice(1)}</span></span>{/each}
							</div>
							<!-- The days are shortcuts for a mouse; the sentence above says the same to a screen reader. -->
							<div class="cal-grid" aria-hidden="true">
								{#each cal.cells as cell, i (i)}
									{#if cell.live}
										<a
											href="/journal/{cell.date}?bird={id}"
											tabindex="-1"
											title="{shortDate(cell.date)}: {cell.n ? plural(cell.n, 'detection') : cell.faint ? 'heard, not counted' : 'not heard'}"
											class:today={cell.today}
											style:background={cell.bg}
											aria-hidden="true"
										></a>
									{:else}
										<span class:blank={!cell.date} aria-hidden="true"></span>
									{/if}
								{/each}
							</div>
						</div>
						<div class="legend">
							{#if !possibleOnly}
								<span>Fewer</span>
								{#each LEVELS.slice(1) as bg (bg)}<span class="swatch" style:background={bg}></span>{/each}
								<span>More</span>
							{/if}
							{#if cal.faint}
								<span class="swatch faint-key" style:background={FAINT}></span>
								<span>{d.stats.standing === 'faint' ? 'Heard faintly, not counted' : 'Heard, not counted'}</span>
							{/if}
							<span class="legend-hint">Each square is a day{#if !possibleOnly}<span class="by-mouse">: select one to open it in the Journal</span>{/if}</span>
						</div>
					</section>
				{/if}

				{#if visits.length}
					<section class="card pane" aria-labelledby="visits-title">
						<h2 class="section-title" id="visits-title">Recent visits</h2>
						{@render visitList(capped(visits, 5, false))}
						<div class="pane-links">
							{#if overLimit(visits.length, 5)}
								<a class="more-link" href="/birds/{id}?tab=recordings" data-sveltekit-noscroll>All {visits.length} visits this week<Icon name="arrowRight" size={15} /></a>
							{/if}
							{#if d.stats.last_date}
								<a class="more-link" href="/journal/{d.stats.last_date}?bird={id}">Its last day in the Journal<Icon name="arrowRight" size={15} /></a>
							{/if}
						</div>
					</section>
				{:else if d.stats.last_date}
					<section class="card pane" aria-labelledby="visits-title">
						<h2 class="section-title" id="visits-title">Recent visits</h2>
						<p class="plain">No visits in the last seven days.</p>
						<a class="more-link" href="/journal/{d.stats.last_date}?bird={id}">Its last day in the Journal<Icon name="arrowRight" size={15} /></a>
					</section>
				{/if}
			</div>

			<div class="stand"><BirdAtStation {d} onchanged={reload} /></div>

			{#if links.length}
				<div class="col side">
					<section class="card pane" aria-labelledby="guides-title">
						<h2 class="section-title" id="guides-title">Read more elsewhere</h2>
						<div class="guides" id="guides">
							{#each links as l (l.key)}
								<a class="btn btn-line sm" href={l.href} target="_blank" rel="noopener noreferrer">{l.label}<Icon name="external" size={13} /></a>
							{/each}
						</div>
					</section>
				</div>
			{/if}
		</div>
	{:else if part === 'recordings'}
		{#if d.best_recordings.length}
			<section aria-labelledby="takes-title">
				<div class="section-head">
					<div>
						<h2 class="section-title" id="takes-title">Its best recordings</h2>
						<p>The clearest recordings of this bird at your station, each with its picture.</p>
					</div>
					<a class="btn btn-line" href="/recordings?bird={d.species.species_id}">
						Open all {number(d.stats.recordings)} in Recordings<Icon name="arrowRight" size={15} />
					</a>
				</div>
				<div class="takes">
					{#each d.best_recordings as r, i (r.id)}
						<article class="card take">
							<Spectrogram src={r.clip?.url ?? null} height={118} axis={i === 0} menu info={r.clip} detection={r.id} label="{name}, {shortDate(r.local_date)}" />
							<div class="take-meta">
								<div class="rec-words">
									<span class="rec-title">{recordingLabels[i]}</span>
									<span class="mono take-sub">{shortDate(r.local_date)} · {time(r.start_utc_ms, tz)} · {r.confidence_word}</span>
								</div>
								{@render pin(r)}
							</div>
						</article>
					{/each}
				</div>
			</section>
		{:else if d.stats.recordings}
			<p class="card lost">
				<a class="more-link" href="/recordings?bird={d.species.species_id}">Open its {plural(d.stats.recordings, 'recording')} in Recordings<Icon name="arrowRight" size={15} /></a>
			</p>
		{/if}

		{#if visits.length}
			<section class="page-section" aria-labelledby="week-title">
				<div class="section-head">
					<div>
						<h2 class="section-title" id="week-title">Visits in the last seven days</h2>
						<p>Newest first. Detections no more than {plural(visitGap, 'minute')} apart count as one visit.</p>
					</div>
				</div>
				<div class="card pane week">
					{@render visitList(capped(visits, 12, c.value.visits))}
					<ShowMore total={visits.length} limit={12} bind:open={() => c.value.visits, (open) => c.set({ visits: open })} what="visits" />
				</div>
			</section>
		{/if}
	{:else if part === 'patterns'}
		<BirdDetails {d} data={details} error={detailsError} />
	{:else if part === 'notes'}
		<section class="card pane notes" aria-labelledby="notes-title">
			<h2 class="section-title" id="notes-title">Your notes</h2>
			{#if auth.can('member')}
				<form class="note-form" onsubmit={addNote}>
					<label class="visually-hidden" for="note">Add a note about {name}</label>
					<textarea id="note" bind:value={noteText} rows="2" maxlength="4000" placeholder="Nesting in the lilac, first fledglings on June 11…"></textarea>
					<button class="btn btn-ink" type="submit" disabled={saving || !noteText.trim()}><Icon name="plus" size={16} />Add note</button>
				</form>
			{/if}
			{#each d.notes as n (n.id)}
				<figure class="note-item">
					<blockquote>{n.body}</blockquote>
					<figcaption>
						<span class="mono">{shortDate(n.local_date ?? isoDay(n.created_utc_ms, tz))}</span>
						{#if auth.can('member')}
							<button class="del" class:armed={confirmDelete === n.id} onclick={() => deleteNote(n.id)} aria-label={confirmDelete === n.id ? 'Confirm: delete this note' : 'Delete this note'}>
								<Icon name="trash" size={14} />{#if confirmDelete === n.id}Delete?{/if}
							</button>
						{/if}
					</figcaption>
				</figure>
			{:else}
				<p class="plain">{auth.can('member') ? 'Anything you notice, from nests to odd songs, stays here with the bird.' : 'No notes about this bird yet.'}</p>
			{/each}
		</section>
	{/if}

{/if}

{#snippet visitList(list: BirdVisit[])}
	<ul class="visits">
		{#each list as v (v.start_utc_ms)}
			{@const when = `${dayOf(v.start_utc_ms)} at ${time(v.start_utc_ms, tz)}`}
			<li>
				{#if v.clip_url}
					<PlayButton clip={clipOf(v.clip_url, v.start_utc_ms, v.clip_event_id ?? v.best_event_id)} label="the visit of {when}" />
				{:else}
					<span class="no-clip" title="No recording was kept"></span>
				{/if}
				<span class="v-when">
					<strong>{dayOf(v.start_utc_ms)}, {time(v.start_utc_ms, tz)}</strong>
					<span>{plural(v.events, 'detection')}{v.clip_url ? '' : ' · no recording kept'}</span>
				</span>
				<Meter conf={v.max_conf} size="sm" />
				<a class="open" href="/detections/{v.clip_event_id ?? v.best_event_id}" aria-label="Open the visit of {when}">Open</a>
			</li>
		{/each}
	</ul>
{/snippet}

{#snippet pin(r: BirdEvent)}
	{#if auth.can('member') && r.clip}
		<button class="pin" class:on={r.clip.pinned} type="button" aria-pressed={r.clip.pinned} onclick={() => togglePin(r)} title={r.clip.pinned ? 'Pinned recordings are never removed automatically. Press to unpin.' : 'Pin this recording to show it first and never remove it automatically.'}>
			<Icon name="pin" size={14} />{r.clip.pinned ? 'Pinned' : 'Pin'}
		</button>
	{:else if r.clip?.pinned}
		<span class="chip chip-quiet"><Icon name="pin" size={13} />Pinned</span>
	{/if}
{/snippet}

{#if toast}<div class="toast" role="status">{toast}</div>{/if}

<style>
	.trail :global(svg) {
		opacity: 0.7;
	}
	.lost {
		display: flex;
		flex-direction: column;
		align-items: flex-start;
		gap: 12px;
		padding: 28px;
		max-width: 620px;
		color: var(--ink-2);
	}
	.waiting-hero {
		height: 392px;
		border-radius: 24px;
	}
	.waiting-strip {
		height: 112px;
		margin-top: 20px;
		border-radius: var(--radius-lg);
	}
	.waiting-word {
		display: block;
		width: 130px;
		height: 24px;
		border-radius: 8px;
	}

	/* ---- the opening: the photo, the name, and its best recording ---- */

	/* Dark in both themes, coloured by the photo itself, out of focus behind a deep shade. */
	.hero {
		position: relative;
		isolation: isolate;
		display: grid;
		grid-template-columns: min(420px, 40%) minmax(0, 1fr);
		gap: 40px;
		align-items: center;
		padding: 32px;
		border-radius: 24px;
		background: var(--deep);
		color: var(--on-deep);
		overflow: hidden;
	}
	.glow {
		position: absolute;
		inset: -60px;
		z-index: -2;
		background-size: cover;
		background-position: center;
		filter: blur(44px) saturate(1.25);
		opacity: 0.7;
	}
	.hero::after {
		content: '';
		position: absolute;
		inset: 0;
		z-index: -1;
		background: linear-gradient(
			100deg,
			color-mix(in oklab, var(--deep) 30%, transparent),
			color-mix(in oklab, var(--deep) 80%, transparent) 42%,
			color-mix(in oklab, var(--deep) 92%, transparent)
		);
	}
	.hero-photo {
		position: relative;
		border-radius: 18px;
		box-shadow: var(--shadow-lg);
	}
	.hero-text {
		display: flex;
		flex-direction: column;
		align-items: flex-start;
		gap: 16px;
		min-width: 0;
	}
	.tags,
	.chips {
		display: flex;
		flex-wrap: wrap;
		gap: 8px;
	}
	.names {
		display: flex;
		flex-direction: column;
		gap: 8px;
		max-width: 100%;
	}
	h1.bird-name {
		font-size: clamp(40px, 4.4vw, 58px);
		line-height: 1;
		letter-spacing: -0.015em;
		overflow-wrap: anywhere;
	}
	.names .latin {
		font-size: 20px;
		line-height: 1.2;
		color: var(--on-deep-2);
	}
	.about {
		display: flex;
		flex-direction: column;
		gap: 6px;
		max-width: 54ch;
		--credit-ink: var(--on-deep-2);
		--credit-ink-hover: var(--on-deep);
	}
	.about:empty {
		display: none;
	}
	.about .about-text {
		font-size: 15.5px;
		line-height: 1.55;
		color: color-mix(in oklab, var(--on-deep) 90%, transparent);
	}
	.about-credit {
		font-size: 12.5px;
		color: var(--on-deep-2);
	}
	.about-credit a {
		color: inherit;
		text-decoration: underline;
		text-underline-offset: 2px;
	}
	.about-credit a:hover {
		color: var(--on-deep);
	}
	.actions,
	.rounds {
		display: flex;
		align-items: center;
		gap: 10px;
		flex-wrap: wrap;
	}
	.actions {
		margin-top: 4px;
	}
	/* (Both of its names are as long as each other, so the buttons beside it stay put.) */
	.play-best {
		min-width: 250px;
	}
	.round {
		display: grid;
		place-items: center;
		width: 52px;
		height: 52px;
		padding: 0;
		border: 1px solid color-mix(in oklab, var(--on-deep) 26%, transparent);
		border-radius: 50%;
		background: color-mix(in oklab, var(--on-deep) 12%, transparent);
		color: var(--on-deep);
		transition: background-color 0.16s ease;
	}
	.round:hover {
		background: color-mix(in oklab, var(--on-deep) 22%, transparent);
		color: var(--on-deep);
	}
	.round.on {
		color: var(--gold);
	}
	/* The photo's two choices, over their round button: the dark panel cuts off whatever hangs
	   below it, and the button is near its foot. (On a phone the button is at the top of the
	   photo, and they open under it.) */
	.photo-choice {
		position: relative;
		display: inline-flex;
	}
	.photo-menu {
		position: absolute;
		bottom: calc(100% + 8px);
		left: 0;
		z-index: 40;
		display: flex;
		flex-direction: column;
		min-width: 210px;
		padding: 6px;
		border: 1px solid var(--line);
		border-radius: 14px;
		background: var(--surface);
		color: var(--ink);
		box-shadow: var(--shadow-lg);
		animation: rise 0.16s ease-out;
	}
	.photo-menu button {
		min-height: 40px;
		padding: 0 12px;
		border: 0;
		border-radius: 9px;
		background: none;
		color: inherit;
		font-size: 14.5px;
		font-weight: 550;
		text-align: left;
		white-space: nowrap;
	}
	.photo-menu button:hover:not(:disabled) {
		background: var(--sunken);
	}
	.photo-menu button:focus-visible {
		outline: 2px solid var(--moss);
		outline-offset: -2px;
	}
	.round:focus-visible,
	.play-best:focus-visible {
		outline-color: var(--on-deep);
	}
	.back {
		display: none;
	}
	@media (min-width: 761px) {
		/* On the dark panel every tag is glass, but the one solid gold "New here". */
		.hero .chip:not(.chip-new) {
			background: color-mix(in oklab, var(--on-deep) 15%, transparent);
			color: var(--on-deep);
		}
	}

	/* ---- the facts under it ---- */

	.strip {
		display: grid;
		grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
		margin: 20px 0 0;
		padding: 22px 0;
		border: 1px solid var(--line);
		border-radius: var(--radius-lg);
		background: var(--surface);
	}
	.cell {
		display: flex;
		flex-direction: column;
		gap: 5px;
		min-width: 0;
		padding: 0 26px;
		border-left: 1px solid var(--line);
	}
	.cell:first-child {
		border-left: 0;
	}
	.cell dt {
		font-size: 12.5px;
		font-weight: 600;
		color: var(--ink-3);
	}
	.cell dd {
		margin: 0;
	}
	.cell .value {
		font-size: 24px;
		font-weight: 650;
		line-height: 1.15;
		letter-spacing: -0.03em;
		font-variant-numeric: tabular-nums;
	}
	.cell .value.word {
		display: flex;
		align-items: center;
		gap: 9px;
		font-size: 20px;
		line-height: 1.38;
		letter-spacing: -0.02em;
	}
	.cell .sub {
		font-size: 13px;
		line-height: 1.4;
		color: var(--ink-3);
	}

	/* ---- its parts ---- */

	.tabs {
		margin: 26px 0 22px;
	}
	.tabs .count {
		margin-left: 6px;
		font-weight: 500;
		color: var(--ink-3);
	}
	.columns {
		display: grid;
		grid-template-columns: minmax(0, 1.62fr) minmax(0, 1fr);
		grid-template-rows: auto 1fr;
		grid-template-areas:
			'main stand'
			'main side';
		gap: 20px;
		align-items: start;
	}
	.columns.first {
		grid-template-areas:
			'stand side'
			'main side';
	}
	.main {
		grid-area: main;
	}
	.stand {
		grid-area: stand;
		min-width: 0;
	}
	.side {
		grid-area: side;
	}
	.col {
		display: flex;
		flex-direction: column;
		gap: 20px;
		min-width: 0;
	}
	.pane {
		display: flex;
		flex-direction: column;
		gap: 14px;
		padding: 24px 26px;
		min-width: 0;
	}
	.pane-links {
		display: flex;
		flex-direction: column;
		align-items: flex-start;
		gap: 8px;
	}
	.pane .finding-line {
		max-width: 30ch;
		font-size: 23px;
	}
	.plain {
		font-size: 14.5px;
		line-height: 1.5;
		color: var(--ink-2);
	}
	.caption {
		font-size: 13px;
		line-height: 1.45;
		color: var(--ink-3);
	}
	.more-link {
		white-space: normal;
	}

	/* The day, hour by hour. */
	.day {
		display: flex;
		flex-direction: column;
		gap: 6px;
		margin-top: 4px;
	}
	.rhythm {
		position: relative;
		height: 120px;
	}
	.rhythm.faded .rbars {
		opacity: 0.5;
	}
	.night {
		position: absolute;
		top: 0;
		bottom: 0;
		background: var(--night);
		border-radius: 8px;
	}
	.rbars {
		position: absolute;
		inset: 0;
		display: flex;
		align-items: stretch;
	}
	.rslot {
		display: flex;
		align-items: flex-end;
		flex: 1 1 0;
		min-width: 0;
		padding: 0 1.5px;
	}
	.rslot i {
		flex: 1 1 0;
		border-radius: 3px 3px 1px 1px;
		background: var(--line-2);
	}
	.rslot i.on {
		background: var(--heat-2);
	}
	.rslot i.top {
		background: var(--moss);
	}
	.rslot:hover i {
		background: var(--ink-3);
	}
	.rslot:hover i:is(.on, .top) {
		background: var(--ink);
	}
	.axis {
		display: flex;
		justify-content: space-between;
		font-size: 11.5px;
		color: var(--ink-3);
	}

	/* The year, a square for each day. */
	.cal {
		display: flex;
		flex-direction: column;
		gap: 6px;
		margin-top: 4px;
	}
	.cal-months,
	.cal-grid {
		display: grid;
		grid-template-columns: repeat(var(--cols), minmax(0, 1fr));
		column-gap: 3px;
	}
	.cal-months {
		font-size: 11.5px;
		color: var(--ink-3);
	}
	.cal-months span {
		grid-row: 1;
		white-space: nowrap;
	}
	.cal-grid {
		grid-template-rows: repeat(7, auto);
		grid-auto-flow: column;
		row-gap: 3px;
	}
	.cal-grid > * {
		aspect-ratio: 1;
		border-radius: 3px;
	}
	/* A day the station wasn't listening on (before it started, or still to come): an empty outline. */
	.cal-grid span {
		box-shadow: inset 0 0 0 1px var(--line);
	}
	.cal-grid span.blank {
		box-shadow: none;
	}
	.cal-grid a:hover {
		outline: 2px solid var(--ink-3);
		outline-offset: 0;
	}
	.cal-grid a.today {
		box-shadow: 0 0 0 2px var(--gold);
	}
	.legend {
		display: flex;
		align-items: center;
		gap: 6px;
		flex-wrap: wrap;
		font-size: 12.5px;
		color: var(--ink-3);
	}
	.swatch {
		width: 13px;
		height: 13px;
		border-radius: 3px;
	}
	.faint-key {
		margin-left: 8px;
	}
	.legend-hint {
		margin-left: auto;
	}

	/* A recording's words, beside its picture. */
	.rec-words {
		display: flex;
		flex: 1 1 auto;
		flex-direction: column;
		gap: 1px;
		min-width: 0;
	}
	.rec-title {
		font-size: 15px;
		font-weight: 600;
	}
	.take-sub {
		font-size: 13px;
		color: var(--ink-3);
	}
	.pin {
		display: inline-flex;
		align-items: center;
		flex: none;
		gap: 5px;
		height: 32px;
		padding: 0 11px;
		border: 1px solid var(--line-2);
		border-radius: 999px;
		background: transparent;
		color: var(--ink-2);
		font-size: 12.5px;
		font-weight: 600;
	}
	.pin:hover {
		border-color: var(--ink-3);
		color: var(--ink);
	}
	.pin.on {
		border-color: transparent;
		background: var(--ember-soft);
		color: var(--ember);
	}
	.takes {
		display: grid;
		grid-template-columns: repeat(auto-fill, minmax(300px, 1fr));
		gap: 20px;
	}
	.take {
		display: flex;
		flex-direction: column;
		gap: 12px;
		padding: 14px;
		min-width: 0;
	}
	.take-meta {
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: 12px;
		padding: 0 4px 2px;
	}

	/* Visits, a line each. */
	.visits {
		display: flex;
		flex-direction: column;
		margin: 0;
		padding: 0;
		list-style: none;
	}
	.visits li {
		display: grid;
		grid-template-columns: 36px minmax(0, 1fr) auto auto;
		align-items: center;
		gap: 12px;
		padding: 10px 0;
		border-top: 1px solid var(--line);
	}
	.visits li:first-child {
		border-top: 0;
		padding-top: 0;
	}
	.no-clip {
		width: 36px;
		height: 36px;
		border: 1px dashed var(--line-2);
		border-radius: 50%;
	}
	.v-when {
		display: flex;
		flex-direction: column;
		min-width: 0;
		font-size: 13px;
		line-height: 1.35;
		color: var(--ink-3);
	}
	.v-when strong {
		font-size: 14.5px;
		font-weight: 600;
		color: var(--ink);
		font-variant-numeric: tabular-nums;
	}
	.open {
		font-size: 13.5px;
		font-weight: 600;
	}

	.week {
		max-width: 760px;
	}

	.guides {
		display: flex;
		flex-wrap: wrap;
		gap: 8px;
	}

	/* Notes. */
	.notes {
		max-width: 760px;
	}
	.note-form {
		display: flex;
		align-items: flex-end;
		gap: 12px;
	}
	textarea {
		flex: 1 1 auto;
		min-width: 0;
		min-height: 48px;
		padding: 12px 14px;
		border: 1px solid var(--line-2);
		border-radius: 12px;
		background: var(--surface);
		color: var(--ink);
		font: inherit;
		font-size: 15px;
		line-height: 1.45;
		resize: vertical;
	}
	textarea:focus-visible {
		outline: 2px solid var(--moss);
		outline-offset: 1px;
		border-color: transparent;
	}
	textarea::placeholder {
		color: var(--ink-3);
	}
	.note-item {
		display: flex;
		flex-direction: column;
		gap: 8px;
		margin: 0;
		padding: 14px 18px;
		border-radius: 14px;
		background: var(--sunken);
	}
	blockquote {
		margin: 0;
		font-family: var(--serif);
		font-size: 17px;
		line-height: 1.45;
		white-space: pre-wrap;
		overflow-wrap: anywhere;
	}
	figcaption {
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: 12px;
		font-size: 13px;
		color: var(--ink-3);
	}
	.del {
		display: inline-flex;
		align-items: center;
		gap: 6px;
		min-width: 32px;
		height: 32px;
		padding: 0 8px;
		border: 0;
		border-radius: 999px;
		background: transparent;
		color: var(--ink-3);
		font-size: 13px;
		font-weight: 600;
	}
	.del:hover,
	.del.armed {
		background: var(--danger-soft);
		color: var(--danger);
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

	@media (max-width: 1180px) {
		.columns {
			grid-template-columns: minmax(0, 1fr);
			grid-template-rows: none;
			grid-template-areas: 'main' 'stand' 'side';
		}
		.columns.first {
			grid-template-areas: 'stand' 'main' 'side';
		}
		.hero {
			gap: 28px;
			padding: 24px;
		}
	}

	@media (max-width: 760px) {
		/* The phone: the photo from edge to edge, fading into the page, with the way back and the
		   round buttons over it; the name and the rest on the page itself. */
		.trail {
			display: none;
		}
		/* (flow-root keeps the photo's pull to the top inside the hero, so the buttons over it stay on it.) */
		.hero {
			display: flow-root;
			padding: 0;
			border-radius: 0;
			background: none;
			color: var(--ink);
			overflow: visible;
			isolation: auto;
		}
		.hero::after,
		.glow {
			display: none;
		}
		.hero-photo {
			margin: -18px -16px 0;
			border-radius: 0;
			box-shadow: none;
		}
		.hero-photo :global(.plate) {
			border-radius: 0 !important;
		}
		.hero-photo::after {
			content: '';
			position: absolute;
			inset: auto 0 -1px 0;
			height: 84px;
			background: linear-gradient(transparent, var(--paper));
			pointer-events: none;
		}
		.hero-photo :global(.photo-credit) {
			bottom: 34px;
		}
		.hero-text {
			position: static;
			gap: 14px;
			margin-top: 6px;
		}
		/* The chips, where a bird has any, stand on the foot of its photo. Only they are pulled up
		   onto it: a bird without chips opens with its name, and a name pulled up there lost the top
		   of its letters behind the photo. */
		.tags {
			position: relative;
			margin-top: -20px;
		}
		h1.bird-name {
			font-size: 38px;
		}
		.names .latin {
			font-size: 18px;
			color: var(--ink-3);
		}
		.about {
			--credit-ink: var(--ink-3);
			--credit-ink-hover: var(--ink);
		}
		.about .about-text {
			color: var(--ink-2);
		}
		.about-credit {
			color: var(--ink-3);
		}
		.about-credit a {
			display: inline-block;
			padding: 6px 0;
		}
		.about-credit a:hover {
			color: var(--ink);
		}
		.actions {
			width: 100%;
			margin-top: 0;
		}
		/* (Its round buttons are over the photo here: with no recording to play it holds nothing, and
		   takes no room.) */
		.actions:not(:has(.play-best)) {
			margin-top: -14px;
		}
		.play-best {
			width: 100%;
			min-width: 0;
			height: 54px;
			background: var(--primary);
			color: var(--on-primary);
		}
		.play-best:hover:not(:disabled) {
			color: var(--on-primary);
		}
		.play-best:focus-visible {
			outline-color: var(--moss);
		}
		.back {
			display: grid;
		}
		/* (The photo starts 18px above the page's own edge.) */
		.back,
		.rounds {
			position: absolute;
			top: -6px;
			z-index: 2;
		}
		.back {
			left: 0;
		}
		.rounds {
			right: 0;
		}
		.photo-menu {
			top: calc(100% + 8px);
			bottom: auto;
			left: auto;
			right: 0;
		}
		.round {
			width: 44px;
			height: 44px;
			border-color: transparent;
			background: color-mix(in oklab, var(--deep) 66%, transparent);
			backdrop-filter: blur(6px);
			color: var(--on-deep);
		}
		.round:hover {
			background: color-mix(in oklab, var(--deep) 80%, transparent);
		}

		/* The facts as small cards, two across. */
		.strip {
			grid-template-columns: repeat(2, minmax(0, 1fr));
			gap: 10px;
			margin-top: 18px;
			padding: 0;
			border: 0;
			background: none;
		}
		.cell {
			padding: 14px 16px;
			border: 1px solid var(--line);
			border-radius: var(--radius);
			background: var(--surface);
		}
		.cell:first-child {
			border-left: 1px solid var(--line);
		}
		.cell:last-child:nth-child(odd) {
			grid-column: 1 / -1;
		}
		.cell .value {
			font-size: 22px;
		}
		.cell .value.word {
			font-size: 19px;
		}
		.tabs {
			margin: 20px -16px 18px;
			padding: 0 16px;
		}
		.tabs a {
			min-width: 44px;
			text-align: center;
		}
		/* The days are too small for a finger here: the Journal link under its visits goes there. */
		.cal-grid a {
			pointer-events: none;
		}
		.by-mouse {
			display: none;
		}
		.visits :global(.play-button) {
			--size: 44px !important;
		}
		.pane {
			padding: 18px;
		}
		.pane .finding-line {
			font-size: 21px;
		}
		.columns,
		.col {
			gap: 14px;
		}
		.rbars {
			gap: 2px;
		}
		.cal-grid,
		.cal-months {
			column-gap: 1.5px;
		}
		.cal-grid {
			row-gap: 1.5px;
		}
		.cal-grid > * {
			border-radius: 1.5px;
		}
		.legend-hint {
			flex-basis: 100%;
			margin-left: 0;
		}
		.cal-months .rest {
			display: none;
		}
		.pin {
			height: 44px;
			padding: 0 14px;
		}
		.visits li {
			grid-template-columns: 44px minmax(0, 1fr) auto;
			gap: 10px;
			min-height: 60px;
		}
		.visits li :global(.meter) {
			display: none;
		}
		.no-clip {
			margin: 0 4px;
		}
		.open {
			display: grid;
			place-items: center;
			min-width: 44px;
			min-height: 44px;
		}
		.guides .btn,
		.more-link {
			min-height: 44px;
		}
		.note-form {
			flex-direction: column;
			align-items: stretch;
		}
		.del {
			min-width: 44px;
			height: 44px;
			justify-content: center;
		}
		.takes {
			grid-template-columns: minmax(0, 1fr);
		}
	}
</style>
