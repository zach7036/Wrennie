<script lang="ts">
	import { afterNavigate, goto } from '$app/navigation';
	import { page } from '$app/state';
	import { onMount, tick, untrack } from 'svelte';
	import BirdArt from '$components/BirdArt.svelte';
	import HourBars from '$components/HourBars.svelte';
	import Icon from '$components/Icon.svelte';
	import Meter from '$components/Meter.svelte';
	import PlayButton from '$components/PlayButton.svelte';
	import { choices } from '$lib/address.svelte';
	import { api, ApiError, requestId, type BirdEvent, type DayJournal, type OtherSound, type SoundHour, type Visit } from '$lib/api';
	import { auth } from '$lib/auth.svelte';
	import { confidenceWord, dayWord, fixed, fold, hourLabel, localMinutes, longDate, number, plural, shiftDate, time, timeSeconds } from '$lib/format';
	import { hourSpan } from '$lib/tip';
	import { insights } from '$lib/insights';
	import { live } from '$lib/live.svelte';
	import { nowPlaying, type Playing } from '$lib/nowplaying.svelte';
	import { station } from '$lib/station.svelte';
	import { dayCondition, degrees, tempUnit, weatherIcon, weatherWord } from '$lib/weather';

	type Lane = DayJournal['lanes'][number];
	type Block = { v: Visit; left: number; width: number; heat: 1 | 2 | 3 };
	type ViewLane = Lane & { blocks: Block[] };
	type Pick = { species_id: number; name: string; sci: string; start: number; clip: Playing };

	/** The days fetched so far, by date. The week's strip is drawn from them, and turning to one of
	 * them shows it at once. */
	let days = $state.raw<Record<string, DayJournal>>({});
	/** Each fetched day's detections hour by hour, as the station counts them (for its busiest hour). */
	let hourly = $state.raw<Record<string, (number | null)[]>>({});
	let error = $state<string | null>(null);
	// What is chosen on the page is kept in its address (see lib/address.svelte.ts): the bird and the
	// visit that are picked, whether the visit's detections are listed and which of them is being
	// listened to, what is typed into "Find a bird", and the hour of another sound that is open. So
	// Back from a bird's or a detection's page returns to this day as it was left, and a link can open
	// a day at one bird (`?bird=`: the bird's own page does).
	const chosen = choices({ bird: 0, visit: 0, list: false as boolean, det: 0, find: '', sound: '', hour: -1 });
	const birdId = $derived(chosen.value.bird);
	const visitStart = $derived(chosen.value.visit);
	const selected = $derived(birdId && visitStart ? { species_id: birdId, start: visitStart } : null);
	let detail = $state<BirdEvent | null>(null);
	let confirming = $state(false);
	/** "It's right" couldn't be saved: of which detection, and why. */
	let unsaid = $state<{ id: number; text: string } | null>(null);
	let picker = $state<HTMLInputElement | null>(null);
	let scroller = $state<HTMLDivElement | null>(null);
	let strip = $state<HTMLElement | null>(null);
	let dock = $state<HTMLElement | null>(null);
	/** "Find a bird": only the birds whose name holds this are shown. It stays as the day changes. */
	const find = $derived(chosen.value.find);
	// The picked visit, opened to each of its detections; and the one chosen to listen to.
	const visitOpen = $derived(chosen.value.list);
	let visitEvents = $state<BirdEvent[] | null>(null);
	const pickedId = $derived(chosen.value.det);
	const picked = $derived(pickedId ? (visitEvents?.find((e) => e.id === pickedId) ?? null) : null);
	// "Play the day": each bird's clearest recording in turn, through the player at the foot of the app.
	let playlist = $state<Pick[]>([]);
	let playIndex = $state(-1);

	const tz = $derived(station.tz);
	const today = $derived(station.info?.local_date ?? null);
	const date = $derived(page.params.date ?? today);
	const firstDate = $derived(station.info?.first_listening_date ?? null);
	const day = $derived(date ? (days[date] ?? null) : null);

	const asking = new Set<string>();
	/** The days fetched while they were still going on: over since, they are fetched once more. */
	const unfinished = new Set<string>();

	// "Other sounds": the hour of one kind of sound that was pressed, and what the station kept of it.
	const soundLabel = $derived(chosen.value.sound);
	const soundAt = $derived(chosen.value.hour);
	const soundPick = $derived(soundLabel && soundAt >= 0 ? { label: soundLabel, hour: soundAt } : null);
	let soundHour = $state<SoundHour | null>(null);
	let soundError = $state<string | null>(null);
	let soundAsked = 0;

	function pickSound(s: OtherSound, hour: number) {
		const same = soundPick?.label === s.label && soundPick.hour === hour;
		chosen.set(same ? { sound: '', hour: -1 } : { sound: s.label, hour });
	}
	// What the station kept of the hour that is open (another day has other sounds of its own: its
	// address says nothing of this one's).
	$effect(() => {
		const d = date;
		const label = soundLabel;
		const hour = soundAt;
		untrack(() => {
			soundHour = null;
			soundError = null;
			const mine = ++soundAsked;
			if (!d || !label || hour < 0) return;
			api.daySounds(d, label, hour).then(
				(got) => {
					if (mine === soundAsked) soundHour = got;
				},
				() => {
					if (mine === soundAsked) soundError = 'What was recorded couldn’t be read. Try again.';
				}
			);
		});
	});
	const soundClip = (h: SoundHour, item: SoundHour['items'][number]): Playing | null =>
		item.clip ? { src: item.clip.url, title: h.name, sub: `${timeSeconds(item.start_utc_ms, tz)} · not a bird` } : null;

	async function load(d: string) {
		if (asking.has(d)) return;
		asking.add(d);
		const going = d === today;
		try {
			const v = await api.day(d);
			days = { ...days, [d]: v };
			if (going) unfinished.add(d);
			else unfinished.delete(d);
			if (d === date) error = null;
		} catch (e) {
			if (d === date && !days[d]) error = e instanceof Error ? e.message : String(e);
		} finally {
			asking.delete(d);
		}
		if (d === date) void loadHours(d);
	}

	async function loadHours(d: string) {
		try {
			const got = await insights.explore({ from: d, to: d, measure: 'detections', by: 'hour' });
			const hours: (number | null)[] = Array(24).fill(null);
			for (const p of got.series[0]?.points ?? []) {
				const h = Number(p.x);
				if (Number.isInteger(h) && h >= 0 && h < 24) hours[h] = p.y;
			}
			hourly = { ...hourly, [d]: hours };
		} catch {
			/* the day is told without its busiest hour */
		}
	}

	// Another day: nothing of the last one is left picked or playing.
	$effect(() => {
		const d = date;
		if (!d) return;
		untrack(() => {
			detail = null;
			error = null;
			endDay();
			// (A day of this week is here already; today may have moved on since it was fetched.)
			if (!days[d] || d === today || unfinished.has(d)) void load(d);
			else if (!hourly[d]) void loadHours(d);
		});
	});

	/** A day's address. What is being looked for goes along; what was picked belongs to its own day. */
	const dayHref = (d: string) => (d === today ? '/journal' : `/journal/${d}`) + (find.trim() ? `?find=${encodeURIComponent(find)}` : '');
	// (The page stays where it is while the day changes under it.)
	const go = (d: string) => goto(dayHref(d), { noScroll: true, keepFocus: true });

	// A link that opens the day at one bird (`?bird=`) brings its line into view, once. Coming back
	// with Back, the page returns to where it was scrolled instead (the app's shell sees to that).
	let cameBack = false;
	afterNavigate(({ type }) => {
		cameBack = type === 'popstate';
	});
	let broughtFor = '';
	$effect(() => {
		const id = birdId;
		const d = date;
		if (!id || visitStart || !d || !lanes || broughtFor === `${d}.${id}`) return;
		broughtFor = `${d}.${id}`;
		if (cameBack) return;
		void tick().then(() => document.querySelector(`.lane[data-bird="${id}"]`)?.scrollIntoView({ block: 'center' }));
	});

	onMount(() => {
		let pending: ReturnType<typeof setTimeout> | null = null;
		const off = live.subscribe(() => {
			if (date !== today || !date) return;
			pending ??= setTimeout(() => {
				pending = null;
				if (date) void load(date);
			}, 2000);
		});

		// ← and → turn to the day before and the day after.
		const onKey = (e: KeyboardEvent) => {
			if (e.defaultPrevented || e.altKey || e.ctrlKey || e.metaKey || e.shiftKey) return;
			// Esc puts the picked visit's bar away (a dialog or a menu that is open takes Esc first).
			if (e.key === 'Escape' && selected && !(e.target instanceof Element && e.target.closest('dialog, [role="menu"], .menu'))) putAway();
			if (e.key !== 'ArrowLeft' && e.key !== 'ArrowRight') return;
			// Where the arrows already mean something, they keep meaning it: typing, moving along a
			// bird's visits, a menu or a dialog.
			if (e.target instanceof Element && e.target.closest('input, textarea, select, [contenteditable], .blk, dialog, [role="menu"], [role="slider"]')) return;
			const to = e.key === 'ArrowLeft' ? prev : next;
			if (!to) return;
			e.preventDefault();
			go(to);
		};
		// So does a quick sideways swipe, anywhere a sideways drag doesn't already do something
		// (the chart and the week scroll, a recording seeks), and away from the screen's edges, which
		// belong to the browser's own back and forward.
		let touch: { x: number; y: number; at: number } | null = null;
		const onTouchStart = (e: TouchEvent) => {
			const t = e.target;
			const p = e.touches[0];
			const free = t instanceof Element && !!t.closest('main') && !t.closest('.tl-scroll, .week, .dets, .player, input, select, textarea, dialog');
			const inside = p && p.clientX > 24 && p.clientX < window.innerWidth - 24;
			touch = e.touches.length === 1 && free && inside ? { x: p.clientX, y: p.clientY, at: e.timeStamp } : null;
		};
		const onTouchEnd = (e: TouchEvent) => {
			const from = touch;
			const end = e.changedTouches[0];
			touch = null;
			if (!from || !end || e.timeStamp - from.at > 600) return;
			const dx = end.clientX - from.x;
			if (Math.abs(dx) < 80 || Math.abs(end.clientY - from.y) > 40) return;
			const to = dx > 0 ? prev : next; // drawing the page to the right brings the day before
			if (to) go(to);
		};
		// A press on the player itself, at the foot of the app (see the day's run of recordings, below).
		const onPress = (e: MouseEvent) => {
			if (e.target instanceof Element && e.target.closest('.playerbar')) pressedPlayer = performance.now();
		};
		window.addEventListener('keydown', onKey);
		window.addEventListener('touchstart', onTouchStart, { passive: true });
		window.addEventListener('touchend', onTouchEnd, { passive: true });
		document.addEventListener('click', onPress, true);
		return () => {
			off();
			if (pending) clearTimeout(pending);
			endDay();
			window.removeEventListener('keydown', onKey);
			window.removeEventListener('touchstart', onTouchStart);
			window.removeEventListener('touchend', onTouchEnd);
			document.removeEventListener('click', onPress, true);
		};
	});

	// ---- the week --------------------------------------------------------------------------------

	const utc = (iso: string) => {
		const [y, m, d] = iso.split('-').map(Number);
		return new Date(Date.UTC(y, m - 1, d));
	};
	const weekdayName = (iso: string, length: 'short' | 'long') => utc(iso).toLocaleDateString(undefined, { timeZone: 'UTC', weekday: length });

	// The strip is the seven days that end today, today at its right-hand end (a week of the calendar put "Today" first on a Sunday, with six days still to come
	// after it). Further back it is seven days at a time, counted back from today, so no day is ever
	// in two strips and none of them is still to come.
	const daysApart = (from: string, to: string) => Math.round((utc(to).getTime() - utc(from).getTime()) / 86_400_000);
	const weekEnd = $derived(!date ? null : !today || date > today ? date : shiftDate(today, -7 * Math.floor(daysApart(date, today) / 7)));
	const weekStart = $derived(weekEnd ? shiftDate(weekEnd, -6) : null);
	const weekDates = $derived(weekStart ? Array.from({ length: 7 }, (_, i) => shiftDate(weekStart, i)) : []);

	// The rest of the week is fetched for its strip (each day is a small answer).
	$effect(() => {
		const dates = weekDates;
		const last = today;
		const first = firstDate;
		const chosen = date;
		if (!last) return;
		untrack(() => {
			for (const d of dates) {
				if (d > last || (first && d < first)) continue;
				if (unfinished.has(d) ? d !== last : d !== chosen && !days[d]) void load(d);
			}
		});
	});

	/** A day's detections hour by hour, as a small picture: each visit's detections are spread over
	 * the time the visit lasted. */
	function picture(v: DayJournal): number[] {
		const hours = Array<number>(24).fill(0);
		for (const lane of v.lanes)
			for (const visit of lane.visits) {
				const from = localMinutes(visit.start_utc_ms, tz);
				const to = Math.min(1440, Math.max(from + 1, from + (visit.end_utc_ms - visit.start_utc_ms) / 60000));
				for (let h = Math.floor(from / 60); h < 24 && h * 60 < to; h++)
					hours[h] += (visit.events * (Math.min(to, (h + 1) * 60) - Math.max(from, h * 60))) / (to - from);
			}
		return hours;
	}

	const week = $derived(
		weekDates.map((d) => {
			const got = days[d];
			const kind = today && d > today ? 'future' : firstDate && d < firstDate ? 'before' : !got ? 'loading' : got.summary.events ? 'heard' : 'silent';
			return {
				date: d,
				kind,
				name: d === today ? 'Today' : weekdayName(d, 'short'),
				number: Number(d.slice(8)),
				species: got?.summary.species ?? 0,
				hours: got && kind === 'heard' ? picture(got) : null
			};
		})
	);
	// (Worked out again whenever the day is fetched again, as it is with every bird heard.)
	const hourNow = $derived(today && days[today] ? Math.floor(localMinutes(Date.now(), tz) / 60) : -1);

	const weekBefore = $derived.by(() => {
		if (!date || !weekStart || (firstDate && weekStart <= firstDate)) return null;
		const to = shiftDate(date, -7);
		return firstDate && to < firstDate ? firstDate : to;
	});
	const weekAfter = $derived.by(() => {
		if (!date || !today || !weekEnd || weekEnd >= today) return null;
		const to = shiftDate(date, 7);
		return to > today ? today : to;
	});

	// On a phone the week scrolls sideways: the chosen day is brought into the middle of it.
	$effect(() => {
		const el = strip;
		const d = date;
		if (!el || !d || el.scrollWidth <= el.clientWidth) return;
		const chosen = el.querySelector<HTMLElement>('[aria-current="date"]');
		if (chosen) el.scrollLeft = chosen.offsetLeft - (el.clientWidth - chosen.offsetWidth) / 2;
	});

	// ---- the day ---------------------------------------------------------------------------------

	/** A visit's shade in the chart: more detections, darker. */
	const heat = (events: number): 1 | 2 | 3 => (events >= 10 ? 3 : events >= 3 ? 2 : 1);

	/** The day's birds in two groups, the night's and the daytime's, each with its visits placed. */
	const lanes = $derived.by(() => {
		if (!day) return null;
		const pos = (ms: number) => (localMinutes(ms, tz) / 1440) * 100;
		const sunrise = day.sun?.sunrise_utc_ms ?? null;
		const sunset = day.sun?.sunset_utc_ms ?? null;
		const isNight = (ms: number) => {
			if (sunrise && sunset) return ms < sunrise - 45 * 60000 || ms > sunset + 45 * 60000;
			const h = localMinutes(ms, tz) / 60;
			return h >= 21 || h < 5;
		};
		const night: ViewLane[] = [];
		const daytime: ViewLane[] = [];
		for (const lane of day.lanes) {
			const blocks = lane.visits.map((v) => {
				const left = pos(v.start_utc_ms);
				const width = Math.min(100 - left, (Math.max(4, (v.end_utc_ms - v.start_utc_ms) / 60000) / 1440) * 100);
				return { v, left, width, heat: heat(v.events) };
			});
			const nightEvents = lane.visits.reduce((a, v) => a + (isNight(v.start_utc_ms) ? v.events : 0), 0);
			(nightEvents / lane.events >= 0.6 ? night : daytime).push({ ...lane, blocks });
		}
		// "In order of first song", and the first song is sung by day: of a bird of the day, a visit
		// that was over before the night was (an owl at 1 AM that is heard again at noon) isn't where
		// its day began. The Today page has the same first song (`_first_song` in the engine).
		const began = (lane: { visits: Visit[] }) => (lane.visits.find((v) => !(isNight(v.start_utc_ms) && isNight(v.end_utc_ms))) ?? lane.visits[0]).start_utc_ms;
		daytime.sort((a, b) => began(a) - began(b));
		const firstSong = daytime.length ? began(daytime[0]) : day.summary.first_utc_ms;
		return { night, daytime, firstSong, sunriseX: sunrise ? pos(sunrise) : null, sunsetX: sunset ? pos(sunset) : null };
	});

	const view = $derived.by(() => {
		if (!day || !lanes) return null;
		const q = fold(find.trim());
		const wanted = (l: ViewLane) => !q || fold(l.common_name).includes(q) || fold(l.sci_name).includes(q);
		return {
			night: lanes.night.filter(wanted),
			daytime: lanes.daytime.filter(wanted),
			birds: day.lanes.length,
			unrecorded: day.lanes.some((l) => l.visits.some((v) => v.clip_event_id === null)),
			nowX: date === today ? (localMinutes(Date.now(), tz) / 1440) * 100 : null
		};
	});

	// On narrow screens the chart scrolls sideways: open it an hour before the first song.
	let scrolledFor: string | null = null;
	$effect(() => {
		const el = scroller;
		const first = lanes?.firstSong;
		if (!el || !first || !date || scrolledFor === date || el.scrollWidth <= el.clientWidth) return;
		scrolledFor = date;
		const track = el.querySelector<HTMLElement>('.hours-row .track')?.clientWidth ?? 0;
		el.scrollLeft = Math.max(0, (Math.max(0, localMinutes(first, tz) - 60) / 1440) * track);
	});

	const WORDS = ['No', 'One', 'Two', 'Three', 'Four', 'Five', 'Six', 'Seven', 'Eight', 'Nine', 'Ten', 'Eleven', 'Twelve', 'Thirteen', 'Fourteen', 'Fifteen', 'Sixteen', 'Seventeen', 'Eighteen', 'Nineteen', 'Twenty'];

	/** The day in a sentence: how many birds, which sang first, which was heard most. Only what the
	 * day's own figures say. */
	const story = $derived.by(() => {
		if (!day || !lanes || !date || !day.summary.events) return null;
		const count = `${WORDS[day.summary.species] ?? number(day.summary.species)} species`;
		const when = date === today ? 'so far today' : today && date === shiftDate(today, -1) ? 'yesterday' : `on ${weekdayName(date, 'long')}`;
		const first = lanes.daytime[0] ?? day.lanes[0];
		const began = lanes.daytime.length ? 'sang first' : 'was heard first';
		const most = Math.max(...day.lanes.map((l) => l.events));
		const leaders = day.lanes.filter((l) => l.events === most);
		const top = leaders.length === 1 ? leaders[0] : null; // (a tie has no one bird heard most)
		let rest: string;
		if (day.lanes.length === 1) rest = `: the ${first.common_name}.`;
		else if (!top) rest = `. The ${first.common_name} ${began}.`;
		else if (top.species_id === first.species_id) rest = `. The ${first.common_name} ${began} and was heard most.`;
		else rest = `. The ${first.common_name} ${began}, and the ${top.common_name} was heard most.`;
		return { count, when, rest };
	});

	/** The hour with the most detections. Today, the hour still going on isn't in the station's
	 * hourly figures yet: it holds whatever of the day's detections the finished hours don't. */
	const busiest = $derived.by(() => {
		const got = date ? hourly[date] : null;
		if (!day || !got) return null;
		const hours = [...got];
		if (date === today) {
			const known = hours.reduce<number>((a, n) => a + (n ?? 0), 0);
			const now = Math.floor(localMinutes(Date.now(), tz) / 60);
			if (hours[now] === null && day.summary.events >= known) hours[now] = day.summary.events - known;
		}
		let best = -1;
		hours.forEach((n, h) => {
			if (n !== null && n > 0 && (best < 0 || n > (hours[best] ?? 0))) best = h;
		});
		return best < 0 ? null : best;
	});

	const dayWeather = $derived.by(() => {
		const temps = (day?.weather ?? []).map((w) => w.temp_c).filter((t): t is number => t !== null);
		if (!day || !temps.length) return null;
		return {
			icon: weatherIcon(dayCondition(day.weather), 1),
			range: `${degrees(Math.min(...temps))}° to ${degrees(Math.max(...temps))}${tempUnit()}`,
			word: weatherWord(dayCondition(day.weather)).toLowerCase()
		};
	});

	/** The week a set-aside bird was unlikely in: this one, for a day of the last seven. */
	const asideWhen = $derived(date && today && daysApart(date, today) >= 7 ? 'that week' : 'this week');

	const heading = $derived(date ? longDate(date) + (today && date.slice(0, 4) !== today.slice(0, 4) ? `, ${date.slice(0, 4)}` : '') : '');
	const headingShort = $derived(
		date ? utc(date).toLocaleDateString(undefined, { timeZone: 'UTC', weekday: 'short', month: 'short', day: 'numeric', year: today && date.slice(0, 4) !== today.slice(0, 4) ? 'numeric' : undefined }) : ''
	);
	const prev = $derived(date && (!firstDate || shiftDate(date, -1) >= firstDate) ? shiftDate(date, -1) : null);
	const next = $derived(date && today && date < today ? shiftDate(date, 1) : null);

	const weatherSlots = $derived(
		(day?.weather ?? [])
			.filter((w) => w.hour % 3 === 0 && w.temp_c !== null)
			.map((w) => ({ ...w, left: ((w.hour + 1.5) / 24) * 100, icon: weatherIcon(w.condition_code, w.is_day) }))
	);

	// ---- a picked visit --------------------------------------------------------------------------

	const selectedVisit = $derived.by(() => {
		if (!day || !selected) return null;
		const lane = day.lanes.find((l) => l.species_id === selected!.species_id);
		const visit = lane?.visits.find((v) => v.start_utc_ms === selected!.start);
		return lane && visit ? { lane, visit } : null;
	});

	// A visit's detections are asked for when its list is opened, not before; another visit has its own.
	const visitKey = $derived(selectedVisit ? `${birdId}.${visitStart}` : '');
	let listFor = '';
	$effect(() => {
		const key = visitKey;
		const open = visitOpen;
		untrack(() => {
			if (key !== listFor) {
				listFor = key;
				visitEvents = null;
			}
			const sv = selectedVisit;
			if (!open || !sv || visitEvents) return;
			api
				.events({ species_id: sv.lane.species_id, from_ms: sv.visit.start_utc_ms, to_ms: sv.visit.end_utc_ms, counted: true, limit: 200 })
				.then(
					(got) => {
						if (visitKey === key) visitEvents = got.items.reverse(); // as they were heard
					},
					() => {
						if (visitKey === key) visitEvents = [];
					}
				);
		});
	});

	const toggleVisit = () => chosen.set({ list: !visitOpen });

	/** The detection the bar is about: the one picked from the visit's list, or the visit's best. */
	const shownEvent = $derived(picked ?? detail);

	$effect(() => {
		const sv = selectedVisit;
		const id = sv ? (sv.visit.clip_event_id ?? sv.visit.best_event_id) : null;
		untrack(() => {
			if (detail?.id === id) return;
			detail = null;
			if (id === null) return;
			api.event(id).then(
				(e) => {
					const now = selectedVisit ? (selectedVisit.visit.clip_event_id ?? selectedVisit.visit.best_event_id) : null;
					if (now === id) detail = e;
				},
				() => {}
			);
		});
	});

	/** A detection's recording, for the player at the foot of the app. `when` is the time of the
	 * detection, or of the visit it is the recording of. */
	function clipOf(bird: { common_name: string; sci_name: string }, eventId: number, when: string, src = `/api/v2/clips/${eventId}`): Playing {
		return { src, title: bird.common_name, sub: date ? `${dayWord(date, today ?? undefined)}, ${when}` : when, sci: bird.sci_name, detection: eventId };
	}

	/** What the bar's play button plays: the detection picked from the list, or the visit's recording. */
	const dockClip = $derived.by((): Playing | null => {
		const sv = selectedVisit;
		if (!sv) return null;
		if (picked?.clip) return clipOf(sv.lane, picked.id, time(picked.start_utc_ms, tz), picked.clip.url);
		return sv.visit.clip_event_id !== null ? clipOf(sv.lane, sv.visit.clip_event_id, visitWhen(sv.visit)) : null;
	});

	/** The last recording this page asked the player for. */
	let asked: string | null = null;

	// The picked visit's bar is its recording's player too: while it shows, the player at the foot of
	// the app stays out of sight and only plays (two bars, one above the other, saying the same
	// thing, otherwise).
	$effect(() => {
		nowPlaying.hosted = selectedVisit ? (dockClip?.src ?? null) : null;
		return () => (nowPlaying.hosted = null);
	});
	/** How far through its recording the bar's player is (0 while it plays something else, or nothing). */
	const dockProgress = $derived(dockClip && nowPlaying.clip?.src === dockClip.src ? nowPlaying.progress : 0);

	/** Put the picked visit away, and with it the sound that was its own. */
	function putAway() {
		const mine = dockClip?.src;
		endDay();
		chosen.set({ bird: 0, visit: 0, list: false, det: 0 });
		if (mine && nowPlaying.clip?.src === mine) nowPlaying.close();
	}

	function hear(clip: Playing) {
		asked = clip.src;
		nowPlaying.play(clip);
	}

	function select(lane: Lane, v: Visit) {
		endDay();
		chosen.set({ bird: lane.species_id, visit: v.start_utc_ms, list: false, det: 0 });
		// Picking a visit is asking to hear it: its recording plays at once. One with no recording
		// kept doesn't leave the last pick sounding as if it were this one.
		if (v.clip_event_id !== null) hear(clipOf(lane, v.clip_event_id, visitWhen(v)));
		else if (asked && nowPlaying.clip?.src === asked) nowPlaying.close();
		void clearOfDock();
	}

	/** The bar must not come to sit on the very visit that was picked, nor the player that rises under
	 * the bar: where either would (a visit low in the window), the page moves up by as much as it
	 * takes to show the visit above the bar. A visit that wasn't in the window is left where it is. */
	async function clearOfDock() {
		await tick();
		// (Once the player at the foot of the app has taken its room, which lifts the bar.)
		await new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done)));
		const block = document.querySelector<HTMLElement>('.blk.sel');
		if (!block || !dock) return;
		const at = block.getBoundingClientRect();
		const bar = dock.getBoundingClientRect();
		const under = at.bottom + 12 - bar.top;
		if (under > 0 && at.top < window.innerHeight) window.scrollBy({ top: under });
	}

	/** How far through the day (in hundredths) a label is drawn before its line instead of after it:
	 * the sunset's, which is the wider, sooner than "Now". */
	const LATE = { sun: 84, now: 90 };
	/** And how early a sunrise has to be for its label to stand after it: before it there is no room. */
	const EARLY = 14;

	/** A visit the keyboard reaches (or a press on the sliver of one) is not left under the names'
	 * column, which stays put while the day moves beneath it: the browser brings into view only
	 * what is outside the chart's window, and this is inside it, out of sight. */
	function clearOfNames(e: FocusEvent) {
		const block = e.target instanceof HTMLElement && e.target.classList.contains('blk') ? e.target : null;
		const names = block?.closest('.lane')?.querySelector('.label-col')?.getBoundingClientRect();
		if (!scroller || !block || !names) return;
		const under = names.right + 8 - block.getBoundingClientRect().left;
		if (under > 0) scroller.scrollLeft = Math.max(0, scroller.scrollLeft - under);
	}

	function laneKeys(e: KeyboardEvent, lane: ViewLane, i: number) {
		const step = e.key === 'ArrowRight' ? 1 : e.key === 'ArrowLeft' ? -1 : 0;
		if (!step) return;
		const j = i + step;
		if (j < 0 || j >= lane.blocks.length) return;
		e.preventDefault();
		select(lane, lane.blocks[j].v);
		((e.currentTarget as HTMLElement).parentElement?.children[j] as HTMLElement | undefined)?.focus();
	}

	const focusable = (lane: ViewLane, v: Visit) =>
		selected?.species_id === lane.species_id ? selected.start === v.start_utc_ms : lane.visits[0] === v;

	async function confirm() {
		const event = shownEvent;
		if (!event) return;
		confirming = true;
		unsaid = null;
		try {
			const r = await api.review(event.id, 'yes', requestId());
			event.status = r.status as BirdEvent['status'];
		} catch (e) {
			unsaid = { id: event.id, text: e instanceof ApiError ? e.message : 'That didn’t work. Try again.' };
		} finally {
			confirming = false;
		}
	}

	// ---- play the day ----------------------------------------------------------------------------

	/**
	 * Each bird's clearest recorded visit, every bird of the day, in the order those visits happened:
	 * so the day is played from its start to its end, and what marks the playing one in the chart
	 * moves across it one way. (In the order the birds were first heard, each at its clearest, the
	 * mark jumped back and forth over the day; and only the first sixteen birds were played, which
	 * its owner took for a fault.)
	 */
	const picks = $derived.by(() => {
		const out: Pick[] = [];
		for (const lane of day?.lanes ?? []) {
			const recorded = lane.visits.filter((v) => v.clip_event_id !== null);
			if (!recorded.length) continue;
			const best = recorded.reduce((a, b) => (b.max_conf > a.max_conf ? b : a));
			out.push({ species_id: lane.species_id, name: lane.common_name, sci: lane.sci_name, start: best.start_utc_ms, clip: clipOf(lane, best.clip_event_id!, visitWhen(best)) });
		}
		return out.sort((a, b) => a.start - b.start);
	});
	/** Where the recording now playing in the run stands in the day, for the line drawn down the chart. */
	const playX = $derived(playIndex >= 0 && playlist[playIndex] ? (localMinutes(playlist[playIndex].start, tz) / 1440) * 100 : null);
	/** About how long the run takes, at the six seconds or so a recording lasts. */
	const reelMinutes = $derived(Math.max(1, Math.round((picks.length * 6.5) / 60)));

	// The player plays one recording and stops. The day's run listens for that stop to play the next:
	// a recording asked for is first waited for (one that was already sounding has to be heard to
	// stop before the new one can be heard to start), then sounding, then over.
	let phase: 'stale' | 'waiting' | 'sounding' = 'waiting';
	let stall: ReturnType<typeof setTimeout> | null = null;
	let pressedPlayer = 0;

	function playDay() {
		if (!picks.length) return;
		playlist = picks;
		playIndex = 0;
		playCurrent();
	}

	function playCurrent() {
		const item = playlist[playIndex];
		if (!item) return endDay();
		// Each bird's visit is picked as it plays, so its details are in the bar under the chart.
		chosen.set({ bird: item.species_id, visit: item.start, list: false, det: 0 });
		phase = nowPlaying.playing ? 'stale' : 'waiting';
		hear(item.clip);
		if (stall) clearTimeout(stall);
		// One that never starts (its file has gone, say) doesn't hold up the rest.
		stall = setTimeout(() => {
			if (playIndex >= 0 && phase !== 'sounding') playNext();
		}, 12_000);
	}

	function playNext() {
		playIndex += 1;
		playCurrent();
	}

	/** The run is over; whatever is sounding goes on to its end. */
	function endDay() {
		if (stall) clearTimeout(stall);
		stall = null;
		playIndex = -1;
		playlist = [];
	}

	/** The page's own Stop: the run is over and the player is put away. */
	function stopDay() {
		const item = playlist[playIndex];
		endDay();
		if (item && nowPlaying.clip?.src === item.clip.src) nowPlaying.close();
	}

	$effect(() => {
		const sounding = nowPlaying.playing;
		const src = nowPlaying.clip?.src ?? null;
		untrack(() => {
			const item = playlist[playIndex];
			if (!item) return;
			// Something else was asked for, or the player was put away: the run is over.
			if (src !== item.clip.src) return endDay();
			if (phase === 'stale') {
				if (!sounding) phase = 'waiting';
			} else if (phase === 'waiting') {
				if (sounding) phase = 'sounding';
			} else if (!sounding) {
				// It was sounding and has stopped. At its own end, the next bird; stopped by hand in the
				// player, the run stops with it.
				if (performance.now() - pressedPlayer < 500) endDay();
				else playNext();
			}
		});
	});

	function openPicker() {
		if (!picker) return;
		try {
			picker.showPicker();
		} catch {
			picker.focus();
		}
	}

	const visitWhen = (v: Visit) => `${time(v.start_utc_ms, tz)}${v.end_utc_ms - v.start_utc_ms > 90000 ? ` – ${time(v.end_utc_ms, tz)}` : ''}`;
	const visitWeather = (v: Visit) => {
		const hour = Math.floor(localMinutes(v.start_utc_ms, tz) / 60);
		const w = day?.weather.find((x) => x.hour === hour);
		if (!w || w.temp_c === null) return '';
		const word = weatherWord(w.condition_code).toLowerCase();
		return ` · ${degrees(w.temp_c)}${tempUnit()}${word ? `, ${word}` : ''}`;
	};
	// The time axis: a label every three hours, in the reader's clock.
	const HOURS = $derived([0, 3, 6, 9, 12, 15, 18, 21, 24].map((h) => [hourLabel(h), (h / 24) * 100] as const));
</script>

<svelte:head><title>{heading ? `${heading} · Journal` : 'Journal'} · Wrennie</title></svelte:head>

<header class="page-top top">
	<div>
		<h1 class="page-title">Journal</h1>
		<p class="lede">Each day at {station.info?.name ?? 'your station'}, from the first song to the last.</p>
	</div>
	<div class="page-tools">
		<button class="btn btn-line btn-icon" type="button" aria-label="The seven days before" disabled={!weekBefore} onclick={() => weekBefore && go(weekBefore)}>
			<Icon name="chevLeft" size={18} />
		</button>
		<span class="pick">
			<button class="btn btn-line date-btn" type="button" onclick={openPicker}>
				<Icon name="calendar" size={17} />
				<span class="date-long">{heading}</span><span class="date-short">{headingShort}</span><span class="visually-hidden">. Pick another date</span>
				<Icon name="chevDown" size={15} />
			</button>
			<input
				bind:this={picker}
				type="date"
				class="picker"
				tabindex="-1"
				aria-hidden="true"
				value={date ?? ''}
				min={firstDate ?? undefined}
				max={today ?? undefined}
				onchange={(e) => {
					const v = e.currentTarget.value;
					if (v) go(v);
				}}
			/>
		</span>
		<button class="btn btn-line btn-icon" type="button" aria-label="The seven days after" disabled={!weekAfter} onclick={() => weekAfter && go(weekAfter)}>
			<Icon name="chevRight" size={18} />
		</button>
		<button class="btn btn-quiet" type="button" disabled={!today || date === today} onclick={() => today && go(today)}>Today</button>
	</div>
</header>

{#if week.length}
	<nav class="week" aria-label={weekEnd === today ? 'The last seven days' : 'Seven days'} bind:this={strip}>
		{#each week as d (d.date)}
			<!-- (The chosen day is always a day that stands out, even one typed into the address that
			     is still to come or from before the station began.) -->
			{#if (d.kind === 'future' || d.kind === 'before') && d.date !== date}
				<span class="wd {d.kind}">
					<span class="wd-day"><span class="wd-name">{d.name}</span><span class="wd-num">{d.number}</span></span>
					<span class="wd-note">{d.kind === 'future' ? 'To come' : 'Not listening'}</span>
				</span>
			{:else}
				<a
					class="wd"
					class:on={d.date === date}
					class:silent={d.kind === 'silent'}
					href={dayHref(d.date)}
					aria-current={d.date === date ? 'date' : undefined}
					data-sveltekit-noscroll
					data-sveltekit-keepfocus
				>
					<span class="wd-day"><span class="wd-name">{d.name}</span><span class="wd-num">{d.number}</span></span>
					<span class="wd-bars">
						{#if d.hours}<HourBars hours={d.hours} height={22} current={d.date === today ? hourNow : -1} said={(n, h) => `${n >= 0.5 ? plural(Math.round(n), 'detection') : 'Nothing heard'}\n${hourSpan(h, hourLabel)}`} />{:else if d.kind === 'silent'}<span class="flat"></span>{/if}
					</span>
					<span class="wd-note">
						{#if d.kind === 'heard'}{plural(d.species, 'species', 'species')}{:else if d.kind === 'silent'}Silent{:else if d.kind === 'future'}To come{:else if d.kind === 'before'}Not listening{:else}&nbsp;{/if}
					</span>
				</a>
			{/if}
		{/each}
	</nav>
{/if}

<!-- Birds heard clearly that day but set aside, because they are unlikely here at that time of year:
     named in one quiet line, with the way to the page that says why (and where to say "it was here"). -->
{#snippet setAside()}
	{#if day?.aside?.length}
		<p class="aside-note">
			Set aside as unlikely {asideWhen}:
			{#each day.aside as a, i (a.species_id)}{i ? ', ' : ''}{a.common_name} ({number(a.detections)}<span class="visually-hidden">{a.detections === 1 ? ' detection' : ' detections'}</span>){/each}.
			<a class="link" href="/review/set-aside">See why</a>
		</p>
	{/if}
{/snippet}

{#if error}
	<p class="card quiet-day">Couldn’t load this day: {error}</p>
{:else if !day || !view || !lanes}
	<div class="skeleton" style="height: 480px; border-radius: 20px" aria-hidden="true"></div>
{:else if !day.summary.events}
	<section class="card quiet-day">
		<h2 class="section-title">{firstDate && date && date < firstDate ? 'The station wasn’t listening yet' : 'A silent day'}</h2>
		<p>
			{#if firstDate && date && date < firstDate}
				Listening began on {longDate(firstDate)}{today && firstDate.slice(0, 4) !== today.slice(0, 4) ? `, ${firstDate.slice(0, 4)}` : ''}.
			{:else if date === today}
				Nothing heard yet today. Birds appear here the moment they’re heard.
			{:else}
				No birds were recorded on this day. The microphone may have been off, or it was simply quiet.
			{/if}
		</p>
	</section>
	{@render setAside()}
{:else}
	<section class="story card" class:solo={!picks.length} aria-labelledby="story-title">
		<div class="story-text">
			{#if story}
				<h2 id="story-title" class="finding-line"><strong>{story.count}</strong> {story.when}{story.rest}</h2>
			{/if}
			<!-- (Three facts and no more: what else the day holds is in the chart below it.) -->
			<ul class="facts">
				<li><b>{number(day.summary.events)}</b> {day.summary.events === 1 ? 'detection' : 'detections'}</li>
				{#if busiest !== null}<li>Busiest at <b>{hourLabel(busiest)}</b></li>{/if}
				{#if dayWeather}<li><Icon name={dayWeather.icon} size={16} /><span><b>{dayWeather.range}</b>{dayWeather.word ? `, ${dayWeather.word}` : ''}</span></li>{/if}
			</ul>
		</div>
		{#if picks.length}
			<div class="reel panel-deep">
				<div class="reel-top">
					<span class="faces" aria-hidden="true">
						{#each picks.slice(0, 6) as p (p.species_id)}<span class="face"><BirdArt sci={p.sci} size={30} radius={15} /></span>{/each}
					</span>
					{#if playIndex >= 0}
						<button class="btn btn-gold" type="button" onclick={stopDay}><Icon name="pause" size={16} />Stop</button>
					{:else}
						<button class="btn btn-gold" type="button" onclick={playDay}><Icon name="play" size={16} />Play the day</button>
					{/if}
				</div>
				<p class="reel-note" aria-live="polite">
					{#if playIndex >= 0}
						Playing {playIndex + 1} of {playlist.length}: <strong>{playlist[playIndex]?.name}</strong>{playlist[playIndex] ? `, ${time(playlist[playIndex].start, tz)}` : ''}
					{:else if picks.length === 1}
						The day’s one bird, at its clearest.
					{:else}
						{picks.length === 2 ? 'Both birds' : `All ${number(picks.length)} birds`}, each at its clearest, from the day’s first to its last{picks.length >= 8 ? `: about ${plural(reelMinutes, 'minute')}` : ''}.
					{/if}
				</p>
			</div>
		{/if}
	</section>

	<!-- (data-asking: while a visit is picked, its bar is at the foot of the window, and what floats
	     over the page, like the card for a new bird, waits. The card watches for that word being set
	     on something already in the page, so it is said here and not on the bar.) -->
	<section class="timeline card" aria-labelledby="chart-title" data-asking={selectedVisit ? '' : undefined}>
		<div class="tl-tools">
			<h2 id="chart-title" class="section-title">Hour by hour</h2>
			{#if view.birds > 1}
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
				{#if find.trim()}
					<span class="find-count" role="status">{view.night.length + view.daytime.length} of {plural(view.birds, 'bird')}</span>
				{/if}
			{/if}
			<p class="legend">
				<span>A bar is a visit. Fewer detections</span>
				<span class="swatches" aria-hidden="true"><i class="h1"></i><i class="h2"></i><i class="h3"></i></span>
				<span>more</span>
				{#if view.unrecorded}<span class="swatches" aria-hidden="true"><i class="hollow"></i></span><span>no recording kept</span>{/if}
			</p>
		</div>
		<div class="tl-scroll" bind:this={scroller} onfocusin={clearOfNames}>
			<div class="tl">
				<div class="row hours-row" aria-hidden="true">
					<span class="label-col heads"><span>Bird</span><span>Detections</span></span>
					<div class="track">
						{#each HOURS as [label, x], i (i)}
							<span class="hour mono" style:left="{x}%" style:transform="translateX({i === 0 ? '0' : i === HOURS.length - 1 ? '-100%' : '-50%'})">{label}</span>
						{/each}
					</div>
				</div>
				{#if weatherSlots.length}
					<div class="row weather-row" aria-hidden="true">
						<span class="label-col heads"><span>Weather</span></span>
						<div class="track">
							{#each weatherSlots as w (w.hour)}
								<span class="wx" class:day={w.is_day} style:left="{w.left}%"><Icon name={w.icon} size={15} /><span>{degrees(w.temp_c ?? 0)}°</span></span>
							{/each}
						</div>
					</div>
				{/if}
				<div class="body">
					<div class="overlay" aria-hidden="true">
						{#if lanes.sunriseX !== null}<span class="shade dawn" style:left="0" style:width="{lanes.sunriseX}%"></span>{/if}
						{#if lanes.sunsetX !== null}<span class="shade dusk" style:left="{lanes.sunsetX}%" style:right="0"></span>{/if}
						{#each [12.5, 25, 37.5, 50, 62.5, 75, 87.5] as x (x)}<span class="grid" style:left="{x}%"></span>{/each}
						{#if lanes.sunriseX !== null && day.sun?.sunrise_utc_ms}
							<span class="sunmark" class:before={lanes.sunriseX >= EARLY} style:left="{lanes.sunriseX}%"><span><Icon name="sunrise" size={14} />Sunrise {time(day.sun.sunrise_utc_ms, tz)}</span></span>
						{/if}
						{#if lanes.sunsetX !== null && day.sun?.sunset_utc_ms}
							<span class="sunmark" class:before={lanes.sunsetX > LATE.sun} style:left="{lanes.sunsetX}%"><span><Icon name="sunset" size={14} />Sunset {time(day.sun.sunset_utc_ms, tz)}</span></span>
						{/if}
						{#if view.nowX !== null}<span class="now" class:late={view.nowX > LATE.now} style:left="{view.nowX}%"><span class="mono">Now</span></span>{/if}
						<!-- While the day plays: a line where the recording now sounding stands in the day. It
						     moves one way, left to right, so the eye has one thing to follow. -->
						{#if playX !== null}<span class="playhead" style:left="{playX}%"></span>{/if}
					</div>
					{#snippet laneRow(lane: ViewLane)}
						<div
							class="row lane"
							class:asked={lane.species_id === birdId && !selected}
							data-bird={lane.species_id}
							role="group"
							aria-label="{lane.common_name}, {plural(lane.events, 'detection')}"
						>
							<span class="label-col">
								<a class="lane-label" href="/birds/{lane.species_id}">
									<BirdArt sci={lane.sci_name} size={26} radius={13} />
									<span class="lane-name bird-name">{lane.common_name}</span>
									<span class="lane-count mono">{number(lane.events)}</span>
								</a>
							</span>
							<div class="track">
								{#each lane.blocks as b, i (b.v.start_utc_ms)}
									<button
										class="blk heat-{b.heat}"
										class:sel={selected?.species_id === lane.species_id && selected.start === b.v.start_utc_ms}
										class:rec={b.v.clip_event_id !== null}
										style:left="{b.left}%"
										style:width="{b.width}%"
										tabindex={focusable(lane, b.v) ? 0 : -1}
										title="{visitWhen(b.v)} · {plural(b.v.events, 'detection')}"
										aria-label="{lane.common_name} at {time(b.v.start_utc_ms, tz)}, {plural(b.v.events, 'detection')}"
										onclick={() => select(lane, b.v)}
										onkeydown={(e) => laneKeys(e, lane, i)}
									></button>
								{/each}
							</div>
						</div>
					{/snippet}
					{#if view.night.length}
						<div class="group"><Icon name="moon" size={14} />Overnight</div>
						{#each view.night as lane (lane.species_id)}{@render laneRow(lane)}{/each}
					{/if}
					{#if view.daytime.length}
						<div class="group"><Icon name="sun" size={14} />Daytime, in order of first song</div>
						{#each view.daytime as lane (lane.species_id)}{@render laneRow(lane)}{/each}
					{/if}
					{#if !view.night.length && !view.daytime.length}
						<p class="none">No bird heard on this day matches “{find.trim()}”. <button class="link" type="button" onclick={() => chosen.set({ find: '' })}>Show them all</button></p>
					{/if}
				</div>
			</div>
		</div>

		{#if selectedVisit}
			{@const { lane, visit } = selectedVisit}
			{@const at = picked?.start_utc_ms ?? visit.start_utc_ms}
			<!-- The picked visit comes to the reader: a slim bar that stays at the foot of the window while
			     the chart is in it, and rests under the chart's last row at the end of it. -->
			<div class="dock" role="region" aria-label="The visit you picked" bind:this={dock}>
				{#if dockProgress > 0}<span class="dock-progress" style:width="{dockProgress * 100}%" aria-hidden="true"></span>{/if}
				<div class="dock-row">
					<a class="dock-art" href="/birds/{lane.species_id}" aria-label="{lane.common_name}: its page"><BirdArt sci={lane.sci_name} size={48} radius={12} /></a>
					<div class="dock-text">
						<h3 id="visit-title" class="bird-name">{lane.common_name}</h3>
						<!-- (How many detections a longer visit had is on the button that opens them.) -->
						<p class="dock-meta">{visitWhen(visit)}{visit.events > 1 ? '' : ' · 1 detection'}{visitWeather(visit)}</p>
					</div>
					{#if visit.events > 1}
						<button class="more-btn" type="button" aria-expanded={visitOpen} aria-controls="visit-detections" onclick={toggleVisit}>
							<!-- (A space that opens a tag is dropped, so these are written out.) -->
							<span>{visitOpen ? 'Hide' : 'Show'}<span class="more-whose">{' '}the visit’s</span> {number(visit.events)} detections</span><Icon name="chevDown" size={14} />
						</button>
					{/if}
					<span class="dock-sure"><Meter conf={picked?.max_conf ?? visit.max_conf} word={confidenceWord(picked?.max_conf ?? visit.max_conf)} size="sm" /></span>
					{#if shownEvent?.status === 'verified'}
						<span class="chip chip-moss dock-said"><Icon name="check" size={14} weight={2.4} />Confirmed by you</span>
					{:else if shownEvent && auth.can('member')}
						<button class="btn btn-line sm dock-said" type="button" onclick={confirm} disabled={confirming}><Icon name="check" size={15} weight={2.25} />It’s right</button>
					{/if}
					{#if dockClip}
						<span class="dock-play"><PlayButton clip={dockClip} size={44} solid label="{lane.common_name} at {time(at, tz)}" /></span>
					{:else}
						<span class="dock-none">No recording kept</span>
					{/if}
					<a class="more-link dock-open" href="/detections/{picked?.id ?? visit.clip_event_id ?? visit.best_event_id}">
						Open the detection<Icon name="arrowRight" size={15} />
					</a>
					<button class="dock-close" type="button" onclick={putAway} aria-label="Put this away" title="Put this away (Esc)"><Icon name="x" size={16} /></button>
				</div>
				{#if unsaid && unsaid.id === shownEvent?.id}<p class="dets-note" role="alert">{unsaid.text}</p>{/if}
				{#if visitOpen}
					<div id="visit-detections">
						{#if visitEvents === null}
							<div class="skeleton" style="height: 72px; border-radius: 12px" aria-hidden="true"></div>
						{:else if !visitEvents.length}
							<p class="dets-note">Couldn’t load them just now.</p>
						{:else}
							<ul class="dets">
								{#each visitEvents as e (e.id)}
									<li class:on={shownEvent?.id === e.id}>
										<span class="d-time mono">{timeSeconds(e.start_utc_ms, tz)}</span>
										<span class="d-conf"><Meter conf={e.max_conf} word={confidenceWord(e.max_conf)} size="sm" /></span>
										{#if e.status === 'verified'}<span class="chip chip-moss d-chip">Confirmed by you</span>{/if}
										{#if e.clip}
											<button
												class="d-btn"
												type="button"
												aria-pressed={shownEvent?.id === e.id}
												onclick={() => {
													chosen.set({ det: e.id });
													if (e.clip) hear(clipOf(lane, e.id, time(e.start_utc_ms, tz), e.clip.url));
												}}
											>
												<Icon name="play" size={12} />Listen<span class="visually-hidden">{' '}to the one at {timeSeconds(e.start_utc_ms, tz)}</span>
											</button>
										{:else}
											<span class="d-quiet">No recording</span>
										{/if}
										<a class="d-open" href="/detections/{e.id}">Open<span class="visually-hidden">{' '}the detection at {timeSeconds(e.start_utc_ms, tz)}</span><Icon name="arrowRight" size={13} /></a>
									</li>
								{/each}
							</ul>
							{#if visitEvents.length < visit.events}<p class="dets-note">The first {number(visitEvents.length)} are shown.</p>{/if}
						{/if}
					</div>
				{/if}
			</div>
		{:else}
			<p class="dock-empty"><Icon name="headphones" size={16} />Pick a visit in the chart to hear it. What the station knows about it comes up here.</p>
		{/if}
	</section>

	{@render setAside()}
	<p class="day-more">
		<a class="more-link" href="/recordings?from={date}&to={date}">All of the day’s recordings<Icon name="arrowRight" size={15} /></a>
		{#if date}
			<a class="more-link" href={insights.detectionsCsvUrl({ from: date, to: date })} download title="Each detection of this day on its own line, for a spreadsheet">
				The day’s detections as a spreadsheet<Icon name="download" size={15} />
			</a>
		{/if}
	</p>
{/if}

{#if day?.sounds.length}
	<section class="sounds page-section" id="other-sounds" aria-labelledby="sounds-title">
		<div class="section-head">
			<div>
				<h2 id="sounds-title" class="section-title">Other sounds</h2>
				<p>
					Not birds, and never counted as birds. Press a bar to hear what the station took for one: the three clearest of each kind in each
					hour are recorded, and kept for 30 days.
				</p>
			</div>
		</div>
		<div class="card sounds-card">
			<!-- (The heading over the small charts is their scale, from midnight to midnight: for the eye.
			     Each line says its own times in words.) -->
			<div class="sounds-head" aria-hidden="true">
				<span>Sound</span>
				<span>How often</span>
				<span>First and last</span>
				<span class="s-scale">
					{#each [0, 3, 6, 9, 12, 15, 18, 21, 24] as h (h)}<span class:minor={h % 6 !== 0} style:left="{(h / 24) * 100}%">{hourLabel(h)}</span>{/each}
				</span>
			</div>
			<ul>
				{#each day.sounds as s (s.label)}
					{@const open = soundPick?.label === s.label ? soundPick.hour : -1}
					<li class:open={open >= 0}>
						<span class="s-name">{s.name}</span>
						<span class="s-times">{s.times === 1 ? 'once' : `${number(s.times)} times`}</span>
						<span class="s-when mono">{s.times === 1 ? time(s.first_utc_ms, tz) : `${time(s.first_utc_ms, tz)} – ${time(s.last_utc_ms, tz)}`}</span>
						<span class="s-hours">
							<HourBars
								hours={s.hours}
								height={24}
								picked={open}
								does="Hear what was recorded"
								onpick={(h) => pickSound(s, h)}
								said={(n, h) =>
									`${n === 0 ? 'Not heard' : `${s.name}, ${n === 1 ? 'once' : `${number(n)} times`}`}\n${hourSpan(h, hourLabel)}${n ? (s.recorded[h] ? ` · ${number(s.recorded[h])} recorded` : ' · none recorded') : ''}`}
							/>
						</span>
						{#if open >= 0}
							{@const kept = soundHour?.items.filter((i) => i.clip) ?? []}
							{@const withIt = s.hours.flatMap((n, h) => (n > 0 ? [h] : []))}
							{@const before = withIt[withIt.indexOf(open) - 1]}
							{@const after = withIt[withIt.indexOf(open) + 1]}
							<div class="s-heard" role="region" aria-label="{s.name}, {hourSpan(open, hourLabel)}">
								<div class="s-heard-head">
									<strong>{s.name} · {hourSpan(open, hourLabel)}</strong>
									<span class="s-step">
										{#if withIt.length > 1}
											<!-- (The hours stand close together in the strip, and a fingertip covers two of them:
											     from the hour that opened, these go on to the one that was meant.) -->
											{@const earlier = before === undefined ? 'No earlier hour' : `Earlier: ${hourSpan(before, hourLabel)}`}
											{@const later = after === undefined ? 'No later hour' : `Later: ${hourSpan(after, hourLabel)}`}
											<button
												class="btn btn-quiet btn-icon sm"
												type="button"
												aria-disabled={before === undefined}
												aria-label={earlier}
												title={earlier}
												onclick={() => before !== undefined && pickSound(s, before)}><Icon name="chevLeft" size={16} /></button
											>
											<button
												class="btn btn-quiet btn-icon sm"
												type="button"
												aria-disabled={after === undefined}
												aria-label={later}
												title={later}
												onclick={() => after !== undefined && pickSound(s, after)}><Icon name="chevRight" size={16} /></button
											>
										{/if}
										<button class="btn btn-quiet btn-icon sm" type="button" aria-label="Close" onclick={() => chosen.set({ sound: '', hour: -1 })}><Icon name="x" size={16} /></button>
									</span>
								</div>
								{#if soundError}
									<p class="s-note" role="alert">{soundError}</p>
								{:else if !soundHour}
									<p class="s-note">Looking…</p>
								{:else}
									<p class="s-note">
										Noted {soundHour.times === 1 ? 'once' : `${number(soundHour.times)} times`} in this hour.
										{#if !kept.length}
											No recording of it is here to play: they are kept for 30 days, only while the disk has room, and only since the station
											began recording other sounds.
										{:else if kept.length < soundHour.times}
											The {kept.length === 1 ? 'clearest was' : `${number(kept.length)} clearest were`} recorded:
										{:else}
											{kept.length === 1 ? 'It was recorded:' : 'Each was recorded:'}
										{/if}
									</p>
									{#if kept.length}
										<ol class="s-list">
											{#each kept as item (item.id)}
												<li>
													<PlayButton clip={soundClip(soundHour, item)} size={36} label="{s.name} at {timeSeconds(item.start_utc_ms, tz)}" />
													<span class="mono">{timeSeconds(item.start_utc_ms, tz)}</span>
													<span class="s-score">BirdNET’s score for “{s.name}”: {fixed(item.max_conf, 2)}</span>
												</li>
											{/each}
										</ol>
									{/if}
								{/if}
							</div>
						{/if}
					</li>
				{/each}
			</ul>
		</div>
	</section>
{/if}

<style>
	/* The chart is the page's main thing: what stands above it is kept short, so that it shows on
	   opening in a laptop's window. */
	.top {
		padding-bottom: 14px;
	}
	/* (In a short window the line under the page's name gives its room to the chart.) */
	@media (max-height: 700px) {
		.top .lede {
			display: none;
		}
	}
	.pick {
		position: relative;
	}
	.picker {
		position: absolute;
		inset: 0;
		opacity: 0;
		pointer-events: none;
	}
	.date-btn {
		padding: 0 16px;
	}
	.date-short {
		display: none;
	}

	/* ---- the week ---- */
	.week {
		display: grid;
		grid-template-columns: repeat(7, minmax(0, 1fr));
		gap: 10px;
		margin-bottom: 14px;
	}
	/* A day: its name and number, and beside them a small picture of its hours over how many
	   species it had. */
	.wd {
		display: grid;
		grid-template-columns: auto minmax(0, 1fr);
		grid-template-areas:
			'day bars'
			'day note';
		align-items: end;
		gap: 2px 12px;
		min-width: 0;
		padding: 9px 12px 9px 14px;
		border: 1px solid var(--line);
		border-radius: var(--radius);
		background: var(--surface);
		color: var(--ink);
		transition: border-color 0.16s ease;
	}
	a.wd:hover {
		border-color: var(--ink-3);
		color: var(--ink);
	}
	.wd-day {
		grid-area: day;
		align-self: center;
		display: flex;
		flex-direction: column;
		min-width: 30px;
	}
	.wd-name {
		font-size: 12.5px;
		font-weight: 600;
		color: var(--ink-3);
	}
	.wd-num {
		font-size: 22px;
		font-weight: 650;
		line-height: 1.1;
		letter-spacing: -0.02em;
		font-variant-numeric: tabular-nums;
	}
	.wd-bars {
		grid-area: bars;
		min-width: 0;
		height: 22px;
		/* The little picture's quiet hours are drawn a shade stronger than the card's own edge. */
		--line: var(--line-2);
	}
	.wd-note {
		grid-area: note;
		font-size: 12.5px;
		color: var(--ink-2);
		white-space: nowrap;
		overflow: hidden;
		text-overflow: ellipsis;
	}
	/* The chosen day. */
	.wd.on {
		border-color: var(--primary);
		background: var(--primary);
		color: var(--on-primary);
	}
	.wd.on .wd-name,
	.wd.on .wd-note {
		color: color-mix(in oklab, var(--on-primary) 78%, transparent);
	}
	.wd.on .wd-bars {
		--moss: var(--gold);
		--ember: var(--on-primary);
		--line: color-mix(in oklab, var(--on-primary) 30%, transparent);
		--sunken: color-mix(in oklab, var(--on-primary) 14%, transparent);
	}
	/* (In the dark the chosen day is the light one, and gold is too pale to draw on it.) */
	@media (prefers-color-scheme: dark) {
		:global(:root:not([data-theme='light'])) .wd.on .wd-bars {
			--moss: var(--on-primary);
		}
	}
	:global(:root[data-theme='dark']) .wd.on .wd-bars {
		--moss: var(--on-primary);
	}
	/* A day nothing was heard on: a level line where its picture would be. */
	.flat {
		display: block;
		margin-top: 19px;
		height: 3px;
		border-radius: 2px;
		background: var(--line);
	}
	.wd.silent .wd-note {
		color: var(--ink-3);
	}
	.wd.silent.on .wd-note {
		color: color-mix(in oklab, var(--on-primary) 78%, transparent);
	}
	/* A day still to come (or before the station began): an outline with nothing in it. */
	.wd.future,
	.wd.before {
		border-style: dashed;
		border-color: var(--line-2);
		background: transparent;
	}
	.wd.future .wd-num,
	.wd.before .wd-num,
	.wd.future .wd-note,
	.wd.before .wd-note {
		color: var(--ink-3);
	}

	/* ---- the day's story ---- */
	.story {
		display: grid;
		/* (The card to play the day from is as wide as its row of birds and its button need.) */
		grid-template-columns: minmax(0, 1fr) auto;
		align-items: center;
		gap: 14px 24px;
		margin-bottom: 14px;
		padding: 16px 16px 16px 24px;
	}
	/* (A day none of whose recordings were kept has nothing to play: its story has the card's width.) */
	.story.solo {
		grid-template-columns: minmax(0, 1fr);
	}
	.story-text {
		display: flex;
		flex-direction: column;
		gap: 12px;
		min-width: 0;
	}
	.story h2 {
		max-width: 46ch;
		text-wrap: balance;
	}
	.facts {
		list-style: none;
		margin: 0;
		padding: 0;
		display: flex;
		flex-wrap: wrap;
		gap: 4px 20px;
		font-size: 13.5px;
		color: var(--ink-2);
	}
	.facts li {
		display: inline-flex;
		align-items: center;
		gap: 6px;
		white-space: nowrap;
	}
	.facts b {
		font-weight: 650;
		color: var(--ink);
		font-variant-numeric: tabular-nums;
	}
	.facts :global(svg) {
		color: var(--ink-3);
	}
	.reel {
		display: flex;
		flex-direction: column;
		gap: 8px;
		min-width: min(300px, 100%);
		padding: 12px 14px 12px 16px;
		border-radius: var(--radius);
	}
	.reel-top {
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: 12px;
	}
	/* The birds stand whole beside the button: neither gives way to the other. */
	.faces {
		display: flex;
		flex: none;
		padding-left: 8px;
	}
	.reel-top .btn {
		flex: none;
	}
	/* On a narrow phone the row shows the birds there is room for beside the button. */
	@media (max-width: 480px) {
		.face:nth-child(n + 5) {
			display: none;
		}
	}
	@media (max-width: 370px) {
		.face:nth-child(n + 3) {
			display: none;
		}
	}
	.face {
		flex: none;
		margin-left: -8px;
		border: 2px solid var(--deep);
		border-radius: 50%;
		overflow: hidden;
	}
	.reel-note {
		font-size: 13px;
		line-height: 1.4;
		color: var(--on-deep-2);
	}
	.reel-note strong {
		color: var(--on-deep);
	}
	.reel :global(:focus-visible) {
		outline-color: var(--gold);
	}

	.quiet-day {
		display: flex;
		flex-direction: column;
		gap: 8px;
		padding: 26px;
		max-width: 620px;
		color: var(--ink-2);
	}
	.quiet-day h2 {
		color: var(--ink);
	}

	/* ---- the chart ---- */
	.timeline {
		padding: 16px 0;
	}
	.tl-tools {
		display: flex;
		align-items: center;
		flex-wrap: wrap;
		gap: 8px 16px;
		padding: 0 24px 10px;
	}
	.find {
		display: flex;
		align-items: center;
		gap: 8px;
		width: min(100%, 250px);
		height: 36px;
		padding: 0 12px;
		border: 1px solid var(--line-2);
		border-radius: 999px;
		background: var(--surface);
		color: var(--ink-3);
	}
	.find:focus-within {
		border-color: var(--moss);
	}
	.find input {
		flex-grow: 1;
		min-width: 0;
		border: 0;
		outline: 0;
		background: transparent;
		font-size: 14px;
		color: var(--ink);
	}
	.find input::placeholder {
		color: var(--ink-3);
	}
	.find-count {
		font-size: 13px;
		color: var(--ink-3);
	}
	.legend {
		display: flex;
		align-items: center;
		flex-wrap: wrap;
		gap: 4px 7px;
		margin-left: auto;
		font-size: 12.5px;
		color: var(--ink-3);
	}
	.swatches {
		display: inline-flex;
		gap: 3px;
	}
	.swatches i {
		width: 9px;
		height: 14px;
		border-radius: 3px;
		background: var(--shade);
	}
	/* Three shades, for a visit of one or two detections, of a few, and of ten or more. */
	.swatches .h1,
	.blk.heat-1 {
		--shade: var(--heat-2);
	}
	.swatches .h2,
	.blk.heat-2 {
		--shade: var(--heat-3);
	}
	.swatches .h3,
	.blk.heat-3 {
		--shade: var(--heat-4);
	}
	.swatches .hollow {
		--shade: var(--heat-3);
		margin-left: 8px;
		background: var(--surface);
		box-shadow: inset 0 0 0 1.5px var(--shade);
	}
	.tl-scroll {
		--label: 236px;
		--edge: 24px;
		--gap: 14px;
		overflow-x: auto;
		overflow-y: hidden; /* (sideways only: on a phone, a finger can't drag it up and down) */
		/* What is brought into view (a visit reached with the keys, say) comes clear of the names. */
		scroll-padding-left: calc(var(--edge) + var(--label) + var(--gap));
		scroll-padding-right: var(--edge);
	}
	.none {
		position: relative;
		z-index: 1;
		padding: 18px 0 12px;
		font-size: 14px;
		color: var(--ink-2);
	}
	.link {
		border: 0;
		background: none;
		padding: 0 0 0 4px;
		font-weight: 600;
		color: var(--moss-ink);
	}
	.tl {
		min-width: 820px;
		padding: 0 var(--edge) 4px;
	}
	.row {
		display: grid;
		grid-template-columns: calc(var(--label) + var(--gap)) minmax(0, 1fr);
		align-items: center;
	}
	/* The names stay where they are while the day is drawn sideways beneath them. Their column
	   keeps its own margins as it does (the card's at the edge, and the space before the hours), so
	   it hides what passes under it whole, and a visit coming out from under a name is never right
	   against it. */
	.label-col,
	.group {
		position: sticky;
		left: 0;
		z-index: 2;
		margin-left: calc(-1 * var(--edge));
		padding-left: var(--edge);
		background: var(--surface);
	}
	.label-col {
		align-self: stretch;
		display: flex;
		align-items: center;
		min-width: 0;
		padding-right: var(--gap);
	}
	/* What the two columns under it hold: the bird, and how many times it was detected. */
	.heads {
		justify-content: space-between;
		gap: 8px;
		font-size: 12.5px;
		font-weight: 600;
		color: var(--ink-3);
	}
	.track {
		position: relative;
		height: 100%;
	}
	.hours-row {
		height: 24px;
	}
	.hour {
		position: absolute;
		top: 3px;
		font-size: 12px;
		font-weight: 500;
		color: var(--ink-3);
		white-space: nowrap;
	}
	.weather-row {
		height: 26px;
		margin-bottom: 4px;
	}
	.wx {
		position: absolute;
		top: 50%;
		transform: translate(-50%, -50%);
		display: inline-flex;
		align-items: center;
		gap: 4px;
		font-size: 12px;
		color: var(--ink-3);
	}
	.wx.day {
		color: var(--ember);
	}
	.wx span {
		color: var(--ink-2);
	}
	.body {
		position: relative;
	}
	.overlay {
		position: absolute;
		top: 0;
		bottom: 0;
		left: calc(var(--label) + var(--gap));
		right: 0;
		pointer-events: none;
		/* (Whatever is drawn over the day stays within it: nothing of it widens the chart.) */
		overflow-x: clip;
	}
	/* The night, shaded: before sunrise and after sunset. */
	.shade {
		position: absolute;
		top: 0;
		bottom: 0;
		background: var(--night);
	}
	.shade.dawn {
		border-radius: 8px 0 0 8px;
	}
	.shade.dusk {
		border-radius: 0 8px 8px 0;
	}
	.grid {
		position: absolute;
		top: 0;
		bottom: 0;
		width: 1px;
		background: var(--line);
		opacity: 0.6;
	}
	.sunmark,
	.now {
		position: absolute;
		top: 0;
		bottom: 0;
		width: 0;
	}
	/* Sunrise and sunset are named inside the shade, at its edge. */
	.sunmark span {
		position: absolute;
		top: 9px;
		left: 8px;
		display: inline-flex;
		align-items: center;
		gap: 5px;
		font-size: 12px;
		font-weight: 600;
		color: var(--ink-2);
		white-space: nowrap;
	}
	.sunmark.before span {
		left: auto;
		right: 8px;
	}
	.now {
		border-left: 2px solid var(--ember);
	}
	/* While the day plays: where the recording now sounding stands in the day. It slides from one
	   bird's moment to the next, always the same way. */
	.playhead {
		position: absolute;
		top: 0;
		bottom: 0;
		width: 0;
		border-left: 2px solid var(--moss);
		box-shadow: 0 0 0 3px color-mix(in srgb, var(--moss) 16%, transparent);
		transition: left 0.5s ease;
	}
	@media (prefers-reduced-motion: reduce) {
		.playhead {
			transition: none;
		}
	}
	.now span {
		position: absolute;
		bottom: 4px;
		left: 5px;
		padding: 0 4px;
		border-radius: 4px;
		background: var(--surface);
		font-size: 11.5px;
		font-weight: 600;
		color: var(--ember);
		white-space: nowrap;
	}
	/* Near the day's end the label stands before its line, not after it: after it there is no room
	   left (it hung over the edge, and the chart began to scroll sideways as midnight neared). */
	.now.late span {
		left: auto;
		right: 5px;
	}
	.group {
		display: flex;
		align-items: center;
		gap: 7px;
		height: 32px;
		width: fit-content;
		min-width: calc(var(--edge) + var(--label) + var(--gap));
		padding-right: 8px;
		font-size: 12.5px;
		font-weight: 600;
		color: var(--ink-3);
		white-space: nowrap;
	}
	.lane {
		height: 34px;
	}
	.lane-label {
		flex: 1 1 auto;
		align-self: stretch;
		display: flex;
		align-items: center;
		gap: 10px;
		min-width: 0;
		color: var(--ink);
	}
	.lane-label:hover .lane-name {
		text-decoration: underline;
	}
	.lane-name {
		flex-grow: 1;
		min-width: 0;
		font-size: 15px;
		white-space: nowrap;
		overflow: hidden;
		text-overflow: ellipsis;
	}
	.lane-count {
		font-size: 12.5px;
		color: var(--ink-3);
	}
	.lane .track {
		height: 22px;
	}
	/* Each bird's row has a faint dotted line along it, so an empty hour reads as empty. */
	.lane .track::before {
		content: '';
		position: absolute;
		left: 0;
		right: 0;
		top: 50%;
		border-top: 1px dotted var(--line-2);
	}
	.blk {
		position: absolute;
		top: 0;
		bottom: 0;
		min-width: 6px;
		padding: 0;
		border: 0;
		border-radius: 4px;
		background: var(--shade);
		/* The ring round a visit under the pointer, and the gold one round the visit that is picked. */
		--ring: 0 0 0 0 transparent;
		box-shadow: var(--ring);
		transition: box-shadow 0.15s ease;
	}
	/* A visit no recording was kept of is drawn hollow, in its shade. */
	.blk:not(.rec) {
		background: var(--surface);
		box-shadow:
			inset 0 0 0 1.5px var(--shade),
			var(--ring);
	}
	.blk:hover {
		--ring: 0 0 0 2px var(--surface), 0 0 0 4px var(--line-2);
		z-index: 1;
	}
	.blk.sel,
	.blk.sel:hover {
		--ring: 0 0 0 2px var(--surface), 0 0 0 4.5px var(--gold);
		z-index: 1;
	}

	/* ---- the picked visit ---- */
	.dock,
	.dock-empty {
		margin: 12px 16px 0;
		border-radius: var(--radius);
		background: var(--sunken);
	}
	.dock-empty {
		display: flex;
		align-items: center;
		gap: 10px;
		min-height: 68px;
		padding: 10px 18px;
		font-size: 14px;
		color: var(--ink-2);
	}
	.dock-empty :global(svg) {
		flex: none;
		color: var(--ink-3);
	}
	/* It stays at the foot of the window while the chart is in it, clear of the player at the very
	   foot of the app (which takes its room only while something is in it). */
	.dock {
		position: sticky;
		bottom: max(16px, calc(var(--player-room) + 4px));
		z-index: 5;
		display: flex;
		flex-direction: column;
		gap: 10px;
		padding: 10px 10px 10px 12px;
		border: 1px solid var(--line-2);
		box-shadow: var(--shadow);
	}
	/* How far through its recording the bar's player is: a line along its top edge. */
	.dock-progress {
		position: absolute;
		top: 0;
		left: 12px;
		height: 3px;
		max-width: calc(100% - 24px);
		border-radius: 0 0 3px 3px;
		background: var(--moss);
	}
	.dock-row {
		display: flex;
		align-items: center;
		gap: 8px 16px;
		min-width: 0;
	}
	.dock-art {
		flex: none;
		display: block;
		border-radius: 12px;
	}
	.dock-text {
		flex: 1 1 220px;
		display: flex;
		flex-direction: column;
		gap: 2px;
		min-width: 0;
	}
	.dock h3 {
		font-size: 18px;
		line-height: 1.2;
		white-space: nowrap;
		overflow: hidden;
		text-overflow: ellipsis;
	}
	.dock-meta {
		font-size: 13px;
		line-height: 1.4;
		color: var(--ink-2);
	}
	.more-btn {
		flex: none;
		display: inline-flex;
		align-items: center;
		gap: 4px;
		min-height: 32px;
		padding: 0;
		border: 0;
		background: none;
		font-size: 13px;
		font-weight: 600;
		color: var(--moss-ink);
	}
	.more-btn :global(svg) {
		transition: transform 0.15s ease;
	}
	.more-btn[aria-expanded='true'] :global(svg) {
		transform: rotate(180deg);
	}
	.dock-sure,
	.dock-said,
	.dock-play,
	.dock-none,
	.dock-open,
	.dock-close {
		flex: none;
	}
	.dock-play {
		display: grid;
	}
	.dock-none {
		font-size: 13px;
		color: var(--ink-3);
	}
	.dock-close {
		display: grid;
		place-items: center;
		width: 36px;
		height: 36px;
		padding: 0;
		border: 0;
		border-radius: 50%;
		background: none;
		color: var(--ink-3);
	}
	.dock-close:hover {
		background: var(--surface);
		color: var(--ink);
	}
	.dets {
		list-style: none;
		margin: 0;
		padding: 4px;
		display: flex;
		flex-direction: column;
		/* (However many detections the visit has, the bar stays a bar: the list scrolls inside it.) */
		max-height: min(216px, 30vh);
		overflow-y: auto;
		border-radius: 12px;
		background: var(--surface);
	}
	.dets li {
		display: flex;
		align-items: center;
		flex-wrap: wrap;
		gap: 6px 14px;
		padding: 6px 10px;
		border-radius: 9px;
		font-size: 13.5px;
	}
	.dets li.on {
		background: var(--moss-soft);
	}
	.d-time {
		min-width: 92px;
		font-size: 13px;
		color: var(--ink-2);
	}
	.d-conf {
		flex: 1 1 130px;
	}
	.d-chip {
		font-size: 12px;
	}
	.d-btn {
		display: inline-flex;
		align-items: center;
		gap: 5px;
		height: 30px;
		padding: 0 11px;
		border: 1px solid var(--line-2);
		border-radius: 999px;
		background: var(--surface);
		font-size: 12.5px;
		font-weight: 600;
		color: var(--ink);
	}
	.d-btn:hover {
		background: var(--sunken);
	}
	.d-btn[aria-pressed='true'] {
		border-color: var(--moss);
		color: var(--moss-ink);
	}
	.d-quiet,
	.dets-note {
		font-size: 12.5px;
		color: var(--ink-3);
	}
	.d-open {
		display: inline-flex;
		align-items: center;
		gap: 4px;
		font-size: 12.5px;
		font-weight: 600;
	}

	/* A bird a link asked for (the bird's own page does): its name stands out, until a visit is picked. */
	.lane.asked .lane-name {
		font-weight: 650;
		text-decoration: underline;
		text-decoration-color: var(--gold);
		text-decoration-thickness: 2px;
		text-underline-offset: 4px;
	}

	/* ---- lower, and quieter: the rest of the day ---- */
	.aside-note {
		margin: 14px 0 0;
		padding: 0 4px;
		font-size: 13.5px;
		color: var(--ink-2);
	}
	.aside-note .link {
		margin-left: 4px;
		white-space: nowrap;
	}
	.day-more {
		display: flex;
		flex-wrap: wrap;
		gap: 8px 28px;
		margin-top: 16px;
		padding: 0 4px;
	}
	.sounds-card {
		padding: 6px 22px;
	}
	.sounds ul {
		list-style: none;
		margin: 0;
		padding: 0;
		display: flex;
		flex-direction: column;
	}
	.sounds li,
	.sounds-head {
		display: grid;
		grid-template-columns: minmax(120px, 0.9fr) minmax(70px, 0.45fr) minmax(130px, 0.8fr) minmax(260px, 2.4fr);
		align-items: center;
		gap: 14px;
		padding: 11px 0;
		border-top: 1px solid var(--line);
		font-size: 14.5px;
	}
	.sounds-head {
		padding: 10px 0 8px;
		border-top: 0;
		font-size: 12.5px;
		font-weight: 600;
		color: var(--ink-3);
		white-space: nowrap;
	}
	/* The hours of the day over the small charts: each stands where its hour does. */
	.s-scale {
		position: relative;
		height: 16px;
		font-weight: 500;
	}
	.s-scale span {
		position: absolute;
		transform: translateX(-50%);
	}
	.s-scale span:first-child {
		transform: none;
	}
	.s-scale span:last-child {
		transform: translateX(-100%);
	}
	.s-name {
		font-weight: 600;
	}
	/* The hour that was pressed, under its line: what was recorded then, to listen to. */
	.s-heard {
		grid-column: 1 / -1;
		display: grid;
		gap: 8px;
		margin: 2px 0 4px;
		padding: 12px 14px 14px;
		border-radius: 14px;
		background: var(--sunken);
	}
	.s-heard-head {
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: 12px;
		font-size: 14.5px;
	}
	.s-step {
		display: inline-flex;
		flex: none;
		align-items: center;
		gap: 2px;
	}
	.s-step .btn[aria-disabled='true'] {
		opacity: 0.4;
		cursor: default;
	}
	.s-note {
		max-width: 70ch;
		color: var(--ink-2);
		font-size: 13.5px;
		line-height: 1.45;
	}
	.sounds .s-list {
		display: grid;
		gap: 6px;
		margin: 0;
		padding: 0;
		list-style: none;
	}
	.sounds .s-list li {
		display: flex;
		align-items: center;
		gap: 12px;
		padding: 0;
		border: 0;
		font-size: 14px;
	}
	.s-score {
		color: var(--ink-2);
		font-size: 13.5px;
	}
	.s-times,
	.s-when {
		color: var(--ink-2);
		font-size: 13.5px;
	}
	.s-hours {
		display: block;
		min-width: 0;
		/* Not birds: the bars are drawn in a quieter colour than the birds' own. */
		--moss: var(--ink-3);
	}
	.s-hours :global(.hours) {
		display: flex;
	}
	/* Where the charts are narrow, every other hour gives up its place in the scale. */
	@media (max-width: 1360px) {
		.s-scale .minor {
			display: none;
		}
	}

	/* A smaller laptop: seven days still fit across, each with less to spare beside "Today". */
	@media (min-width: 901px) and (max-width: 1360px) {
		.week {
			gap: 8px;
		}
		.wd {
			gap: 2px 8px;
			padding: 9px 8px 9px 11px;
		}
		.wd-note {
			font-size: 12px;
			letter-spacing: -0.01em;
		}
	}
	@media (max-width: 1180px) {
		.dock-row {
			flex-wrap: wrap;
		}
	}
	@media (max-width: 1023px) {
		/* The tab bar is along the foot of the window, and the player's strip above it. */
		.dock {
			bottom: calc(82px + env(safe-area-inset-bottom) + var(--player-room));
		}
	}
	@media (max-width: 900px) {
		.story {
			grid-template-columns: minmax(0, 1fr);
			padding: 18px;
		}
		.reel {
			min-width: 0;
		}
		/* The week no longer fits across: it scrolls sideways, a day at a time. */
		.week {
			grid-template-columns: repeat(7, 152px);
			overflow-x: auto;
			overflow-y: hidden;
			scroll-snap-type: x proximity;
			scrollbar-width: none;
			margin-inline: -16px;
			padding-inline: 16px;
			scroll-padding-inline: 16px;
		}
		.wd {
			scroll-snap-align: start;
		}
	}
	@media (max-width: 760px) {
		.top {
			padding-bottom: 14px;
		}
		.top .page-tools {
			width: 100%;
			flex-wrap: nowrap;
			gap: 8px;
		}
		.pick {
			flex: 1 1 auto;
			min-width: 0;
		}
		.date-btn {
			width: 100%;
			padding: 0 12px;
		}
		.date-long {
			display: none;
		}
		.date-short {
			display: inline;
		}
		.top .btn-quiet {
			padding: 0 14px;
		}
		.tl-tools {
			padding: 0 16px 12px;
		}
		.legend {
			margin-left: 0;
		}
		.tl-scroll {
			--label: 150px;
			--edge: 16px;
		}
		.lane-label :global(.plate) {
			display: none;
		}
		.dock,
		.dock-empty {
			margin-inline: 10px;
		}
		/* On a phone the bar is three short rows: the bird with its play button; how sure, and the way
		   to the detection; the visit's detections, and the answer. (The second and third rows each
		   hold two things at their two ends.) */
		.dock-row {
			display: grid;
			grid-template-columns: auto minmax(0, 1fr) auto auto;
			gap: 6px 10px;
		}
		.dock-art :global(.plate) {
			width: 40px !important;
			height: 40px !important;
		}
		.dock h3 {
			font-size: 17px;
		}
		.dock-meta {
			white-space: nowrap;
			overflow: hidden;
			text-overflow: ellipsis;
		}
		.dock-art {
			grid-area: 1 / 1;
		}
		.dock-text {
			grid-area: 1 / 2;
		}
		.dock-play,
		.dock-none {
			grid-area: 1 / 3;
		}
		.dock-close {
			grid-area: 1 / 4;
		}
		.dock-none {
			max-width: 84px;
			text-align: right;
		}
		.dock-sure,
		.dock-open {
			grid-row: 2;
			grid-column: 1 / -1;
		}
		.more-btn,
		.dock-said {
			grid-row: 3;
			grid-column: 1 / -1;
		}
		.dock-sure,
		.more-btn {
			justify-self: start;
		}
		.dock-open,
		.dock-said {
			justify-self: end;
		}
		.dock-open {
			min-height: 32px;
		}
		/* (The button still says whose detections to whoever hears it read out.) */
		.more-whose {
			position: absolute;
			width: 1px;
			height: 1px;
			overflow: hidden;
			clip-path: inset(50%);
			white-space: nowrap;
		}
		.sounds-card {
			padding: 4px 16px;
		}
		.sounds li {
			grid-template-columns: minmax(0, 1fr) auto;
			gap: 4px 12px;
		}
		.s-hours {
			grid-column: 1 / -1;
		}
		/* A phone's lines have no columns to head: only the hours stay, over the small charts. */
		.sounds-head {
			display: block;
			padding: 10px 0 4px;
		}
		.sounds-head > span:not(.s-scale) {
			display: none;
		}
		.s-scale {
			display: block;
		}
	}
</style>
