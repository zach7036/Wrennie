<script lang="ts">
	/**
	 * Display mode: the station on a wall, for a television or a tablet across the room. Large type,
	 * no menus, and it looks after itself: the bird last heard stands large over its own photo, with
	 * the day's birds in a band along the foot; a bird comes to the front the moment it is heard; and
	 * the screen is kept awake. Opened with a share link, it needs no signing in on the television.
	 *
	 * Two more views take turns with the bird last heard, and each says something that one doesn't
	 * (there used to be a list of the day's birds and a wall of their pictures: the same birds as the
	 * first view, laid out twice more, its owner found):
	 *  - The day so far: when the birds were heard, from midnight to midnight, with the dark hours
	 *    shaded and a line at now; and the birds heard most, each with how often.
	 *  - Worth knowing: what stands out about the day, in a sentence each. A bird new to the yard,
	 *    one back after weeks away, a regular gone quiet; then the first song, the night's calls,
	 *    the busiest hour and how yesterday went, as far as there is room.
	 */
	import { onMount, untrack } from 'svelte';
	import BirdArt from '$components/BirdArt.svelte';
	import Icon from '$components/Icon.svelte';
	import LiveSpectrogram from '$components/LiveSpectrogram.svelte';
	import Meter from '$components/Meter.svelte';
	import Wordmark from '$components/Wordmark.svelte';
	import { api, type NowSummary, type Story } from '$lib/api';
	import { auth } from '$lib/auth.svelte';
	import { connectivity } from '$lib/connectivity.svelte';
	import { ago, hourLabel, localMinutes, number, plural, time, weekdayDate } from '$lib/format';
	import { listen, TAPE_SECONDS } from '$lib/listen.svelte';
	import { live } from '$lib/live.svelte';
	import { photos } from '$lib/photos.svelte';
	import { prefs } from '$lib/prefs.svelte';
	import { station } from '$lib/station.svelte';
	import { tips } from '$lib/tip';
	import { degrees, tempUnit, weatherWord } from '$lib/weather';
	import type { IconName } from '$components/Icon.svelte';

	type Scene = 'heard' | 'day' | 'notes';
	const TURN_MS = 20_000; // how long each scene stays
	const FRONT_MS = 45_000; // how long a bird just heard keeps the front
	const NOW_MS = 60_000; // a bird whose last call was this lately is "singing now"
	const THEMES = [
		{ mode: 'auto', label: 'As this device is set', icon: 'auto' },
		{ mode: 'light', label: 'Light', icon: 'sun' },
		{ mode: 'dark', label: 'Dark', icon: 'moon' }
	] as const;

	let now = $state<NowSummary | null>(null);
	let scene = $state<Scene>('heard');
	let clock = $state(Date.now());
	let heldUntil = 0;
	let controls = $state(false);
	let full = $state(false);
	let awake = $state<'lock' | 'picture' | 'no'>('no');
	let root = $state<HTMLElement | null>(null);
	let bandHeight = $state(130);

	// Everything is sized from the screen, so it reads the same on a phone stood on a shelf and on
	// a television; a screen stood on end stacks what a wide one sets side by side.
	let wide = $state(1280);
	let tall = $state(720);
	const upright = $derived(wide < tall);
	// How many of the birds heard most, and how many things worth knowing, the screen has room for.
	const leaderFit = $derived(upright ? (tall < 950 ? 4 : 5) : tall < 640 ? 4 : tall < 820 ? 5 : 6);
	const noteFit = $derived(upright ? (tall < 950 ? 2 : 3) : 3);

	const tz = $derived(station.tz);
	const hero = $derived(now?.hero ?? null);
	const birds = $derived(now?.species ?? []);
	const weather = $derived(station.info?.weather ?? null);
	const today = $derived(!!hero && hero.local_date === now?.local_date);
	const singing = $derived(!!hero && clock - hero.end_utc_ms < NOW_MS);
	const heardLine = $derived.by(() => {
		if (!hero) return '';
		const at = time(hero.start_utc_ms, tz);
		if (singing) return 'Singing now';
		if (today) return `Heard ${ago(Math.max(0, Math.round((clock - hero.end_utc_ms) / 1000)))} · ${at}`;
		return `Last heard ${weekdayDate(hero.start_utc_ms, tz)} · ${at}`;
	});
	/** "9th": the bird's visit under way is that many today. */
	function nth(n: number): string {
		const tens = n % 100;
		return `${number(n)}${tens >= 11 && tens <= 13 ? 'th' : (['th', 'st', 'nd', 'rd'][n % 10] ?? 'th')}`;
	}
	const visitLine = $derived.by(() => {
		if (!hero) return '';
		if (!today) return plural(hero.day_visits, 'visit') + ' that day';
		return hero.visits_today > 0 ? `its ${nth(hero.visits_today)} visit today` : '';
	});
	const dayLine = $derived.by(() => {
		const day = weekdayDate(clock, tz);
		if (!weather || weather.temp_c === null) return day;
		const sky = weatherWord(weather.condition_code).toLowerCase();
		return `${day} · ${degrees(weather.temp_c)}${tempUnit()}${sky ? ` and ${sky}` : ''}`;
	});
	const newToday = $derived(birds.filter((b) => b.badge === 'new').length);
	// The photo of the bird last heard, far out of focus, colours the whole screen.
	const backdrop = $derived.by(() => {
		const photo = hero ? photos.get(hero.sci_name) : undefined;
		return photo ? photos.url(photo, 'large') : null;
	});

	// -- the day so far: when the birds were heard, a half hour to a bar, and the birds heard most ------
	const dayBars = $derived.by(() => {
		const d = now?.day;
		if (!d) return [];
		const out: { from: number; n: number }[] = [];
		for (let i = 0; i < d.counts.length; i += 2) out.push({ from: d.start_utc_ms + i * d.bin_ms, n: (d.counts[i] ?? 0) + (d.counts[i + 1] ?? 0) });
		return out;
	});
	const dayPeak = $derived(Math.max(1, ...dayBars.map((b) => b.n)));
	/** Where a moment falls across the day, 0 to 100 (null outside it). */
	function across(ms: number | null | undefined): number | null {
		const d = now?.day;
		if (!d || ms === null || ms === undefined || ms < d.start_utc_ms || ms > d.end_utc_ms) return null;
		return ((ms - d.start_utc_ms) / (d.end_utc_ms - d.start_utc_ms)) * 100;
	}
	const sunUp = $derived(across(now?.day?.sun?.sunrise_utc_ms));
	const sunDown = $derived(across(now?.day?.sun?.sunset_utc_ms));
	const nowAt = $derived(across(clock));
	const sunLine = $derived.by(() => {
		const sun = now?.day?.sun;
		if (!sun?.sunrise_utc_ms || !sun.sunset_utc_ms) return '';
		return `Sunrise ${time(sun.sunrise_utc_ms, tz)} · sunset ${time(sun.sunset_utc_ms, tz)} · shaded while the sun is down`;
	});
	const leaders = $derived([...birds].sort((a, b) => b.events - a.events || b.last_utc_ms - a.last_utc_ms).slice(0, leaderFit));
	const leaderPeak = $derived(Math.max(1, ...leaders.map((b) => b.events)));

	// -- worth knowing: what stands out about the day, the most notable first ---------------------------
	interface Note {
		key: string;
		kicker: string;
		title: string;
		body: string;
		/** The bird it is about, for its photo; an icon stands for the others. */
		sci: string | null;
		icon: IconName;
	}
	const KICKER: Record<Story['kind'], string> = {
		first_ever: 'New to your yard',
		back_after: 'Back again',
		rare: 'Rare here',
		unusual_here: 'Unusual here',
		missing: 'Gone quiet',
		busy: 'A busy day',
		quiet: 'A quiet day'
	};
	const NIGHT_ENDS = 300; // 5 AM, in minutes: as the station counts a night
	// (Its own value, so that the cards aren't worked out again with every second of the clock.)
	const stillNight = $derived(localMinutes(clock, tz) < NIGHT_ENDS);
	const named = (names: string[]) => (names.length > 1 ? `${names.slice(0, -1).join(', ')} and ${names[names.length - 1]}` : (names[0] ?? ''));
	const notes = $derived.by(() => {
		if (!now) return [];
		const out: Note[] = (now.stories ?? []).map((s) => ({ key: `${s.kind}:${s.sci_name ?? s.title}`, kicker: KICKER[s.kind] ?? 'Today', title: s.title, body: s.body, sci: s.sci_name, icon: 'sparkle' }));
		// (A voice in the small hours is the night's, told below: the day's first song comes with the day.)
		const first = now.today.first_song;
		if (first && localMinutes(first.utc_ms, tz) >= NIGHT_ENDS) {
			const rise = now.day?.sun?.sunrise_utc_ms ?? null;
			const early = rise && first.utc_ms < rise ? Math.round((rise - first.utc_ms) / 60000) : 0;
			out.push({
				key: 'first-song',
				kicker: 'First song of the day',
				title: first.common_name,
				body: `Singing at ${time(first.utc_ms, tz)}${early > 0 && early < 120 ? `, ${plural(early, 'minute')} before sunrise` : ''}.`,
				sci: first.sci_name,
				icon: 'sunrise'
			});
		}
		if (now.night?.calls) {
			const who = now.night.species.slice(0, 3);
			const top = birds.find((b) => b.species_id === who[0]?.species_id);
			out.push({
				key: 'night',
				kicker: stillNight ? 'Tonight so far' : 'While you slept',
				title: `${plural(now.night.calls, 'call')} in the night`,
				body: `Between ${hourLabel(21)} and ${hourLabel(5)}${who.length ? `: ${named(who.map((w) => w.common_name))}` : ''}.`,
				sci: top?.sci_name ?? null,
				icon: 'moon'
			});
		}
		const hour = now.today.busiest_hour;
		if (hour !== null && hour !== undefined) {
			const heard = birds.filter((b) => b.hours[hour] > 0).length;
			out.push({
				key: 'busiest',
				kicker: 'Busiest hour so far',
				title: `${hourLabel(hour)} to ${hourLabel(hour + 1)}`,
				body: `${plural(heard, 'bird')} ${heard === 1 ? 'was' : 'were'} heard in it.`,
				sci: null,
				icon: 'sun'
			});
		}
		const y = now.yesterday;
		if (y?.species) {
			out.push({
				key: 'yesterday',
				kicker: 'Yesterday',
				title: `${plural(y.species, 'bird')} in the day`,
				body: `${plural(y.events, 'detection')}${y.top ? `. Most visits: ${y.top.common_name}` : ''}.`,
				sci: null,
				icon: 'calendar'
			});
		}
		return out.slice(0, noteFit);
	});

	// Only scenes with something to show take a turn.
	const scenes = $derived<Scene[]>(['heard', ...(dayBars.length && now?.today.events ? (['day'] as const) : []), ...(notes.length ? (['notes'] as const) : [])]);

	// The microphone's picture joins the band while its sound plays here. It is only drawn then: a
	// display left up all day would otherwise have the station send it sound nobody hears.
	let tape = $state<LiveSpectrogram | null>(null);
	const taped = $derived(listen.playing);
	$effect(() => {
		const drawn = tape;
		if (!taped || !drawn) return;
		return untrack(() =>
			listen.watch(
				(samples, rate) => drawn.push(samples, rate),
				() => drawn.reset()
			)
		);
	});
	/** Its picture was emptied (another size, or other colours): drawn again from what is kept. */
	function redrawTape() {
		tape?.reset();
		listen.replay((samples, rate) => tape?.push(samples, rate));
	}

	// The band along the foot: how large a bird's face is, the room its name has, and how many fit
	// beside the day's count (and the microphone's picture, while there is one).
	const face = $derived(Math.round(Math.max(48, Math.min(96, (upright ? tall : wide) * 0.04))));
	const faceBox = $derived(Math.round(face * 1.8));
	const faceGap = $derived(Math.round(face * 0.2));
	const faceFit = $derived.by(() => {
		const inside = wide * 0.916;
		const room = upright ? inside : inside - face * 3.8 - wide * 0.024 - (taped ? wide * 0.264 : 0);
		return Math.max(0, Math.floor((room + faceGap) / (faceBox + faceGap)));
	});
	// The bird that stands large isn't repeated among the faces under it.
	const faces = $derived(birds.filter((b) => b.species_id !== hero?.species_id).slice(0, faceFit));

	// The time shown is the station's: a television's own clock can be minutes out, and a bird heard a
	// quarter of an hour ago was then "Singing now". (An answer kept from before says an old time.)
	let ahead = 0;
	const tell = () => (clock = Date.now() + ahead);
	const load = () =>
		api.now().then(
			(v) => {
				now = v;
				if (!connectivity.down) ahead = v.generated_utc_ms - Date.now();
				tell();
			},
			() => {}
		);

	onMount(() => {
		load();
		const refresh = setInterval(load, 60_000);
		const tick = setInterval(tell, 1000);
		const turn = setInterval(() => {
			if (Date.now() < heldUntil) return;
			scene = scenes[(scenes.indexOf(scene) + 1) % scenes.length] ?? 'heard';
		}, TURN_MS);
		// A bird just heard comes to the front, and stays a while.
		// (Fetched once for all that come in together: a display that wakes is told of every one it missed.)
		let pending: ReturnType<typeof setTimeout> | null = null;
		const off = live.subscribe(() => {
			heldUntil = Date.now() + FRONT_MS;
			scene = 'heard';
			pending ??= setTimeout(() => {
				pending = null;
				void load();
			}, 1000);
		});

		// Keep the screen awake: the browser's own way where it is offered (it needs HTTPS), and
		// otherwise a silent moving picture, which most browsers won't sleep through either.
		let lock: { release: () => Promise<void> } | null = null;
		let picture: { stop: () => void } | null = null;
		const stayAwake = async () => {
			try {
				const wakeLock = (navigator as Navigator & { wakeLock?: { request: (kind: 'screen') => Promise<{ release: () => Promise<void> }> } }).wakeLock;
				if (wakeLock) {
					lock = await wakeLock.request('screen');
					awake = 'lock';
					return;
				}
			} catch {
				/* not allowed here: the silent picture instead */
			}
			picture ??= silentPicture();
			awake = picture ? 'picture' : 'no';
		};
		const onVisible = () => {
			if (document.visibilityState === 'visible') void stayAwake();
		};
		void stayAwake();
		document.addEventListener('visibilitychange', onVisible);

		const onFull = () => (full = !!document.fullscreenElement);
		document.addEventListener('fullscreenchange', onFull);
		return () => {
			clearInterval(refresh);
			clearInterval(tick);
			clearInterval(turn);
			off();
			document.removeEventListener('visibilitychange', onVisible);
			document.removeEventListener('fullscreenchange', onFull);
			void lock?.release().catch(() => {});
			picture?.stop();
		};
	});

	/** A tiny picture that keeps changing, played without sound: a screen showing one stays on. */
	function silentPicture(): { stop: () => void } | null {
		try {
			const canvas = document.createElement('canvas');
			canvas.width = canvas.height = 2;
			const ink = canvas.getContext('2d');
			const video = document.createElement('video');
			if (!ink || !('captureStream' in canvas)) return null;
			let on = false;
			const draw = setInterval(() => {
				on = !on;
				ink.fillStyle = on ? '#000' : '#010101';
				ink.fillRect(0, 0, 2, 2);
			}, 1000);
			video.muted = true;
			video.playsInline = true;
			video.setAttribute('aria-hidden', 'true');
			video.style.cssText = 'position:fixed;width:1px;height:1px;opacity:0;pointer-events:none';
			video.srcObject = (canvas as HTMLCanvasElement & { captureStream: (fps: number) => MediaStream }).captureStream(1);
			document.body.append(video);
			void video.play().catch(() => {});
			return {
				stop: () => {
					clearInterval(draw);
					video.pause();
					video.srcObject = null;
					video.remove();
				}
			};
		} catch {
			return null;
		}
	}

	// The buttons show when the screen is touched or the pointer moves, and go again by themselves:
	// three and a half seconds after the last movement (six felt long).
	const CONTROLS_MS = 3500;
	let hide: ReturnType<typeof setTimeout> | null = null;
	function wake() {
		controls = true;
		if (hide) clearTimeout(hide);
		hide = setTimeout(() => (controls = false), CONTROLS_MS);
	}

	async function toggleFull() {
		try {
			if (document.fullscreenElement) await document.exitFullscreen();
			else await document.documentElement.requestFullscreen(); // (the whole page: what a bar says when pointed at stands outside the display's own box)
		} catch {
			/* this browser keeps its own bars: the display still fills the window */
		}
	}

	const sceneName: Record<Scene, string> = { heard: 'The bird last heard', day: 'The day so far', notes: 'Worth knowing' };

	/** Turn to a scene by hand (a remote's arrows, or a tap on its dot): it stays a while. */
	function show(next: Scene) {
		scene = next;
		heldUntil = Date.now() + FRONT_MS;
	}
	function onKey(e: KeyboardEvent) {
		wake();
		if (e.key !== 'ArrowRight' && e.key !== 'ArrowLeft') return;
		const step = e.key === 'ArrowRight' ? 1 : scenes.length - 1;
		show(scenes[(Math.max(0, scenes.indexOf(scene)) + step) % scenes.length]);
	}
</script>

<svelte:head><title>{station.info?.name ? `${station.info.name} · ` : ''}Display · Wrennie</title></svelte:head>
<svelte:window bind:innerWidth={wide} bind:innerHeight={tall} onpointermove={wake} onpointerdown={wake} onkeydown={onKey} />

<div class="display" class:upright bind:this={root} style:--face="{face}px" style:--face-box="{faceBox}px" style:--face-gap="{faceGap}px">
	{#if backdrop}
		{#key backdrop}<img class="glow" src={backdrop} alt="" />{/key}
	{/if}
	<div class="wash"></div>

	<header>
		<span class="brand">
			<Wordmark height={Math.round(Math.max(28, Math.min(64, wide * 0.026)))} label="Wrennie" />
			<span class="where">{station.info?.name ?? ''}</span>
		</span>
		<span class="right">
			<span class="clock mono">{time(clock, tz)}</span>
			<span class="day">{dayLine}</span>
		</span>
	</header>

	<main aria-live="polite">
		{#if !now}
			<p class="quiet">Opening the station…</p>
		{:else if !hero}
			<div class="nothing">
				<h1>Listening</h1>
				<p class="quiet">Nothing has been heard yet. The first bird appears here the moment it is.</p>
			</div>
		{:else if scene === 'heard'}
			<section class="heard" aria-label={sceneName.heard}>
				<div class="art"><BirdArt sci={hero.sci_name} w={500} h={390} radius={28} fluid /></div>
				<div class="words">
					<span class="when" class:live={singing}>{#if singing}<span class="pulse"></span>{/if}{heardLine}</span>
					<h1>{hero.common_name}</h1>
					<p class="sci">{hero.sci_name}</p>
					<p class="sure">
						<span class="bars" style:zoom={Math.max(1.2, Math.min(2.6, wide / 900))}><Meter conf={hero.max_conf} /></span>
						<span>{hero.confidence_word}{visitLine ? ` · ${visitLine}` : ''}</span>
					</p>
				</div>
			</section>
		{:else if scene === 'day'}
			<section class="dayso" aria-label={sceneName.day}>
				<div class="when-heard">
					<h2>The day so far <span class="quiet">· {plural(now.today.events, 'detection')}</span></h2>
					<div class="chart">
						<!-- (Read aloud, the day is its figures; the bars are for the eye.) -->
						<div class="plot" use:tips aria-hidden="true">
							{#if sunUp !== null}<span class="dark" style:left="0" style:width="{sunUp}%"></span>{/if}
							{#if sunDown !== null}<span class="dark" style:left="{sunDown}%" style:right="0"></span>{/if}
							<div class="day-bars">
								{#each dayBars as b (b.from)}
									<span class="bar" data-tip={b.n ? `${plural(b.n, 'detection')}\n${time(b.from, tz)} to ${time(b.from + 1_800_000, tz)}` : undefined}>
										<i style:height="{b.n ? Math.max(4, (b.n / dayPeak) * 100) : 0}%"></i>
									</span>
								{/each}
							</div>
							{#if nowAt !== null}<span class="now-line" style:left="{nowAt}%"><b>Now</b></span>{/if}
						</div>
						<div class="axis" aria-hidden="true">
							{#each [0, 6, 12, 18, 24] as h (h)}<span class:first={h === 0} class:end={h === 24} style:left="{(h / 24) * 100}%">{hourLabel(h)}</span>{/each}
						</div>
					</div>
					{#if sunLine}<p class="sun-line"><Icon name="sunrise" size={Math.round(Math.max(16, face * 0.34))} />{sunLine}</p>{/if}
				</div>
				<div class="leaders">
					<h3>Heard most today</h3>
					<ol>
						{#each leaders as b (b.species_id)}
							<li>
								<BirdArt sci={b.sci_name} size={Math.round(face * 1.05)} radius={Math.round(face * 0.26)} />
								<span class="who">
									<span class="n bird-name">{b.common_name}</span>
									<span class="track" aria-hidden="true"><i style:width="{Math.max(2, (b.events / leaderPeak) * 100)}%"></i></span>
								</span>
								<span class="count"><b>{number(b.events)}</b><span class="visually-hidden"> {b.events === 1 ? 'detection' : 'detections'}</span></span>
							</li>
						{/each}
					</ol>
				</div>
			</section>
		{:else}
			<section class="notes" aria-label={sceneName.notes}>
				<h2>Worth knowing <span class="quiet">· today</span></h2>
				<ul style:--cols={notes.length}>
					{#each notes as n (n.key)}
						<li>
							<span class="note-art">
								{#if n.sci}
									<BirdArt sci={n.sci} size={Math.round(face * 1.5)} radius={Math.round(face * 0.36)} />
								{:else}
									<span class="note-icon" style:width="{Math.round(face * 1.5)}px" style:height="{Math.round(face * 1.5)}px" style:border-radius="{Math.round(face * 0.36)}px">
										<Icon name={n.icon} size={Math.round(face * 0.7)} />
									</span>
								{/if}
							</span>
							<span class="note-text">
								<span class="kicker">{n.kicker}</span>
								<h3>{n.title}</h3>
								<p>{n.body}</p>
							</span>
						</li>
					{/each}
				</ul>
			</section>
		{/if}
	</main>

	<div class="turns">
		<span class="dots" role="group" aria-label="What is shown">
			{#each scenes as s (s)}
				<button type="button" class:on={s === scene} aria-pressed={s === scene} aria-label={sceneName[s]} onclick={() => show(s)}><span></span></button>
			{/each}
		</span>
	</div>

	<!-- The day so far, along the foot. Beside the bird last heard it shows the day's other birds;
	     when another view has the screen, it keeps the bird last heard in sight instead. -->
	<footer class="band" bind:clientHeight={bandHeight}>
		{#if now}
			<p class="total">
				{#if now.today.species}
					<b>{plural(now.today.species, 'species', 'species')}</b>
					<span>so far today{newToday ? ` · ${number(newToday)} new` : ''}</span>
				{:else}
					<b>No birds yet</b>
					<span>today</span>
				{/if}
			</p>
			{#if hero && scene !== 'heard'}
				<div class="latest">
					<BirdArt sci={hero.sci_name} size={face} radius={face / 2} />
					<span class="t"><span class="bird-name">{hero.common_name}</span><span class="q">{heardLine}</span></span>
				</div>
			{:else}
				<ul class="faces">
					{#each faces as b (b.species_id)}
						<li><BirdArt sci={b.sci_name} size={face} radius={face / 2} /><span class="bird-name">{b.common_name}</span></li>
					{/each}
				</ul>
			{/if}
		{/if}
		{#if taped}
			<div class="wave" aria-hidden="true">
				<LiveSpectrogram bind:this={tape} onemptied={redrawTape} height={Math.round(face * 1.15)} seconds={TAPE_SECONDS} scale={false} />
			</div>
		{/if}
	</footer>

	<div class="controls" class:shown={controls} inert={!controls} style:bottom="{bandHeight + 52}px">
		<div class="buttons">
		<div class="theme" role="group" aria-label="Appearance">
			{#each THEMES as m (m.mode)}
				<button type="button" class:on={prefs.theme === m.mode} aria-pressed={prefs.theme === m.mode} onclick={() => prefs.choose('theme', m.mode)} title={m.label}>
					<Icon name={m.icon} size={18} /><span class="visually-hidden">{m.label}</span>
				</button>
			{/each}
		</div>
		<!-- The microphone's sound, here as on every page (it carries on from the page before). -->
		{#if auth.canListen && listen.offered}
			<button class="btn btn-line" type="button" onclick={() => listen.toggle()} title={listen.playing ? 'Stops the sound on this device. The station itself keeps listening and recording.' : 'Hear the microphone live'}>
				<Icon name={listen.playing ? 'stop' : 'headphones'} size={16} />{listen.playing ? 'Stop listening' : 'Listen live'}
			</button>
		{/if}
		<button class="btn btn-line" type="button" onclick={toggleFull}>{full ? 'Leave full screen' : 'Full screen'}</button>
		<a class="btn btn-ink" href="/">Leave the display</a>
		</div>
		<span class="awake">
			{awake === 'no' ? 'If the screen goes dark by itself, turn off its sleep timer in the device’s settings.' : 'The screen is kept awake while this is showing.'}
		</span>
	</div>
</div>

<style>
	.display {
		/* How much of the page's own colour lies over the out-of-focus photo, at the top and at the foot. */
		--wash-top: 76%;
		--wash-foot: 90%;
		--edge: 4.2vw;
		position: fixed;
		inset: 0;
		display: grid;
		grid-template-rows: auto minmax(0, 1fr) auto auto;
		background: var(--paper);
		color: var(--ink);
		overflow: hidden;
	}
	/* In the dark the photo's colours come through more, as on a television at night. */
	:global(:root[data-theme='dark']) .display {
		--wash-top: 55%;
		--wash-foot: 82%;
	}
	@media (prefers-color-scheme: dark) {
		:global(:root:not([data-theme='light'])) .display {
			--wash-top: 55%;
			--wash-foot: 82%;
		}
	}
	.glow {
		position: absolute;
		inset: -80px;
		width: calc(100% + 160px);
		height: calc(100% + 160px);
		max-width: none;
		object-fit: cover;
		filter: blur(60px) saturate(1.2);
		opacity: 0.75;
		animation: fade 1.2s ease both;
	}
	.wash {
		position: absolute;
		inset: 0;
		background: linear-gradient(180deg, color-mix(in srgb, var(--paper) var(--wash-top), transparent), color-mix(in srgb, var(--paper) var(--wash-foot), transparent));
	}
	@keyframes fade {
		from {
			opacity: 0;
		}
	}
	header,
	main,
	.turns,
	.band,
	.controls {
		position: relative;
	}

	header {
		display: flex;
		align-items: flex-start;
		justify-content: space-between;
		gap: 3vw;
		padding: 4.4vh var(--edge) 0;
	}
	.brand {
		display: flex;
		align-items: center;
		gap: 1.3vw;
		min-width: 0;
	}
	.where {
		padding-left: 1.3vw;
		border-left: 1px solid var(--line-2);
		font-size: clamp(14px, 1.35vw, 28px);
		font-weight: 500;
		color: var(--ink-2);
		white-space: nowrap;
		overflow: hidden;
		text-overflow: ellipsis;
	}
	.where:empty {
		display: none;
	}
	.right {
		display: flex;
		flex-direction: column;
		align-items: flex-end;
		gap: 0.6vh;
		flex-shrink: 0;
		text-align: right;
	}
	.clock {
		font-size: clamp(34px, 4.3vw, 92px);
		font-weight: 500;
		line-height: 1;
		letter-spacing: -0.035em;
	}
	.day {
		font-size: clamp(13px, 1.27vw, 27px);
		color: var(--ink-2);
	}

	main {
		display: grid;
		min-height: 0;
		align-items: center;
		padding: 2vh var(--edge);
		container-type: size;
	}
	.quiet {
		color: var(--ink-3);
	}
	.nothing h1,
	.heard h1 {
		font-size: clamp(40px, min(6.9vw, 15vh), 150px);
		line-height: 0.98;
		letter-spacing: -0.025em;
		text-wrap: balance;
	}
	.nothing p {
		margin-top: 2vh;
		font-size: clamp(18px, 2.2vw, 34px);
	}
	.heard {
		display: grid;
		grid-template-columns: minmax(0, min(33vw, 62vh)) minmax(0, 1fr);
		gap: 4vw;
		align-items: center;
		animation: rise 0.6s ease both;
	}
	.art {
		border-radius: 28px;
		box-shadow: var(--shadow-lg);
	}
	.words {
		display: flex;
		flex-direction: column;
		align-items: flex-start;
		min-width: 0;
	}
	/* When it was heard: a quiet pill, with the green light while the bird is singing. */
	.when {
		display: inline-flex;
		align-items: center;
		gap: 0.7em;
		padding: 0.42em 1em;
		border-radius: 999px;
		background: color-mix(in srgb, var(--ink) 10%, transparent);
		font-size: clamp(14px, 1.13vw, 24px);
		font-weight: 600;
		color: var(--ink);
	}
	.when.live {
		padding-left: 0.8em;
	}
	/* A bird's name, in the face every bird's name is set in. */
	.heard h1 {
		margin: 0.2em 0 0.14em;
		font-family: var(--serif);
		font-weight: 500;
	}
	.sci {
		font-family: var(--serif);
		font-style: italic;
		font-size: clamp(17px, 2vw, 42px);
		color: var(--ink-2);
	}
	.sure {
		display: flex;
		align-items: center;
		gap: 0.7em;
		margin-top: 1.2em;
		font-size: clamp(15px, 1.47vw, 31px);
		color: var(--ink);
	}
	.sure .bars {
		display: inline-flex;
		flex: none;
	}

	/* A view's heading: what it is, and a figure beside it. */
	.dayso h2,
	.notes h2 {
		font-size: clamp(26px, 3.6vw, 76px);
		line-height: 1.05;
		letter-spacing: -0.02em;
	}
	.dayso h2 span,
	.notes h2 span {
		font-weight: 500;
	}

	/* The day so far: when the birds were heard, and the birds heard most beside it. */
	.dayso {
		display: grid;
		grid-template-columns: minmax(0, 1.6fr) minmax(0, 1fr);
		gap: 4.4vw;
		height: 52vh;
		height: 100cqh;
		min-height: 0;
		animation: rise 0.6s ease both;
	}
	.when-heard {
		display: flex;
		flex-direction: column;
		gap: 2.6vh;
		min-width: 0;
		min-height: 0;
	}
	.chart {
		flex: 1;
		display: flex;
		flex-direction: column;
		gap: 1vh;
		min-height: 0;
	}
	.plot {
		position: relative;
		flex: 1;
		min-height: 0;
		border-bottom: 2px solid var(--line-2);
	}
	/* The hours the sun is down. */
	.dark {
		position: absolute;
		top: 0;
		bottom: 0;
		background: color-mix(in srgb, var(--ink) 8%, transparent);
	}
	.dark:first-child {
		border-radius: 14px 0 0 0;
	}
	/* (A name of its own: "bars" is the little meter beside "Likely", which this once pulled out
	   of its line and onto the bird's photo.) */
	.day-bars {
		position: absolute;
		inset: 0;
		display: grid;
		grid-template-columns: repeat(48, minmax(0, 1fr));
		gap: 0 clamp(2px, 0.22vw, 6px);
	}
	/* (A bar answers from anywhere in its column, not only from its own height.) */
	.bar {
		display: flex;
		align-items: flex-end;
		min-width: 0;
	}
	.bar i {
		width: 100%;
		border-radius: 4px 4px 0 0;
		background: var(--moss);
	}
	.now-line {
		position: absolute;
		top: 0;
		bottom: 0;
		width: 0;
		border-left: 2px dashed color-mix(in srgb, var(--ink) 55%, transparent);
		pointer-events: none;
	}
	.now-line b {
		position: absolute;
		top: 0;
		left: 0;
		transform: translate(-50%, -115%);
		padding: 0.1em 0.6em;
		border-radius: 999px;
		background: var(--ink);
		color: var(--paper);
		font-size: clamp(11.5px, 0.95vw, 20px);
		font-weight: 600;
		white-space: nowrap;
	}
	.axis {
		position: relative;
		height: 1.5em;
		font-size: clamp(12.5px, 1.15vw, 24px);
		color: var(--ink-2);
	}
	.axis span {
		position: absolute;
		top: 0;
		transform: translateX(-50%);
		white-space: nowrap;
	}
	.axis span.first {
		transform: none;
	}
	.axis span.end {
		transform: translateX(-100%);
	}
	.sun-line {
		display: flex;
		align-items: center;
		gap: 0.6em;
		font-size: clamp(12.5px, 1.1vw, 23px);
		color: var(--ink-2);
	}
	.leaders {
		display: flex;
		flex-direction: column;
		justify-content: center;
		gap: 2.4vh;
		min-width: 0;
		min-height: 0;
	}
	.leaders h3 {
		font-size: clamp(17px, 1.75vw, 36px);
		font-weight: 600;
		color: var(--ink-2);
	}
	.leaders ol {
		list-style: none;
		margin: 0;
		padding: 0;
		display: flex;
		flex-direction: column;
		gap: 1.7vh;
	}
	.leaders li {
		display: grid;
		grid-template-columns: auto minmax(0, 1fr) auto;
		align-items: center;
		gap: 1.2vw;
	}
	.who {
		display: flex;
		flex-direction: column;
		gap: 0.5em;
		min-width: 0;
	}
	.n {
		font-size: clamp(16px, 1.6vw, 32px);
		line-height: 1.12;
		white-space: nowrap;
		overflow: hidden;
		text-overflow: ellipsis;
	}
	/* How often, against the bird heard most. */
	.track {
		height: clamp(6px, 0.9vh, 14px);
		border-radius: 999px;
		background: color-mix(in srgb, var(--ink) 10%, transparent);
		overflow: hidden;
	}
	.track i {
		display: block;
		height: 100%;
		border-radius: 999px;
		background: var(--moss);
	}
	.count b {
		font-size: clamp(18px, 2vw, 40px);
		font-weight: 650;
		letter-spacing: -0.02em;
		font-variant-numeric: tabular-nums;
	}
	.latest {
		display: flex;
		align-items: center;
		gap: 1.2vw;
		min-width: 0;
	}
	.t {
		display: flex;
		flex-direction: column;
		gap: 4px;
		min-width: 0;
	}
	.q {
		font-size: clamp(12.5px, 1.15vw, 22px);
		color: var(--ink-3);
	}

	/* Worth knowing: what stands out about the day, a card each. */
	.notes {
		display: flex;
		flex-direction: column;
		gap: 3.4vh;
		min-height: 0;
		animation: rise 0.6s ease both;
	}
	.notes ul {
		list-style: none;
		margin: 0;
		padding: 0;
		display: grid;
		grid-template-columns: repeat(var(--cols, 3), minmax(0, 1fr));
		gap: 2vw;
	}
	.notes li {
		display: flex;
		flex-direction: column;
		gap: 2vh;
		min-width: 0;
		max-width: 46vw;
		padding: 3vh 2vw;
		border: 1px solid var(--line);
		border-radius: 26px;
		background: color-mix(in srgb, var(--surface) 78%, transparent);
	}
	.note-art {
		display: grid;
		justify-items: start;
	}
	.note-icon {
		display: grid;
		place-items: center;
		background: var(--moss-soft);
		color: var(--moss-ink);
	}
	.note-text {
		display: flex;
		flex-direction: column;
		gap: 0.9vh;
		min-width: 0;
	}
	.kicker {
		font-size: clamp(12.5px, 1.1vw, 23px);
		font-weight: 650;
		color: var(--moss-ink);
	}
	.notes h3 {
		font-size: clamp(20px, 2.25vw, 46px);
		font-weight: 650;
		line-height: 1.12;
		letter-spacing: -0.02em;
		text-wrap: balance;
	}
	.notes p {
		font-size: clamp(14px, 1.35vw, 28px);
		line-height: 1.4;
		color: var(--ink-2);
	}

	.turns {
		display: flex;
		justify-content: center;
		padding-bottom: 0.8vh;
	}
	.dots {
		display: inline-flex;
		gap: 2px;
	}
	.dots button {
		display: grid;
		place-items: center;
		width: 28px;
		height: 28px;
		padding: 0;
		border: 0;
		background: none;
	}
	.dots button span {
		width: 9px;
		height: 9px;
		border-radius: 999px;
		background: color-mix(in srgb, var(--ink) 28%, transparent);
	}
	.dots button.on span {
		background: var(--ink);
	}

	/* The band along the foot: dark in both themes, as the Live panel is. */
	.band {
		display: grid;
		grid-template-columns: auto minmax(0, 1fr) auto;
		align-items: center;
		gap: 2.4vw;
		min-height: calc(var(--face) * 2.1);
		padding: 1.8vh var(--edge) 2.2vh;
		background: color-mix(in srgb, var(--deep) 88%, transparent);
		color: var(--on-deep);
		backdrop-filter: blur(10px);
		--spec-bg: color-mix(in srgb, var(--deep) 70%, black);
		--spec-mid: #2f7a5e;
		--spec-ink: color-mix(in srgb, var(--gold) 72%, var(--on-deep));
		--spec-hot: #fff8e2;
	}
	.total {
		display: flex;
		flex-direction: column;
		gap: 0.25em;
		min-width: calc(var(--face) * 3.2);
	}
	.total b {
		font-size: clamp(22px, 2.27vw, 48px);
		font-weight: 650;
		line-height: 1;
		letter-spacing: -0.03em;
		white-space: nowrap;
	}
	.total span,
	.band .q {
		font-size: clamp(12.5px, 1vw, 21px);
		color: var(--on-deep-2);
	}
	.faces {
		display: flex;
		gap: var(--face-gap);
		list-style: none;
		margin: 0;
		padding: 0;
		min-width: 0;
		overflow: hidden;
	}
	.faces li {
		display: flex;
		flex-direction: column;
		align-items: center;
		gap: 6px;
		flex: none;
		width: var(--face-box);
		text-align: center;
	}
	.faces :global(.plate),
	.latest :global(.plate) {
		box-shadow: 0 0 0 2px color-mix(in srgb, var(--on-deep) 28%, transparent);
	}
	.faces .bird-name {
		/* Room for a name of two lines whether or not this bird's needs it, so the band keeps its height. */
		min-height: 2.36em;
		font-size: clamp(12.5px, 0.95vw, 21px);
		line-height: 1.18;
		display: -webkit-box;
		-webkit-line-clamp: 2;
		line-clamp: 2;
		-webkit-box-orient: vertical;
		overflow: hidden;
		overflow-wrap: anywhere;
	}
	.latest .bird-name {
		font-size: clamp(18px, 1.9vw, 38px);
		line-height: 1.1;
		white-space: nowrap;
		overflow: hidden;
		text-overflow: ellipsis;
	}
	.wave {
		width: 24vw;
		border-radius: 12px;
		overflow: hidden;
	}

	.controls {
		position: absolute;
		left: 4vw;
		right: 4vw;
		width: fit-content;
		margin: 0 auto;
		transform: translateY(12px);
		display: flex;
		flex-direction: column;
		align-items: center;
		gap: 10px;
		padding: 14px 18px;
		border: 1px solid var(--line);
		border-radius: 18px;
		background: var(--surface);
		box-shadow: var(--shadow-lg);
		opacity: 0;
		pointer-events: none;
		transition:
			opacity 0.2s ease,
			transform 0.2s ease;
	}
	.controls.shown {
		opacity: 1;
		transform: none;
		pointer-events: auto;
	}
	.buttons {
		display: flex;
		align-items: center;
		flex-wrap: wrap;
		justify-content: center;
		gap: 10px 12px;
	}
	.theme {
		display: inline-flex;
		gap: 2px;
		padding: 3px;
		border-radius: 12px;
		background: var(--sunken);
	}
	.theme button {
		display: grid;
		place-items: center;
		width: 44px;
		height: 38px;
		border: 0;
		border-radius: 9px;
		background: transparent;
		color: var(--ink-2);
	}
	.theme button.on {
		background: var(--surface);
		color: var(--ink);
		box-shadow: var(--shadow);
	}
	.awake {
		max-width: 44ch;
		text-align: center;
		font-size: 12.5px;
		color: var(--ink-3);
	}

	/* A tablet or a phone stood on end: the picture above the words, the band in rows, fewer across. */
	.upright header {
		padding-top: 3vh;
	}
	.upright .brand {
		flex-direction: column;
		align-items: flex-start;
		gap: 6px;
	}
	.upright .where {
		padding-left: 0;
		border-left: 0;
		font-size: clamp(14px, 2.6vw, 28px);
	}
	.upright .clock {
		font-size: clamp(34px, 8vw, 92px);
	}
	.upright .day {
		max-width: 46vw;
		font-size: clamp(13px, 2.4vw, 27px);
	}
	.upright .heard {
		grid-template-columns: minmax(0, 1fr);
		gap: 3vh;
		justify-items: start;
	}
	.upright .art {
		width: min(72vw, 40vh);
	}
	.upright .heard h1,
	.upright .nothing h1 {
		font-size: clamp(40px, min(11vw, 9vh), 150px);
	}
	.upright .when {
		font-size: clamp(14px, 2.4vw, 24px);
	}
	.upright .sci {
		font-size: clamp(17px, 3.6vw, 42px);
	}
	.upright .sure {
		font-size: clamp(15px, 2.8vw, 31px);
	}
	.upright .dayso h2,
	.upright .notes h2 {
		font-size: clamp(26px, 6vw, 76px);
	}
	.upright .dayso {
		grid-template-columns: minmax(0, 1fr);
		grid-template-rows: minmax(0, 1fr) auto;
		gap: 2.6vh;
	}
	.upright .when-heard {
		gap: 1.8vh;
	}
	.upright .leaders {
		gap: 1.4vh;
	}
	.upright .leaders ol {
		gap: 1.1vh;
	}
	.upright .leaders li {
		gap: 3vw;
	}
	.upright .leaders h3 {
		font-size: clamp(16px, 3.2vw, 36px);
	}
	.upright .n {
		font-size: clamp(16px, 3vw, 34px);
	}
	.upright .count b {
		font-size: clamp(18px, 3.6vw, 40px);
	}
	.upright .axis,
	.upright .sun-line {
		font-size: clamp(12.5px, 2.1vw, 24px);
	}
	.upright .now-line b {
		font-size: clamp(11.5px, 1.9vw, 20px);
	}
	.upright .q {
		font-size: clamp(12.5px, 2.1vw, 22px);
	}
	.upright .notes {
		gap: 2.2vh;
	}
	.upright .notes ul {
		grid-template-columns: minmax(0, 1fr);
		gap: 1.6vh;
	}
	.upright .notes li {
		flex-direction: row;
		align-items: center;
		gap: 4vw;
		max-width: none;
		padding: 1.8vh 4vw;
		border-radius: 20px;
	}
	.upright .kicker {
		font-size: clamp(12.5px, 2.1vw, 23px);
	}
	.upright .notes h3 {
		font-size: clamp(18px, 4vw, 46px);
	}
	.upright .notes p {
		font-size: clamp(14px, 2.6vw, 28px);
	}
	.upright .band {
		grid-template-columns: minmax(0, 1fr);
		gap: 1.6vh;
	}
	.upright .total {
		flex-direction: row;
		align-items: baseline;
		gap: 0.6em;
	}
	.upright .total b {
		font-size: clamp(22px, 5vw, 48px);
	}
	.upright .total span,
	.upright .band .q {
		font-size: clamp(12.5px, 2.2vw, 21px);
	}
	.upright .faces .bird-name {
		font-size: clamp(12.5px, 2vw, 21px);
	}
	.upright .latest .bird-name {
		font-size: clamp(18px, 4vw, 38px);
	}
	.upright .wave {
		width: 100%;
	}
	/* Held in the hand, its buttons are a finger wide. */
	.upright .dots button {
		width: 44px;
		height: 44px;
	}
	.upright .theme button {
		height: 44px;
	}
</style>
