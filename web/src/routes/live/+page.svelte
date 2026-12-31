<script lang="ts">
	import { onMount, untrack } from 'svelte';
	import BirdArt from '$components/BirdArt.svelte';
	import Icon, { type IconName } from '$components/Icon.svelte';
	import ListenElsewhere from '$components/ListenElsewhere.svelte';
	import LiveSpectrogram from '$components/LiveSpectrogram.svelte';
	import Meter from '$components/Meter.svelte';
	import PlayButton from '$components/PlayButton.svelte';
	import SoundMenu from '$components/SoundMenu.svelte';
	import { api, type BirdEvent, type Health } from '$lib/api';
	import { auth } from '$lib/auth.svelte';
	import { isoDay, localMinutes, plural, shortDate, time, timeSeconds } from '$lib/format';
	import { listen, TAPE_SECONDS } from '$lib/listen.svelte';
	import { live } from '$lib/live.svelte';
	import { player } from '$lib/player.svelte';
	import { silent, silentFor, startingLine, station } from '$lib/station.svelte';


	// The microphone's sound comes through lib/listen.svelte.ts, which keeps it playing on other
	// pages too. This page shows it; the sound itself starts when Listen is pressed (here or in the
	// bar along the top), never because the page opened.
	const info = $derived(listen.info);
	// Before the station has answered, the tape waits as if connecting.
	const streamState = $derived(listen.state === 'closed' ? 'connecting' : listen.state);
	const listening = $derived(listen.playing);
	const level = $derived(listen.level);
	let health = $state<Health | null>(null);
	/** The station won't say how it is to this person (a share link's visitor): nothing waits for it. */
	let healthKept = $state(false);
	let frozen = $state(false);
	let head = $state(Date.now());
	/** The station's time, a second at a time: for "12 seconds ago" in the list. */
	let now = $state(Date.now());
	let recent = $state<BirdEvent[]>([]);
	let tape = $state<LiveSpectrogram | null>(null);
	/** Whether sound has arrived since the page opened: losing it then is "reconnecting". */
	let wasLive = $state(false);
	/**
	 * How long after a bird's last call its name reached this page, in seconds (null until one has).
	 * The station names a bird once its calls are over, so this is longer than the analysis takes.
	 */
	let nameDelay = $state<number | null>(null);
	// The tape filling the screen: the browser's own full screen where it has one, and the whole
	// window where it hasn't (an iPhone).
	let big = $state(false);
	let panel = $state<HTMLElement | null>(null);
	let windowHeight = $state(800);
	let windowWidth = $state(1280);
	let scopeWidth = $state(0);
	// How much time the picture holds: about sixty pixels to the second where there is the width
	// for it, so a call has room to be made out; and never less than twenty seconds, because a
	// bird is named some twelve seconds after its last call, and its name needs a while on the
	// picture before the sound it names has gone off the end.
	const SECONDS = $derived(scopeWidth ? Math.max(20, Math.min(TAPE_SECONDS, Math.round(scopeWidth / 60))) : TAPE_SECONDS);
	let elsewhere = $state(false);
	// The pitch is one of this person's listening aids: the same for recordings and for the microphone.
	const pitch = $derived(player.aids.pitch);
	$effect(() => {
		const semitones = pitch;
		untrack(() => listen.setPitch(semitones));
	});
	$effect(() => {
		if (streamState === 'live') wasLive = true;
	});

	const tz = $derived(station.tz);
	const narrow = $derived(windowWidth <= 760);
	let barHeight = $state(60);
	// The picture is as tall as leaves the whole panel, and the top of the list under it, in the
	// window as it opens; in full screen it takes what the screen has left once the panel's bar,
	// the row of times under the picture and the panel's own edges are counted.
	const tapeHeight = $derived(
		big
			? Math.max(200, windowHeight - barHeight - (narrow ? 68 : 78))
			: narrow
				? Math.min(300, Math.max(200, windowHeight - 560))
				: Math.min(520, Math.max(200, windowHeight - 436))
	);

	onMount(() => {
		api.events({ limit: 40, counted: true }).then((r) => (recent = byTime(r.items)), () => {});
		const loadHealth = () =>
			api.health().then(
				(h) => {
					health = h;
					station.sawHealth(h);
				},
				() => (healthKept = !health)
			);
		loadHealth();
		const healthTimer = setInterval(loadHealth, 10_000);
		const off = live.subscribe((e) => {
			recent = byTime([e, ...recent.filter((r) => r.id !== e.id)]).slice(0, 40);
			const late = (listen.headUtc - e.end_utc_ms) / 1000;
			if (listen.rate && late > 0 && late < 120) nameDelay = late;
		});
		const unwatch = listen.watch(
			(samples, rate) => tape?.push(samples, rate),
			() => tape?.reset()
		);
		let raf = 0;
		let last = 0;
		let lastSecond = 0;
		const tick = (t: number) => {
			if (t - last > 50) {
				last = t;
				if (!frozen) head = listen.headUtc;
			}
			if (t - lastSecond > 1000) {
				lastSecond = t;
				now = listen.headUtc;
			}
			raf = requestAnimationFrame(tick);
		};
		raf = requestAnimationFrame(tick);
		const onFull = () => {
			if (!document.fullscreenElement && big) setBig(false);
		};
		document.addEventListener('fullscreenchange', onFull);
		// The names' widths were guessed in a stand-in face if they were wanted before the app's own arrived.
		void document.fonts?.ready.then(() => {
			tagWidths.clear();
			faces += 1;
		});
		return () => {
			clearInterval(healthTimer);
			off();
			cancelAnimationFrame(raf);
			clearTimeout(redrawTimer);
			unwatch(); // the sound itself carries on if someone is listening
			document.removeEventListener('fullscreenchange', onFull);
			if (document.fullscreenElement) void document.exitFullscreen().catch(() => {});
		};
	});

	/** The sound in a picture held still, kept for as long as it is: it may have to be drawn again. */
	let still: Float32Array[] = [];

	/** The tape, cleared and drawn again from the half-minute that is kept (or that it was held at). */
	function redraw() {
		tape?.reset();
		if (frozen) for (const samples of still) tape?.push(samples, listen.rate, true);
		else listen.replay((samples, rate) => tape?.push(samples, rate));
	}

	// Drawn again shortly, once the tape has found its new size: and once, however many things
	// asked for it in that time. (Going to full screen asked twice, for its new size and for the
	// longer stretch of time a wider picture holds, and each was the whole half-minute drawn over.)
	// The tape asks itself whenever it was emptied, so no reason is missed.
	let redrawTimer: ReturnType<typeof setTimeout> | undefined;
	function redrawSoon() {
		clearTimeout(redrawTimer);
		redrawTimer = setTimeout(redraw, 150);
	}

	function setBig(on: boolean) {
		big = on;
	}

	// A picture that now holds another stretch of time (the window was made wider or narrower) is
	// drawn again from what is kept: the sound on it and the names over it stay on one scale.
	$effect(() => {
		void SECONDS;
		untrack(() => redrawSoon());
	});

	async function toggleBig() {
		const on = !big;
		setBig(on);
		try {
			if (on) await panel?.requestFullscreen();
			else if (document.fullscreenElement) await document.exitFullscreen();
		} catch {
			/* no full screen in this browser: the tape fills the window instead */
		}
	}

	/** Hold the picture still, or let it go: let go, it is drawn again so sound and names line up. */
	function toggleFrozen() {
		frozen = !frozen;
		still = frozen ? listen.kept() : [];
		if (!frozen) redraw();
	}

	function onKey(e: KeyboardEvent) {
		if (e.key === 'Escape' && big && !document.fullscreenElement) setBig(false);
	}

	// Only what the station counted: a name on the picture, or a line under it, is a bird that is in
	// the day's numbers. What it heard too faintly, or doesn't expect here, waits in Review and is
	// written in the detection log (a bird named here that was in no count
	// read as a mistake).
	const shown = (e: BirdEvent) => e.status === 'confirmed' || e.status === 'verified';
	const byTime = (list: BirdEvent[]) => list.filter(shown).sort((a, b) => b.start_utc_ms - a.start_utc_ms);
	/** The time, with the date when it wasn't today. */
	const when = (e: BirdEvent) =>
		e.local_date === station.info?.local_date ? timeSeconds(e.start_utc_ms, tz) : `${shortDate(e.local_date)} · ${time(e.start_utc_ms, tz)}`;
	/** How long since a bird was last heard, in the steps people count in; the time itself once it is an hour gone. */
	function since(e: BirdEvent): string {
		const seconds = Math.max(0, (now - e.end_utc_ms) / 1000);
		if (seconds < 10) return 'Now';
		if (seconds < 60) return `${Math.floor(seconds / 5) * 5} seconds ago`;
		if (seconds < 3600) return `${plural(Math.floor(seconds / 60), 'minute')} ago`;
		return e.local_date === station.info?.local_date ? time(e.start_utc_ms, tz) : `${shortDate(e.local_date)} · ${time(e.start_utc_ms, tz)}`;
	}

	const toggleListen = () => listen.toggle();

	// ---- each bird named on the sound it made ----

	const EDGE = 8; // a name keeps this far from the picture's sides
	const GAP = 6; // and this far from another on its row
	const ROW = 40; // one row of names under another
	let faces = $state(0);
	let pen: CanvasRenderingContext2D | null = null;
	const tagWidths = new Map<string, number>();

	/** How wide a bird's name tag is, so two never overlap and none leaves the picture. */
	function tagWidth(name: string, large: boolean): number {
		const key = `${large ? 'L' : 'S'}${name}`;
		let width = tagWidths.get(key);
		if (width === undefined) {
			const size = large ? 17 : 14.5;
			let words = name.length * size * 0.52;
			pen ??= document.createElement('canvas').getContext('2d');
			if (pen) {
				pen.font = `500 ${size}px "Newsreader Variable", Newsreader, Georgia, serif`;
				// (The face draws a little wider at small sizes than a canvas measures it.)
				words = pen.measureText(name).width * 1.08;
			}
			// The photo, the room either side of the words, and the outline.
			width = Math.ceil(words) + (large ? 60 : 50);
			tagWidths.set(key, width);
		}
		return width;
	}

	interface Tag {
		e: BirdEvent;
		/**
		 * Where its sound starts and how far it runs, in pixels of the picture. BirdNET says only
		 * which three seconds it heard a bird in; where there is sound in them to see, the mark is
		 * drawn over that and no wider.
		 */
		left: number;
		width: number;
		/** Where its name stands. */
		x: number;
		row: number;
		named: boolean;
		/** The newest name on the picture: the one gold one. */
		latest: boolean;
	}
	// A name stays on the row it was given as it crosses the picture.
	const rowOf = new Map<number, number>();
	const tags = $derived.by((): Tag[] => {
		void faces;
		const wide = scopeWidth;
		if (!wide) return [];
		const span = SECONDS * 1000;
		const at = (ms: number) => wide - ((head - ms) / span) * wide;
		const seen = recent.filter((e) => e.end_utc_ms > head - span && e.start_utc_ms < head).sort((a, b) => a.start_utc_ms - b.start_utc_ms);
		const newest = seen.reduce<BirdEvent | null>((best, e) => (!best || e.end_utc_ms > best.end_utc_ms ? e : best), null);
		const most = Math.max(2, Math.min(4, Math.floor((tapeHeight - 70) / ROW)));
		const placed: { x: number; end: number; row: number }[] = [];
		const out: Tag[] = [];
		const BESIDE = (0.2 * 1000 * wide) / span; // a little room either side of the sound
		for (const e of seen) {
			let left = Math.max(0, at(e.start_utc_ms));
			let right = Math.min(wide, at(e.end_utc_ms));
			const sound = tape?.sounding(left, right);
			if (sound) {
				left = Math.max(left, sound[0] - BESIDE);
				right = Math.min(right, sound[1] + BESIDE);
			}
			const w = Math.min(tagWidth(e.common_name, big), wide - 2 * EDGE);
			// At the start of its sound; held inside the picture while any of that sound is still in it.
			const x = Math.max(EDGE, Math.min(left + 6, wide - w - EDGE));
			const free = (row: number) => !placed.some((p) => p.row === row && x < p.end + GAP && p.x < x + w + GAP);
			let row = rowOf.get(e.id) ?? 0;
			if (!free(row)) for (row = 0; row < most && !free(row); row++);
			const named = row < most;
			if (named) {
				placed.push({ x, end: x + w, row });
				rowOf.set(e.id, row);
			}
			out.push({ e, left, width: Math.max(2, right - left), x, row: named ? row : 0, named, latest: e === newest });
		}
		for (const id of [...rowOf.keys()]) if (!seen.some((e) => e.id === id)) rowOf.delete(id);
		return out;
	});

	// ---- what the panel says about itself ----

	const lastTen = $derived(recent.filter((e) => now - e.start_utc_ms < 10 * 60 * 1000));
	const singingNow = $derived(new Set(recent.filter((e) => now - e.end_utc_ms < 2 * 60 * 1000).map((e) => e.species_id)).size);
	const rows = $derived(recent.slice(0, 8));
	const mic = $derived(health?.engine?.sources[listen.source] ?? health?.engine?.sources[0] ?? null);
	const heard = $derived(info?.sources[listen.source] ?? info?.sources[0] ?? null);
	const engineOn = $derived(health?.status === 'ok' && !health.starting);

	/** How long a pause lasts, as it follows "paused": "until 3:42 PM", "until midnight", "until someone starts it again". */
	function untilText(ms: number | null): string {
		if (ms === null) return 'until someone starts it again';
		if (localMinutes(ms, tz) === 0) return 'until midnight';
		return isoDay(ms, tz) === isoDay(now, tz) ? `until ${time(ms, tz)}` : `until ${time(ms, tz)} tomorrow`;
	}

	interface Stage {
		tone: 'on' | 'wait' | 'off';
		title: string;
		detail: string;
		/** Nothing new is arriving in the picture: the words stand where it would be. */
		still: boolean;
		icon?: IconName;
	}
	const stage = $derived.by((): Stage => {
		const below = 'Birds still appear below as they’re heard.';
		if (streamState === 'unavailable') {
			const icon: IconName = 'mic';
			if (info?.reason === 'off')
				return { tone: 'off', title: 'Live listening is off', detail: `Live listening is turned off on this station. ${below}`, still: true, icon };
			if (info?.reason === 'not_shared')
				return { tone: 'off', title: 'Listening isn’t part of this link', detail: `This share link doesn’t include live listening. ${below}`, still: true, icon };
			if (info?.reason === 'starting')
				return { tone: 'wait', title: 'The microphone is starting', detail: 'The picture will appear as soon as sound arrives.', still: true, icon };
			return {
				tone: 'off',
				title: 'Live sound isn’t available here',
				detail: 'The picture and the Listen button only work when Wrennie is started with wrennie up. This page is running separately, so it only shows detections.',
				still: true,
				icon
			};
		}
		if (streamState === 'error' || (streamState === 'connecting' && wasLive))
			return wasLive
				? { tone: 'wait', title: 'Reconnecting…', detail: 'The station stopped sending sound. Trying again every few seconds.', still: true, icon: 'refresh' }
				: { tone: 'wait', title: 'Can’t reach the microphone', detail: `Trying again in a moment. ${below}`, still: true, icon: 'refresh' };
		if (streamState === 'connecting') return { tone: 'wait', title: 'Connecting…', detail: 'Asking the station for its microphone.', still: true };
		if (health?.starting) return { tone: 'wait', title: 'Starting…', detail: startingLine(health), still: false, icon: 'refresh' };
		switch (health?.status) {
			case 'paused':
				return health.pause?.by === 'sources' || health.pause?.by === 'none'
					? {
							tone: 'off',
							title: 'Nothing is listening',
							detail: health.pause.by === 'none' ? 'No microphone or stream is set up.' : 'Every microphone and stream is turned off.',
							still: true,
							icon: 'mic'
						}
					: {
							tone: 'off',
							title: 'Listening is paused',
							detail: `Nothing is recorded or counted ${untilText(health.pause?.until_utc_ms ?? null)}. Earlier detections are all still here.`,
							still: true,
							icon: 'pause'
						};
			case 'degraded':
				return { tone: 'wait', title: 'Something needs a look', detail: 'The part of Wrennie that listens has stopped responding. Restarting Wrennie usually fixes it.', still: false };
			case 'waiting':
				return {
					tone: 'wait',
					title: health.engine?.waiting === 'runtime' ? 'BirdNET can’t run here yet' : 'Waiting for BirdNET',
					detail: `${health.engine?.message ?? 'BirdNET isn’t ready yet.'} You can hear live sound, but birds can’t be identified until it is.`,
					still: false
				};
			case 'idle':
			case 'stopped':
				return { tone: 'off', title: 'Not listening', detail: 'The part of Wrennie that listens isn’t running. Start it with wrennie up (or wrennie run).', still: false };
		}
		// While it plays: that it goes on playing elsewhere. Otherwise, why the newest sound has no name
		// on it yet. One or the other, each a line long, so pressing Listen moves nothing on the page.
		if (listening) return { tone: 'on', title: 'Listening', detail: 'Playing on this device. It keeps playing as you move around the app.', still: false };
		const late = !engineOn
			? ''
			: nameDelay === null
				? 'Each bird is named after it stops calling.'
				: `Each bird is named about ${plural(Math.max(1, Math.round(nameDelay)), 'second')} after it stops calling.`;
		return { tone: 'on', title: 'Listening', detail: late, still: false };
	});
	const hasTape = $derived(streamState !== 'unavailable');

	// The microphone's loudness now, as a row of bars.
	const METER = 18;
	const lit = $derived(Math.round(Math.min(1, Math.max(0, (level + 70) / 60)) * METER));
	const AXIS = $derived([
		{ label: `${SECONDS} seconds ago`, x: 0 },
		...[20, 15, 10, 5].filter((s) => s < SECONDS - 1).map((s) => ({ label: `${s} s`, x: 100 - (s / SECONDS) * 100 })),
		{ label: 'Now', x: 100 }
	]);
</script>

<svelte:head><title>Live · Wrennie</title></svelte:head>
<svelte:window bind:innerHeight={windowHeight} bind:innerWidth={windowWidth} onkeydown={onKey} />

<div class="live">
	<header class="page-top">
		<div class="top-text">
			<h1 class="page-title">Live</h1>
			<p class="lede">See the sound from your microphone as it happens, with each bird’s name on the sound it made.</p>
		</div>
		<!-- Ways to have the station somewhere else: quiet, beside the page's name (at its foot on a phone). -->
		<div class="page-tools">
			{#if auth.can('admin')}
				<button class="btn btn-line" type="button" id="other-apps" onclick={() => (elsewhere = true)} title="Get an address that VLC, a network speaker or Home Assistant can play">
					<Icon name="share" size={17} />Play in other apps
				</button>
			{/if}
			<a class="btn btn-line" href="/display" id="display" title="Show on a wall display, a TV or a spare screen, or leave it up as a screensaver: the station with nothing of the app around it">
				<Icon name="screen" size={17} />Display mode
			</a>
		</div>
	</header>

	<section class="stage panel-deep" class:big bind:this={panel} aria-label="Live sound">
		<div class="bar" bind:clientHeight={barHeight}>
			<div class="status" role="status">
				<span class="pulse" class:off={stage.tone === 'off'} class:wait={stage.tone === 'wait'}></span>
				<span class="status-text">
					<span class="status-title">{stage.title}</span>
					{#if !stage.still && stage.detail}<span class="status-line">{stage.detail}</span>{/if}
				</span>
			</div>
			<div class="bar-tools">
				<SoundMenu />
				<!-- "Stop listening" stops the sound here; the station's own listening is never this button's
				     to stop, and its tooltip says so to anyone who wonders. -->
				<button
					class="btn lg btn-gold listen"
					type="button"
					onclick={toggleListen}
					disabled={streamState !== 'live' && !listening}
					title={listening ? 'Stops the sound on this device. The station itself keeps listening and recording.' : 'Hear the microphone on this device'}
				>
					<Icon name={listening ? 'stop' : 'headphones'} size={20} />{listening ? 'Stop listening' : 'Listen'}
				</button>
			</div>
		</div>

		{#if hasTape}
			<div class="scope" bind:clientWidth={scopeWidth}>
				<LiveSpectrogram bind:this={tape} height={tapeHeight} seconds={SECONDS} {frozen} onemptied={redrawSoon} />
				<div class="names" aria-hidden="true">
					{#each tags as t (t.e.id)}
						<span class="zone" class:latest={t.latest} style:left="{t.left}px" style:width="{t.width}px" style:top="{t.row * ROW}px"></span>
					{/each}
					{#each tags as t (t.e.id)}
						{#if t.named}
							<span class="tag bird-name" class:latest={t.latest} style:transform="translateX({t.x}px)" style:top="{t.row * ROW + 9}px">
								<BirdArt sci={t.e.sci_name} size={big ? 28 : 22} radius={14} /><span class="tag-name">{t.e.common_name}</span>
							</span>
						{/if}
					{/each}
				</div>
				<span class="now-line" aria-hidden="true"></span>
				{#if stage.still}
					<p class="over">{#if stage.icon}<Icon name={stage.icon} size={18} />{/if}<span>{stage.detail}</span></p>
				{/if}
				{#if streamState === 'live'}
					<!-- Holds the picture still, to look at a call that has just gone by; the sound and the listening carry on. -->
					<button class="on-tape freeze" class:on={frozen} type="button" aria-pressed={frozen} onclick={toggleFrozen} title={frozen ? 'Start the picture moving again' : 'Pause the picture to look at a call that just went by'}>
						<Icon name={frozen ? 'play' : 'pause'} size={14} />{frozen ? 'Frozen · Resume' : 'Freeze'}
					</button>
					<button class="on-tape full" type="button" onclick={toggleBig}>
						<Icon name={big ? 'shrink' : 'expand'} size={15} />{big ? 'Leave full screen' : 'Full screen'}
					</button>
				{/if}
			</div>
			<div class="axis" aria-hidden="true">
				{#each AXIS as a (a.label)}<span style:left="{a.x}%">{a.label}</span>{/each}
			</div>
		{:else}
			<div class="silent" style:min-height="{tapeHeight}px">
				<span class="silent-icon"><Icon name={stage.icon ?? 'mic'} size={24} /></span>
				<p>{stage.detail}</p>
			</div>
		{/if}
	</section>

	<div class="lower">
		<section class="card heard" aria-labelledby="heard-title">
			<div class="heard-head">
				<div>
					<h2 class="section-title" id="heard-title">{lastTen.length ? 'Just heard' : 'Last heard'}</h2>
					<p>{singingNow ? `${plural(singingNow, 'bird')} in the last two minutes` : 'Quiet right now'}</p>
				</div>
				{#if recent.length && recent[0].local_date !== station.info?.local_date}
					<a class="more-link" href="/journal/{recent[0].local_date}">Open {shortDate(recent[0].local_date)} in the Journal<Icon name="arrowRight" size={15} /></a>
				{:else}
					<a class="more-link" href="/journal">Open today’s journal<Icon name="arrowRight" size={15} /></a>
				{/if}
			</div>
			{#if rows.length}
				<ul class="rows">
					{#each rows as e (e.id)}
						<li>
							<BirdArt sci={e.sci_name} size={narrow ? 44 : 48} radius={12} />
							<span class="who">
								<a class="bird-name" href="/birds/{e.species_id}">{e.common_name}</a>
								<a class="when" href="/detections/{e.id}" title="Heard at {when(e)}. Open this detection.">{since(e)}</a>
							</span>
							<Meter conf={e.max_conf} word={narrow ? '' : e.confidence_word} />
							{#if e.clip}
								<PlayButton
									clip={{ src: e.clip.url, title: e.common_name, sub: when(e), sci: e.sci_name, detection: e.id }}
									size={narrow ? 44 : 36}
									label="{e.common_name} from {when(e)}"
								/>
							{:else}
								<span class="no-clip" title="No recording kept"></span>
							{/if}
						</li>
					{/each}
				</ul>
			{:else}
				<p class="quiet">Nothing heard yet. New birds will show up here as soon as they’re detected.</p>
			{/if}
		</section>

		<section class="card mic" aria-labelledby="mic-title">
			<h2 class="section-title" id="mic-title">The microphone</h2>
			<div class="kv">
				{#if mic || heard}
					<div>
						<span class="icon-tile" class:gold={!!mic && (silent(mic) || (mic.state !== 'running' && mic.state !== 'starting'))}><Icon name="mic" size={20} /></span>
						<span class="fact">
							<b>{mic?.name ?? heard?.name}</b>
							<span>
								{#if mic?.state === 'starting'}
									Starting…
								{:else if mic && mic.state !== 'running'}
									{mic.message || `Microphone ${mic.state}`}
								{:else if mic && silent(mic)}
									Connected, but it has given only silence for {silentFor(mic.silent_minutes!)}
								{:else}
									{mic ? 'Capturing sound' : 'Sending its sound'}{heard ? ` · ${heard.rate / 1000} kHz` : ''}
								{/if}
							</span>
						</span>
						{#if mic?.state === 'running' && !silent(mic) && engineOn}<span class="end"><span class="pulse"></span></span>{/if}
					</div>
				{/if}
				<div>
					<span class="icon-tile"><Icon name="station" size={20} /></span>
					<span class="fact">
						<b>Loudness now</b>
						<span class="mono">{streamState === 'live' ? `${Math.round(level)} dB` : 'No sound arriving'}</span>
					</span>
					<span class="end">
						<span class="level" aria-hidden="true">
							{#each Array(METER) as _, i (i)}<i class:on={streamState === 'live' && i < lit} class:hot={i >= METER - 2}></i>{/each}
						</span>
					</span>
				</div>
				{#if health}
					{#if !health.engine || !engineOn}
						<div>
							<span class="icon-tile" class:gold={!health.starting}><Icon name={health.starting ? 'refresh' : 'alert'} size={20} /></span>
							<span class="fact"><b>{health.starting ? 'Starting…' : stage.tone === 'on' ? 'Not listening' : stage.title}</b><span>{health.starting ? 'Birds will be identified and counted in a moment.' : 'No birds are being identified or counted.'}</span></span>
						</div>
					{:else if mic}
						<div>
							<span class="icon-tile" class:gold={mic.dropped_seconds > 0 || mic.restarts > 0}><Icon name={mic.dropped_seconds > 0 ? 'alert' : 'check'} size={20} /></span>
							<span class="fact">
								<b>{mic.dropped_seconds > 0 ? `${mic.dropped_seconds} s of sound skipped` : 'No sound skipped'}</b>
								<span>{mic.restarts ? `Reconnected ${plural(mic.restarts, 'time')} since starting` : 'Since the station started listening'}</span>
							</span>
						</div>
					{/if}
				{:else if !healthKept}
					<div><span class="fact"><span>Checking the station…</span></span></div>
				{/if}
			</div>
			{#if auth.can('admin')}
				<a class="more-link" href="/station/settings/listening">Microphone and listening settings<Icon name="arrowRight" size={15} /></a>
			{/if}
		</section>
	</div>

	<!-- The way to everything the model made of the sound, counted or not (the old app's log). -->
	<a class="card log-link" href="/live/log">
		<span class="icon-tile"><Icon name="list" size={20} /></span>
		<span class="log-text">
			<b>Detection log</b>
			<span>Every detection with its score, whether it counted, and why.</span>
		</span>
		<Icon name="chevRight" size={18} />
	</a>
</div>

{#if auth.can('admin')}<ListenElsewhere bind:open={elsewhere} />{/if}

<style>
	.live {
		display: flex;
		flex-direction: column;
	}

	/* ---- the panel: dark in both themes, holding the sound as it arrives ---- */

	.stage {
		position: relative;
		padding: 20px 24px 16px;
		/* The picture's own colours: a ground a little deeper than the panel, and a pale gold ink. */
		--spec-bg: color-mix(in srgb, var(--deep) 70%, black);
		--spec-mid: #2f7a5e;
		--spec-ink: color-mix(in srgb, var(--gold) 72%, var(--on-deep));
		--spec-hot: #fff8e2;
		--tape-mark: var(--on-deep-2);
	}
	.stage :global(:focus-visible) {
		outline-color: var(--gold);
	}
	.bar {
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: 14px 20px;
		margin-bottom: 16px;
	}
	.status {
		display: flex;
		align-items: flex-start;
		gap: 12px;
		min-width: 0;
	}
	.status .pulse {
		margin-top: 7px;
	}
	.status .pulse.off {
		background: var(--on-deep-2);
	}
	/* Waiting on something: gold, and still. */
	.status .pulse.wait {
		background: var(--gold);
		animation: none;
	}
	.status-text {
		display: flex;
		flex-direction: column;
		gap: 1px;
		min-width: 0;
	}
	.status-title {
		font-size: 16px;
		font-weight: 650;
		letter-spacing: -0.01em;
	}
	.status-line {
		font-size: 13.5px;
		line-height: 1.4;
		color: var(--on-deep-2);
	}
	.bar-tools {
		display: flex;
		align-items: center;
		gap: 10px;
		flex: none;
	}
	/* The same width whether it starts the sound or stops it, so nothing beside it moves. */
	.listen {
		min-width: 190px;
	}
	.listen:disabled {
		opacity: 0.4;
	}

	.scope {
		position: relative;
		border-radius: var(--radius);
		overflow: hidden;
		background: var(--spec-bg);
	}
	.names {
		position: absolute;
		inset: 0;
		overflow: hidden;
		pointer-events: none;
	}
	/* The stretch of sound a bird was heard in: ruled off along its top, with a hairline down each
	   side that fades out. Nothing is laid over the sound itself (it was tinted, and its owner
	   asked whether that made a call harder to see). */
	.zone {
		--side: color-mix(in srgb, var(--spec-ink) 45%, transparent);
		position: absolute;
		bottom: 0;
		border-top: 2px solid color-mix(in srgb, var(--spec-ink) 55%, transparent);
		background:
			linear-gradient(to bottom, var(--side), transparent 80%) left / 1px 100% no-repeat,
			linear-gradient(to bottom, var(--side), transparent 80%) right / 1px 100% no-repeat;
	}
	.zone.latest {
		--side: color-mix(in srgb, var(--gold) 80%, transparent);
		border-top-color: var(--gold);
	}
	/* Its name, at the start of that sound. */
	.tag {
		position: absolute;
		left: 0;
		display: inline-flex;
		align-items: center;
		gap: 7px;
		max-width: calc(100% - 16px);
		height: 30px;
		padding: 0 12px 0 4px;
		border: 1px solid color-mix(in srgb, var(--on-deep) 18%, transparent);
		border-radius: 999px;
		background: color-mix(in srgb, var(--spec-bg) 86%, transparent);
		color: var(--on-deep);
		font-size: 14.5px;
		line-height: 1;
		white-space: nowrap;
		animation: named 0.3s ease-out;
		transition: top 0.2s ease;
	}
	.tag :global(.plate) {
		border-radius: 50% !important;
	}
	.tag-name {
		overflow: hidden;
		text-overflow: ellipsis;
	}
	/* The bird named last: the one gold name. */
	.tag.latest {
		border-color: var(--gold);
		background: var(--gold);
		color: var(--on-gold);
		font-weight: 600;
	}
	@keyframes named {
		from {
			opacity: 0;
		}
	}
	.now-line {
		position: absolute;
		top: 0;
		bottom: 0;
		right: 0;
		width: 2px;
		background: var(--gold);
	}
	/* What the picture is waiting for, said where it would be. */
	.over {
		position: absolute;
		left: 50%;
		top: 50%;
		transform: translate(-50%, -50%);
		display: flex;
		align-items: flex-start;
		gap: 10px;
		width: max-content;
		max-width: min(480px, calc(100% - 32px));
		padding: 14px 18px;
		border: 1px solid var(--deep-line);
		border-radius: var(--radius);
		background: color-mix(in srgb, var(--deep) 90%, transparent);
		font-size: 14.5px;
		line-height: 1.45;
		color: var(--on-deep);
	}
	.over :global(svg) {
		margin-top: 2px;
		color: var(--on-deep-2);
	}
	/* Freeze and Full screen act on the picture, so they sit on it, in the corners the names never reach. */
	.on-tape {
		position: absolute;
		bottom: 12px;
		z-index: 2;
		display: inline-flex;
		align-items: center;
		gap: 7px;
		height: 36px;
		padding: 0 14px 0 11px;
		border: 1px solid color-mix(in srgb, var(--on-deep) 20%, transparent);
		border-radius: 999px;
		background: color-mix(in srgb, var(--deep) 84%, transparent);
		color: var(--on-deep);
		font-size: 13px;
		font-weight: 600;
		white-space: nowrap;
	}
	.on-tape:hover {
		border-color: var(--on-deep-2);
	}
	.freeze {
		left: 12px;
	}
	.full {
		right: 14px;
	}
	.freeze.on {
		border-color: var(--on-deep);
		background: var(--on-deep);
		color: var(--deep);
	}
	.axis {
		position: relative;
		height: 26px;
		font-size: 12px;
		font-weight: 500;
		color: var(--on-deep-2);
	}
	.axis span {
		position: absolute;
		top: 9px;
		transform: translateX(-50%);
		white-space: nowrap;
	}
	.axis span:first-child {
		transform: none;
		padding-left: 2px;
	}
	.axis span:last-child {
		transform: translateX(-100%);
		padding-right: 2px;
	}
	.silent {
		display: flex;
		flex-direction: column;
		align-items: center;
		justify-content: center;
		gap: 14px;
		padding: 32px 24px;
		border-radius: var(--radius);
		background: var(--spec-bg);
		text-align: center;
	}
	.silent-icon {
		display: grid;
		place-items: center;
		width: 52px;
		height: 52px;
		border-radius: 50%;
		background: var(--deep-2);
		color: var(--on-deep-2);
	}
	.silent p {
		max-width: 52ch;
		font-size: 15px;
		line-height: 1.5;
		color: var(--on-deep);
	}

	/* Full screen: the panel and nothing else. In the browser's own full screen the panel is the
	   screen; without one it covers the window. */
	.stage.big {
		position: fixed;
		inset: 0;
		z-index: 80;
		margin: 0;
		border-radius: 0;
		overflow: auto;
	}
	.big .tag {
		height: 38px;
		padding: 0 15px 0 5px;
		gap: 8px;
		font-size: 17px;
	}

	/* ---- under the panel: who was just heard, and how the microphone is ---- */

	.lower {
		display: grid;
		grid-template-columns: minmax(0, 1.62fr) minmax(0, 1fr);
		gap: 24px;
		align-items: start;
		margin-top: 24px;
	}
	.log-link {
		display: flex;
		align-items: center;
		gap: 14px;
		margin-top: 24px;
		padding: 16px 20px;
		color: var(--ink);
		transition: border-color 0.16s ease;
	}
	.log-link:hover {
		border-color: var(--ink-3);
		color: var(--ink);
	}
	.log-link :global(svg:last-child) {
		flex: none;
		color: var(--ink-3);
	}
	.log-text {
		display: flex;
		flex-direction: column;
		flex: 1;
		min-width: 0;
		line-height: 1.4;
	}
	.log-text b {
		font-size: 15px;
		font-weight: 650;
	}
	.log-text span {
		font-size: 13.5px;
		color: var(--ink-2);
	}
	.heard {
		overflow: hidden;
	}
	.heard-head {
		display: flex;
		align-items: flex-end;
		justify-content: space-between;
		gap: 8px 16px;
		flex-wrap: wrap;
		padding: 20px 24px 14px;
	}
	.heard-head p {
		margin-top: 3px;
		font-size: 14px;
		color: var(--ink-3);
	}
	.rows {
		list-style: none;
		margin: 0;
		padding: 0;
	}
	.rows li {
		display: grid;
		/* The same width on every row, so the bars line up whatever the word beside them. */
		grid-template-columns: 48px minmax(0, 1fr) 9.25rem 36px;
		align-items: center;
		gap: 16px;
		padding: 12px 24px;
		border-top: 1px solid var(--line);
	}
	/* Two links, one over the other: each a full 24 pixels tall, so neither is fiddly to press. */
	.who {
		display: flex;
		flex-direction: column;
		min-width: 0;
	}
	.who .bird-name {
		font-size: 17px;
		line-height: 24px;
		color: var(--ink);
		white-space: nowrap;
		overflow: hidden;
		text-overflow: ellipsis;
	}
	.who .bird-name:hover {
		color: var(--moss-ink);
	}
	.when {
		align-self: flex-start;
		min-width: 24px;
		font-size: 13px;
		line-height: 24px;
		color: var(--ink-3);
	}
	.when:hover {
		color: var(--ink);
		text-decoration: underline;
	}
	.no-clip {
		width: 36px;
	}
	.quiet {
		padding: 4px 24px 24px;
		font-size: 14.5px;
		color: var(--ink-3);
	}
	.mic {
		display: flex;
		flex-direction: column;
		gap: 18px;
		padding: 22px 24px 24px;
	}
	.fact {
		display: flex;
		flex-direction: column;
		gap: 1px;
		min-width: 0;
	}
	.fact b {
		font-size: 14.5px;
		font-weight: 650;
	}
	.fact span {
		font-size: 13px;
		color: var(--ink-3);
	}
	.level {
		display: flex;
		align-items: flex-end;
		gap: 3px;
		height: 28px;
	}
	.level i {
		width: 4px;
		height: 100%;
		border-radius: 2px;
		background: var(--line-2);
		transition: background-color 0.08s linear;
	}
	.level i.on {
		background: var(--moss);
	}
	.level i.on.hot {
		background: var(--ember);
	}

	@media (max-width: 1100px) {
		.lower {
			grid-template-columns: minmax(0, 1fr);
		}
	}
	@media (max-width: 760px) {
		/* A phone: the panel runs to the screen's edges so the picture has all the width there is,
		   and the ways out to other screens wait at the foot of the page. */
		.page-top {
			display: contents;
		}
		.top-text {
			padding: 2px 0 18px;
		}
		.page-tools {
			order: 3;
			margin-top: 24px;
		}
		.page-tools .btn {
			flex: 1 1 auto;
		}
		.stage {
			margin: 0 -16px;
			padding: 16px 16px 12px;
			border-radius: 0;
		}
		.bar {
			flex-direction: column;
			align-items: stretch;
			margin-bottom: 14px;
		}
		.bar-tools {
			flex-direction: row-reverse;
		}
		/* Room for two lines whichever sentence stands here, so the buttons under it keep their place. */
		.status-line {
			min-height: 2.8em;
		}
		.listen {
			flex: 1;
			min-width: 0;
			height: 48px;
		}
		.scope {
			margin: 0 -16px;
			border-radius: 0;
		}
		.on-tape {
			height: 44px;
			padding: 0 16px 0 13px;
		}
		.axis span:nth-child(2),
		.axis span:nth-child(4) {
			display: none;
		}
		.heard-head,
		.rows li {
			padding-left: 16px;
			padding-right: 16px;
		}
		.rows li {
			grid-template-columns: 44px minmax(0, 1fr) auto 44px;
			gap: 12px;
		}
		.no-clip {
			width: 44px;
		}
		.mic {
			padding: 18px 16px 20px;
		}
	}
</style>
