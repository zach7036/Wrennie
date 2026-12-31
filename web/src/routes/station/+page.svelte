<script lang="ts">
	/**
	 * Station: one answer first (is everything all right, and if not, what to do about it), then the
	 * parts people check, each with its state in words and its details a press away, then every
	 * setting with what is set now, and the tools for looking after the station.
	 */
	import { afterNavigate } from '$app/navigation';
	import { onMount, tick, untrack } from 'svelte';
	import ConfirmDialog from '$components/ConfirmDialog.svelte';
	import Icon, { type IconName } from '$components/Icon.svelte';
	import SettingsList from '$components/SettingsList.svelte';
	import { api, ApiError, type AdminSettings, type CheckItem, type Checkup, type Health, type StationSettings, type SystemInfo } from '$lib/api';
	import { copyText } from '$lib/copy';
	import { ago, bytes, fixed, isoDay, localMinutes, longDate, modelName, number, plural, shiftDate, span, time } from '$lib/format';
	import { auth } from '$lib/auth.svelte';
	import { connectivity } from '$lib/connectivity.svelte';
	import { searchUI } from '$lib/search.svelte';
	import { silent, silentFor, startingLine, station } from '$lib/station.svelte';
	import { whatsNew } from '$lib/whatsnew.svelte';
	import { degrees, tempUnit } from '$lib/weather';
	import { oldApp } from '$lib/oldapp';

	// The app this station came from, by the name its owner knows (BirdNET is the model).
	const old = $derived(oldApp());

	let health = $state<Health | null>(null);
	let settings = $state<StationSettings | null>(null);
	/** Everything set on the station, which only its admins are told: for the lines in the list of settings. */
	let setup = $state<AdminSettings | null>(null);
	let system = $state<SystemInfo | null>(null);
	let systemAsked = $state(false);
	/** The check-up, for whoever runs the station: what it found is what the page opens with. */
	let checkup = $state<Checkup | null>(null);
	let checkupAsked = $state(false);
	let error = $state<string | null>(null);
	let now = $state(Date.now());

	const admin = $derived(auth.can('admin'));

	async function refresh() {
		try {
			if (admin) {
				[health, setup] = await Promise.all([api.health(), api.adminSettings()]);
				settings = setup;
			} else [health, settings] = await Promise.all([api.health(), api.settings()]);
			station.sawHealth(health);
			error = null;
			now = Date.now();
		} catch (e) {
			error = e instanceof Error ? e.message : String(e);
		}
	}

	async function refreshSystem() {
		try {
			system = await api.system();
		} catch {
			/* keep what was known */
		} finally {
			systemAsked = true;
		}
	}

	async function refreshCheckup() {
		if (!admin) return;
		try {
			checkup = await api.checkup();
		} catch {
			/* keep what was known: the page still says what the station's health says */
		} finally {
			checkupAsked = true;
		}
	}

	// Who can get in, and where alerts go, for admins (the Privacy card and the list of settings).
	let access = $state<{ people: number; links: number } | null>(null);
	let outward = $state<{ name: string; kind: string; enabled: boolean }[] | null>(null);

	onMount(() => {
		refresh();
		refreshSystem();
		refreshCheckup();
		if (admin) {
			Promise.all([api.people(), api.shareLinks()])
				.then(([p, l]) => (access = { people: p.items.filter((x) => !x.disabled).length, links: l.items.length }))
				.catch(() => {});
			api
				.notifyTargets()
				.then((t) => (outward = t.items.filter((x) => x.kind !== 'push' || t.devices).map((x) => ({ name: x.kind === 'push' ? 'pop-ups' : x.name, kind: x.kind, enabled: x.enabled }))))
				.catch(() => {});
			station.refreshSoftware();
		}
		const timer = setInterval(refresh, 15_000);
		const systemTimer = setInterval(refreshSystem, 30_000);
		const checkupTimer = setInterval(refreshCheckup, 60_000);
		return () => {
			clearInterval(timer);
			clearInterval(systemTimer);
			clearInterval(checkupTimer);
			if (again) clearTimeout(again);
		};
	});

	// Listening starts within seconds: looked at more often until it has.
	const starting = $derived(health?.starting ?? false);
	$effect(() => {
		if (!starting) return;
		const soon = setInterval(refresh, 4000);
		return () => clearInterval(soon);
	});
	// Back from a restart: how everything is now, and nothing left of what was asked for before it.
	$effect(() => {
		if (!connectivity.back) return;
		untrack(() => {
			powerNote = null;
			said = {};
			void refresh();
			void refreshSystem();
			void refreshCheckup();
		});
	});

	const tz = $derived(station.tz);
	const engine = $derived(health?.engine ?? null);
	const mic = $derived(engine?.sources[0] ?? null);
	/** A microphone or stream that isn't giving any sound, or only silence. (One that is starting is no trouble.) */
	const trouble = $derived(engine?.sources.some((x) => (x.state !== 'running' && x.state !== 'starting') || silent(x)) ?? false);
	const pause = $derived(health?.pause ?? null);
	const helper = $derived(system?.helper.available ?? false);
	// Everything the page opens with has been asked for (so nothing it says is taken back a moment later).
	const ready = $derived(!!health && !!settings && systemAsked && (!admin || checkupAsked));

	/** How long a pause lasts, as it follows "paused": "until 3:42 PM", "until midnight", "until someone starts it again". */
	function untilText(ms: number | null): string {
		if (ms === null) return 'until someone starts it again';
		if (localMinutes(ms, tz) === 0) return 'until midnight';
		return isoDay(ms, tz) === isoDay(now, tz) ? `until ${time(ms, tz)}` : `until ${time(ms, tz)} tomorrow`;
	}
	/** A moment as it follows "checked": "today at 3:40 AM", "yesterday at 3:40 AM", "on Monday, September 28". */
	function whenWord(ms: number): string {
		const day = isoDay(ms, tz);
		const today = isoDay(now, tz);
		if (day === today) return `today at ${time(ms, tz)}`;
		return day === shiftDate(today, -1) ? `yesterday at ${time(ms, tz)}` : `on ${longDate(day)}`;
	}
	/** A moment as it follows "since": "6:02 AM", "yesterday at 6:02 AM", "Monday, September 28". */
	const sinceWord = (ms: number) => whenWord(ms).replace(/^(today at|on) /, '');

	// -- the answer the page opens with ---------------------------------------------------------------------
	type Tone = 'ok' | 'look' | 'problem' | 'off';
	const WORST: Record<Tone, number> = { problem: 0, look: 1, off: 2, ok: 3 };

	/** What the check-up found that someone should see to, the worst first. */
	const found = $derived(
		[...(checkup?.items ?? [])].filter((i) => i.state === 'problem' || i.state === 'look').sort((a, b) => WORST[a.state] - WORST[b.state])
	);
	/**
	 * Whether the station is listening is this page's own answer, so the check-up's line about it
	 * isn't listed again under that; while it isn't listening, the check-up's remedy stands with
	 * the page's own.
	 */
	const lead = $derived(health && health.status !== 'ok' ? (found.find((i) => i.key === 'listening') ?? null) : null);
	// (What an update does to the background work while it is installed is nothing to see to, also where
	// the check-up on screen is from just before it.)
	const needs = $derived(found.filter((i) => i.key !== 'listening' && !(connectivity.updating && i.key === 'background')));
	const SHOWN = 3;
	/** What needs someone, counted in the check-up's own words, so this page and that one say the same. */
	const needsWords = $derived.by(() => {
		const wrong = needs.filter((i) => i.state === 'problem').length;
		if (wrong) return `${wrong} thing${wrong === 1 ? ' needs' : 's need'} attention.`;
		return `Working, with ${needs.length} thing${needs.length === 1 ? '' : 's'} worth a look.`;
	});

	const answer = $derived.by((): { title: string; line: string; tone: Tone; icon: IconName } => {
		if (!health) return { title: 'Checking…', line: '', tone: 'off', icon: 'refresh' };
		// Dates in the station's own time zone: the engine sends the local date of the last counted bird.
		const last = health.database.last_event_utc_ms;
		const lastDay = health.database.last_event_local_date;
		const lastBird =
			last && lastDay
				? ` The last bird was ${lastDay === station.info?.local_date ? `at ${time(last, tz)}` : `on ${longDate(lastDay)}, at ${time(last, tz)}`}.`
				: '';
		// A restart, and the moments after any start: listening is on its way.
		if (connectivity.restarting) return { title: 'Restarting…', line: connectivity.restarting.listens, tone: 'off', icon: 'refresh' };
		if (health.starting) return { title: 'Starting…', line: `${startingLine(health)}${lastBird}`, tone: 'off', icon: 'refresh' };
		switch (health.status) {
			case 'ok': {
				const line = `Listening since ${sinceWord(engine?.started_utc_ms ?? now)}.${lastBird}`;
				if (needs.length) return { title: needsWords, line, tone: needs[0].state === 'problem' ? 'problem' : 'look', icon: 'alert' };
				if (trouble) return { title: 'Listening, with a problem.', line, tone: 'look', icon: 'alert' };
				// (One of several, started again: the others are listening.)
				const late = engine?.sources.find((x) => x.state === 'starting');
				return late
					? { title: 'Listening.', line: `${late.name} is still starting.${lastBird}`, tone: 'ok', icon: 'check' }
					: { title: 'Everything is working.', line, tone: 'ok', icon: 'check' };
			}
			case 'paused':
				return pause?.by === 'sources' || pause?.by === 'none'
					? {
							title: 'Nothing is listening.',
							line:
								pause.by === 'none'
									? `No microphone or stream is set up, and ${old} is using the microphone.${lastBird}`
									: `Every microphone and stream is turned off.${lastBird}`,
							tone: pause.by === 'none' ? 'problem' : 'look',
							icon: 'alert'
						}
					: {
							title: 'Listening is paused.',
							line: `Nothing is recorded or counted ${untilText(pause?.until_utc_ms ?? null)}. Earlier detections are all still here.`,
							tone: 'off',
							icon: 'pause'
						};
			case 'degraded':
				return {
					title: 'Something needs a look.',
					line: `The part of Wrennie that listens stopped responding ${engine ? ago(Math.round((now - engine.updated_utc_ms) / 1000)) : 'a while ago'}. Restarting Wrennie usually fixes it.`,
					tone: 'problem',
					icon: 'alert'
				};
			case 'waiting':
				return {
					title: engine?.waiting === 'runtime' ? 'BirdNET can’t run here yet.' : 'Waiting for BirdNET.',
					line: `${engine?.message ?? 'BirdNET isn’t ready yet.'} Listening will start automatically once it is.${lastBird}`,
					tone: 'problem',
					icon: 'alert'
				};
			case 'stopped':
				return {
					title: 'Listening has stopped.',
					line: `It stopped ${engine ? ago(Math.round((now - engine.updated_utc_ms) / 1000)) : ''}. ${helper ? 'Restarting Wrennie starts it again.' : 'Start it again with wrennie up.'}${lastBird}`,
					tone: 'problem',
					icon: 'alert'
				};
			default:
				return { title: 'Not listening yet.', line: `Start listening with wrennie up on the station.${lastBird}`, tone: 'off', icon: 'pause' };
		}
	});

	// -- pausing, starting again, restarting ------------------------------------------------------------
	type PauseFor = 'hour' | 'tomorrow' | 'resumed';
	const PAUSES: { value: PauseFor; title: string; text: string }[] = [
		{ value: 'hour', title: 'For an hour', text: 'Listening starts again after an hour.' },
		{ value: 'tomorrow', title: 'Until tomorrow', text: 'Listening starts again at midnight.' },
		{ value: 'resumed', title: 'Until I start it again', text: 'Listening stays paused, even if the station restarts.' }
	];
	let pauseOpen = $state(false);
	let pauseFor = $state<PauseFor>('hour');
	let busy = $state(false);
	let toolNote = $state<string | null>(null);

	// Each time it opens, it starts from the shortest pause.
	$effect(() => {
		if (pauseOpen) pauseFor = 'hour';
	});

	async function act(work: () => Promise<string | null>) {
		busy = true;
		toolNote = null;
		try {
			toolNote = await work();
		} catch (e) {
			toolNote = e instanceof Error ? e.message : String(e);
		} finally {
			busy = false;
		}
		await Promise.all([refresh(), refreshCheckup()]);
	}
	const pauseListening = () =>
		act(async () => {
			await api.pauseListening(pauseFor);
			pauseOpen = false;
			return null;
		});
	const resume = () =>
		act(async () => {
			await api.resumeListening();
			return 'Listening will start again in a few seconds.';
		});
	// Asked about first, like pausing (pressed to see what it does, it leaves the Live
	// page waiting). What it says afterwards is what to expect, and where.
	let restartOpen = $state(false);
	const restartListening = () =>
		act(async () => {
			await api.restartListening();
			restartOpen = false;
			return 'Every microphone and stream is restarting. This takes a few seconds.';
		});

	// -- putting right what the check-up found ------------------------------------------------------------
	let fixing = $state<string | null>(null);
	let said = $state<Record<string, { ok: boolean; text: string }>>({});
	let again: ReturnType<typeof setTimeout> | null = null;

	/** The finding whose remedy is to restart Wrennie, while that is being asked about. */
	let restartFor = $state<CheckItem | null>(null);

	async function fix(item: CheckItem, sure = false) {
		if (!item.fix) return;
		// Restarting Wrennie takes the app away for a moment, so it asks first.
		if (item.fix.name === 'restart-wrennie' && !sure) {
			restartFor = item;
			return askPower('restart');
		}
		fixing = item.key;
		try {
			const answered = await api.fix(item.fix.name);
			if (item.fix.name === 'restart-wrennie') connectivity.expect('wrennie');
			said = { ...said, [item.key]: { ok: true, text: answered.said } };
			// What was asked for happens within a few seconds: look again once it has.
			if (again) clearTimeout(again);
			if (item.fix.name !== 'restart-wrennie') again = setTimeout(() => Promise.all([refresh(), refreshCheckup()]), 5000);
		} catch (e) {
			said = { ...said, [item.key]: { ok: false, text: e instanceof ApiError ? e.message : 'That didn’t work. Try again.' } };
		} finally {
			fixing = null;
		}
	}

	// -- restarting Wrennie, restarting or shutting down the computer --------------------------------------
	type PowerAction = 'restart' | 'reboot' | 'shutdown';
	const POWER: Record<PowerAction, { title: string; action: string; what: string; said: string; danger?: boolean }> = {
		restart: {
			title: 'Restart Wrennie?',
			action: 'Restart Wrennie',
			what: 'Wrennie will stop for about half a minute and then start again. You won’t lose anything.',
			said: 'Wrennie is restarting. This page will come back in about half a minute.'
		},
		reboot: {
			title: 'Restart the computer?',
			action: 'Restart it',
			what: 'The station will be offline for a minute or two. It starts listening again automatically.',
			said: 'The computer is restarting. Wrennie will be back in a minute or two.'
		},
		shutdown: {
			title: 'Shut the computer down?',
			action: 'Shut down',
			what: 'The station won’t listen again until someone turns the computer back on. To turn on a Raspberry Pi, unplug it and plug it back in. Wait for the green light to stop blinking before you unplug it.',
			said: 'The computer is shutting down. Give it a minute before unplugging it.',
			danger: true
		}
	};
	let powerAsk = $state<PowerAction>('restart');
	let powerOpen = $state(false);
	let powerNote = $state<string | null>(null);

	function askPower(action: PowerAction) {
		powerAsk = action;
		powerOpen = true;
	}
	// A dialog closed without going ahead forgets which finding asked for it.
	$effect(() => {
		if (!powerOpen && !busy) restartFor = null;
	});
	async function power() {
		// Asked for by one of the check-up's findings: what came of it is said beside that finding.
		if (restartFor) {
			busy = true;
			await fix(restartFor, true);
			busy = false;
			powerOpen = false;
			return;
		}
		busy = true;
		try {
			await api.power(powerAsk);
			connectivity.expect(powerAsk === 'restart' ? 'wrennie' : powerAsk === 'reboot' ? 'computer' : null);
			powerNote = POWER[powerAsk].said;
		} catch (e) {
			powerNote = e instanceof Error ? e.message : String(e);
		} finally {
			busy = false;
			powerOpen = false;
		}
	}
	/** What came of the last thing asked, when it wasn't done (said for a few minutes). */
	const refused = $derived.by(() => {
		const last = system?.helper.last;
		return last && !last.ok && last.message && now - last.at_utc_ms < 10 * 60_000 ? last.message : null;
	});

	// -- software ----------------------------------------------------------------------------------------
	const software = $derived(station.software);
	let updateNote = $state<string | null>(null);
	let checking = $state(false);

	async function update() {
		updateNote = null;
		try {
			station.software = await api.requestUpdate();
			connectivity.sawUpdating(station.software.updating ?? null);
			window.scrollTo({ top: 0, behavior: 'smooth' }); // (where every page says that it is being installed)
		} catch (e) {
			updateNote = e instanceof Error ? e.message : String(e);
		}
	}
	async function checkNow() {
		checking = true;
		updateNote = null;
		try {
			station.software = await api.checkForUpdate();
		} catch (e) {
			updateNote = e instanceof Error ? e.message : String(e);
		} finally {
			checking = false;
			now = Date.now();
		}
	}
	/** Whether the looks for a newer version have failed for long enough (a week) to be worth seeing to. */
	const lookFailing = (since: number | null | undefined) => !!since && Date.now() - since >= 7 * 24 * 3600 * 1000;
	const softwareLine = $derived.by(() => {
		const s = software;
		if (!s) return '';
		const going = connectivity.updating;
		if (going?.stage === 'installing')
			return `${going.version ? `Wrennie ${going.version}` : 'An update'} is being installed. The station will restart automatically when it’s ready.`;
		const latest = s.latest;
		let line: string;
		if (latest.available) {
			line = `Wrennie ${latest.version} is out.`;
			if (!s.installed) line += ' This station wasn’t set up with Wrennie’s installer, so you’ll need to update it the way you installed it.';
			else if (s.restore_waits) line += ' You chose to restore a backup, so finish or cancel the restore in Settings → Backups first.';
			else if (s.automatic && !s.failed_here) line += s.held ? ' The station will install it overnight, once it has been out for a day.' : ' The station will install it tonight.';
		} else if (latest.error && latest.checked_utc_ms)
			line = `The station couldn’t check for updates ${whenWord(latest.checked_utc_ms)}. ${latest.error} It will try again tonight.`;
		else if (latest.none_out && latest.checked_utc_ms) line = `No updates yet. No release has been published (checked ${whenWord(latest.checked_utc_ms)}).`;
		else if (latest.checked_utc_ms) line = `This is the newest version (checked ${whenWord(latest.checked_utc_ms)}).`;
		else line = s.check ? 'The station checks for updates every night.' : 'The station isn’t checking for updates.';
		if (s.status?.state === 'rolled back')
			line +=
				` The last update, to ${s.status.version}, ${s.status.why === 'sound' ? 'didn’t get any sound from your microphone or camera' : 'didn’t start properly'}, so the station went back to the old version.` +
				(s.status.old_too ? ' That one didn’t get any sound either, so the update isn’t the cause.' : '');
		else if (s.status?.state === 'failed') line += ` The last update didn’t happen: ${s.status.error ?? 'no reason given'}`;
		if (latest.available && s.installed && s.automatic && s.failed_here)
			line += ` The station won’t install ${latest.version} again by itself, but you can try it again with the button below.`;
		return line;
	});

	// -- the computer --------------------------------------------------------------------------------------
	let copied = $state<'done' | 'by-hand' | null>(null);
	async function copyVersions() {
		if (!system) return;
		copied = (await copyText(system.versions)) ? 'done' : 'by-hand';
		if (copied === 'done') setTimeout(() => (copied = null), 2500);
	}

	function powerWord(p: NonNullable<SystemInfo['power']>): string {
		if (p.now.includes('under_voltage')) return 'Not enough power';
		if (p.now.length) return 'Slowed down right now';
		if (p.since_start.includes('under_voltage')) return 'Low power earlier';
		return p.since_start.length ? 'Slowed down earlier' : 'Steady';
	}

	/** When Insights were last worked out in the background, and whether that went well. */
	function insightsLine(h: Health): string {
		const job = h.jobs.items.find((j) => j.name === 'snapshot');
		if (!job?.last_run_utc_ms) return h.jobs.running ? 'Calculating for the first time' : 'Calculated when you open Insights';
		const when = `Updated ${ago(Math.max(0, Math.round((now - job.last_run_utc_ms) / 1000)))}`;
		if (job.last_status === 'failed') return `${when}; the last try failed`;
		return h.jobs.running ? when : `${when}; background work is paused`;
	}

	/** Everything that goes out to the internet, in one line. */
	function leaving(photosOn: boolean, targets: { name: string; kind: string; enabled: boolean }[]): string {
		const on = targets.filter((t) => t.enabled);
		const parts = [];
		if (photosOn) parts.push('photo look-ups on Wikipedia');
		if (settings?.weather) parts.push('weather look-ups on Open-Meteo');
		const alerts = on.filter((t) => t.kind !== 'birdweather');
		if (alerts.length) parts.push(`alerts to ${alerts.map((t) => t.name).join(', ')}`);
		if (on.some((t) => t.kind === 'birdweather')) parts.push('birds shared on BirdWeather');
		const line = parts.join('; ');
		return line ? line[0].toUpperCase() + line.slice(1) : 'Nothing';
	}

	// -- the parts people check -----------------------------------------------------------------------------
	type PartKey = 'microphone' | 'birdnet' | 'storage' | 'computer' | 'updates';
	type Fact = { k: string; v: string; href?: string; outside?: boolean };
	type Part = {
		key: PartKey;
		/** Where a search result for this part lands. */
		id?: string;
		icon: IconName;
		title: string;
		state: string;
		note: string;
		tone: Tone;
		bar?: number;
		facts: Fact[];
		more?: { href: string; label: string };
	};

	/** Which of the check-up's findings are about which part. */
	const ABOUT: Record<PartKey, (item: CheckItem) => boolean> = {
		microphone: (i) => i.key.startsWith('source:') || (i.key === 'listening' && i.state === 'problem'),
		birdnet: (i) => i.key === 'birdnet',
		storage: (i) => i.key === 'disk',
		computer: (i) => ['clock', 'temperature', 'power', 'memory'].includes(i.key),
		updates: (i) => i.key === 'software' || i.key === 'background'
	};

	/** A part never says it is well while the check-up says otherwise of it. */
	function checked(part: Part): Part {
		const about = found.filter(ABOUT[part.key]);
		if (!about.length) return part;
		const worst: Tone = about.some((i) => i.state === 'problem') ? 'problem' : 'look';
		if (part.tone === 'ok') return { ...part, tone: worst, state: worst === 'problem' ? 'Needs attention' : 'Worth a look', note: about.map((i) => i.title).join(', ') };
		return WORST[worst] < WORST[part.tone] ? { ...part, tone: worst } : part;
	}

	const parts = $derived.by((): Part[] => {
		if (!health || !settings) return [];
		const h = health;
		const s = settings;
		const running = h.status === 'ok';
		const held = h.status === 'paused';
		const out: Part[] = [];

		// The microphone, and the listening that depends on it.
		const speed: Fact[] = engine?.inference_ms ? [{ k: 'Model speed', v: `${engine.inference_ms} ms per 3-second window` }] : [];
		const heard: Fact[] = mic
			? [
					{ k: 'Input', v: `${mic.name} · ${mic.kind === 'alsa' ? 'sound card' : mic.kind}` },
					{
						k: 'State',
						// The engine's last report says nothing about now once it has stopped reporting.
						v: !running
							? h.status === 'degraded'
								? 'Unknown right now'
								: 'Not listening'
							: mic.state === 'running'
								? silent(mic)
									? `Connected, only silence for ${silentFor(mic.silent_minutes!)}`
									: 'Capturing'
								: mic.state === 'starting'
									? 'Starting…'
									: mic.message || mic.state
					},
					{ k: 'Audio skipped', v: mic.dropped_seconds > 0 ? `${mic.dropped_seconds} seconds` : 'None' },
					{ k: 'Reconnects', v: mic.restarts ? number(mic.restarts) : 'None' }
				]
			: [{ k: 'Inputs', v: s.sources.length ? s.sources.map((x) => x.name).join(', ') : 'None set up yet' }];
		const listening: Fact[] =
			h.status === 'waiting' && engine
				? [
						{ k: 'Waiting for', v: engine.waiting === 'runtime' ? 'The software that runs BirdNET' : 'BirdNET to be downloaded' },
						{ k: 'Waiting since', v: ago(Math.max(0, Math.round((now - engine.started_utc_ms) / 1000))) }
					]
				: held
					? [
							{
								k: 'Paused',
								v:
									pause?.by === 'sources'
										? 'Every microphone and stream is off'
										: pause?.by === 'none'
											? 'No microphone or stream is set up'
											: untilText(pause?.until_utc_ms ?? null).replace(/^u/, 'U')
							}
						]
					: engine
						? [
								{ k: 'Listening since', v: running ? `${sinceWord(engine.started_utc_ms).replace(/^y/, 'Y')} (${span(now - engine.started_utc_ms)})` : '—' },
								{ k: 'Delay behind real time', v: mic && running ? `About ${Math.max(1, Math.round(mic.lag_seconds + 1.5))} seconds` : '—' }
							]
						: [{ k: 'Engine', v: 'Not started on this station yet' }];
		const micState = connectivity.restarting
			? 'Restarting…'
			: !running
			? held
				? 'Paused'
				: h.starting
					? 'Starting…'
				: h.status === 'degraded'
					? 'Not reporting'
					: h.status === 'waiting'
						? 'Waiting'
						: 'Off'
			: mic && silent(mic)
				? 'Only silence'
				: !mic || mic.state === 'running'
					? mic && mic.dropped_seconds > 0
						? 'Some gaps'
						: 'Healthy'
					: mic.state === 'starting'
						? 'Starting…'
						: 'Trouble';
		out.push({
			key: 'microphone',
			icon: 'mic',
			title: 'Microphone',
			state: micState,
			note: mic ? mic.name : s.sources.length ? s.sources.map((x) => x.name).join(', ') : 'None set up yet',
			tone:
				micState === 'Healthy'
					? 'ok'
					: micState === 'Some gaps'
						? 'look'
						: micState === 'Trouble' || micState === 'Only silence' || micState === 'Not reporting'
							? 'problem'
							: 'off',
			facts: [...heard, ...listening],
			more: { href: '/station/settings/listening', label: 'Listening settings' }
		});

		// BirdNET, and how it is asked to listen.
		const only = engine?.rules?.only ?? 0;
		const never = engine?.rules?.never ?? 0;
		// (What is listening right now, by its name; and which build of it, when it is the light one.)
		const with_ = engine?.model;
		const model = !with_
			? modelName(s.detection.model, s.detection.model_size)
			: with_.name.toLowerCase() === 'birdnet' && with_.version === '3.0'
				? modelName('birdnet-3.0', with_.size)
				: with_.name.toLowerCase() === 'birdnet'
					? `BirdNET ${with_.version}`
					: `${with_.name} ${with_.version}`;
		out.push({
			key: 'birdnet',
			icon: 'sparkle',
			title: 'BirdNET',
			state: h.status === 'waiting' ? 'Not ready yet' : s.detection.model === 'fake' ? 'Demo model' : model,
			note: h.status === 'waiting' ? 'Listening starts when it’s ready' : engine?.inference_ms ? `${engine.inference_ms} ms to score 3 seconds of sound` : 'Scores every 3 seconds of sound',
			tone: h.status === 'waiting' ? 'problem' : 'ok',
			facts: [
				{ k: 'Model', v: model },
				// (Nobody should take the light build for the full one: what it is, and where the choice is.)
				...(model.endsWith('light version')
					? [{ k: 'Light version', v: 'Smaller and faster than the full version, but a little less certain. You can change it in Settings → Advanced' }]
					: []),
				...speed,
				{ k: 'Minimum score', v: fixed(s.detection.min_conf, 2) },
				{ k: 'Unlikely birds', v: s.detection.aside_under > 0 ? 'Set aside, not counted' : 'Counted like any other' },
				...(only || never ? [{ k: 'Which birds', v: only ? `Listening only for ${plural(only, 'bird')}` : `${plural(never, 'bird')} never listened for` }] : []),
				{ k: 'Checks for birds', v: `Every ${s.detection.hop_seconds} s` }
			],
			more: h.status === 'waiting' ? { href: '/station/settings/advanced#files-title', label: 'The BirdNET model' } : { href: '/station/settings/detection', label: 'Detection settings' }
		});

		// Storage.
		const used = h.disk.used_percent;
		// Short of the room the station keeps free: new recordings wait (or old ones are thinned).
		const low = h.disk.low;
		// (The old app runs the station, and keeps the disk nearly full on purpose: nothing is wrong.)
		const theirs = low && h.disk.theirs;
		const keeping = engine?.recordings?.keeping ?? !(low && h.disk.when_full === 'stop');
		out.push({
			key: 'storage',
			icon: 'storage',
			title: 'Storage',
			state: low && !theirs ? 'Short of room' : `${Math.round(used)}% used`,
			note: theirs ? `${bytes(h.disk.free_bytes)} free, which is normal while ${old} runs the station` : `${bytes(h.disk.free_bytes)} free`,
			tone: theirs ? 'ok' : low ? 'problem' : used >= 90 ? 'look' : 'ok',
			bar: used,
			facts: [
				{ k: 'Free space', v: bytes(h.disk.free_bytes) },
				h.clips.count
					? { k: 'Recordings', v: `${plural(h.clips.count, 'recording')} · ${bytes(h.clips.bytes)}`, href: '/recordings' }
					: { k: 'Recordings', v: 'None kept yet' },
				{
					k: 'New recordings',
					v: !keeping ? `Not saved until ${bytes(h.disk.min_free_bytes)} is free. Detections continue` : low ? 'Saved. Old ones are being removed to make space' : 'Kept'
				},
				{ k: 'Recordings saved as', v: s.storage.clip_codec === 'opus' ? 'Opus (small, high quality)' : s.storage.clip_codec.toUpperCase() },
				{ k: 'Database', v: `${number(h.database.events)} detections · ${bytes(h.database.size_bytes)}` }
			],
			more: { href: '/station/settings/recordings', label: 'Recordings settings' }
		});

		// The computer under it all.
		if (system) {
			const c = system;
			const sagging = !!c.power?.now.includes('under_voltage');
			const hot = c.temperature_c !== null && c.temperature_c >= 80;
			const warm = c.temperature_c !== null && c.temperature_c >= 70;
			const up = c.uptime_s !== null ? span(c.uptime_s * 1000) : null;
			const heat = c.temperature_c !== null ? `${degrees(c.temperature_c)}${tempUnit()}` : null;
			const facts: Fact[] = [];
			if (c.machine) facts.push({ k: 'Computer', v: c.machine });
			facts.push({ k: 'Runs on', v: c.os });
			if (c.load && c.processors) facts.push({ k: 'Processor', v: `${Math.min(100, Math.round((100 * c.load[0]) / c.processors))}% busy` });
			if (c.memory) facts.push({ k: 'Memory', v: `${bytes(c.memory.available_bytes)} free of ${bytes(c.memory.total_bytes)}` });
			if (heat) facts.push({ k: 'Temperature', v: heat });
			if (c.power) facts.push({ k: 'Power', v: powerWord(c.power) });
			if (up) facts.push({ k: 'Running for', v: up });
			if (c.clock.synced !== null) facts.push({ k: 'Clock', v: c.clock.synced ? 'Set automatically' : 'Not set automatically' });
			facts.push({ k: 'Name on the network', v: c.hostname });
			if (c.addresses.length) facts.push({ k: c.addresses.length === 1 ? 'Address' : 'Addresses', v: c.addresses.map((a) => a.address).join(' · ') });
			out.push({
				key: 'computer',
				id: 'system',
				icon: 'cpu',
				title: 'The computer',
				state: sagging ? 'Low power' : hot ? 'Running hot' : warm ? 'Warm' : 'Running well',
				note: [heat, up ? `up ${up}` : null].filter(Boolean).join(' · ').replace(/^u/, 'U') || c.machine || c.os,
				tone: sagging || hot ? 'problem' : warm ? 'look' : 'ok',
				facts
			});
		}

		// The software, and (for whoever runs the station) keeping it up to date.
		const sw = admin ? software : null;
		const latest = sw?.latest;
		const version = sw?.version ?? h.version;
		const stumbled = sw?.status?.state === 'rolled back' || sw?.status?.state === 'failed';
		out.push({
			key: 'updates',
			id: 'software',
			icon: 'refresh',
			title: admin ? 'Updates' : 'Software',
			state: !sw
				? `Wrennie ${version}`
				: connectivity.updating
					? connectivity.updating.stage === 'installing' ? `Installing ${connectivity.updating.version ?? 'an update'}` : 'Finishing…'
				: latest?.available
					? `${latest.version} is out`
					: stumbled
						? 'The last one failed'
						: latest?.error && latest.checked_utc_ms
							? 'Couldn’t check'
							: latest?.checked_utc_ms
								? 'Up to date'
								: sw.check
									? 'Checks every night'
									: 'Not checking',
			note: !sw ? 'The version running here' : `Running ${version}${latest?.checked_utc_ms ? ` · last update check ${whenWord(latest.checked_utc_ms).replace(/^on /, '')}` : ''}`,
			// A look that didn't work is said here, and is something to see to only once the looks
			// have failed for a week: one night without the internet isn't.
			tone: stumbled || (latest?.error && !latest.available && lookFailing(latest.failing_since_utc_ms)) ? 'look' : 'ok',
			facts: [
				{ k: 'Version', v: h.version },
				{ k: 'Insights', v: insightsLine(h) },
				{ k: 'Database format', v: `Schema ${h.database.schema_version}` },
				{ k: 'For developers', v: 'API reference', href: '/api/docs', outside: true }
			],
			more: admin ? { href: '/station/settings/advanced#updates', label: 'Update settings' } : undefined
		});

		// What needs seeing to comes first; the rest keep their places.
		return out.map(checked).sort((a, b) => Math.min(WORST[a.tone], 2) - Math.min(WORST[b.tone], 2));
	});

	let open = $state<PartKey | null>(null);
	let detail = $state<HTMLElement | null>(null);
	const shown = $derived(parts.find((p) => p.key === open) ?? null);

	async function show(key: PartKey) {
		open = open === key ? null : key;
		if (!open) return;
		await tick();
		detail?.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
	}
	// A link to the computer or the software (a search result, "Show me" in what's new, an address
	// opened from outside) lands on its part, with the details open. Arriving from another page is a
	// navigation; opened straight at this address, the page is put up after the app has asked who is
	// looking, when that first navigation is over, so it looks at the address itself.
	function land(hash: string) {
		if (hash === '#system') open = 'computer';
		else if (hash === '#software') open = 'updates';
	}
	onMount(() => land(location.hash));
	afterNavigate(({ to }) => land(to?.url.hash ?? ''));

	const privacy = $derived.by((): Fact[] => {
		if (!settings) return [];
		return [
			{ k: 'Voices', v: settings.detection.privacy_threshold > 0 ? 'Left out of recordings when it hears them' : 'Speech filter off' },
			{ k: 'Live listening', v: settings.live_audio ? 'On, for people signed in and links that allow it' : 'Off' },
			{ k: 'Sign-in', v: access ? `${plural(access.people, 'person', 'people')} can sign in` : 'Everyone signs in; visitors need a link' },
			...(access ? [{ k: 'Share links', v: access.links ? `${number(access.links)} working` : 'None' }] : []),
			...(outward ? [{ k: 'Leaves the station', v: leaving(settings.photos, outward) }] : [])
		];
	});
</script>

<svelte:head><title>Station · Wrennie</title></svelte:head>

<header class="page-top">
	<div>
		<h1 class="page-title">{station.info?.name || 'Station'}</h1>
		<p class="lede">See how the station is doing, and find its tools and settings.</p>
	</div>
	{#if admin}
		<div class="page-tools" role="group" aria-label="Station tools">
			<a class="btn btn-line" href="/station/checkup"><Icon name="shield" size={17} />Run a check-up</a>
			<a class="btn btn-line" href="/station/logs"><Icon name="journal" size={17} />Logs</a>
			<a class="btn btn-line" href="/station/sound-check"><Icon name="mic" size={17} />Sound check</a>
		</div>
	{/if}
</header>

{#if error && !health && connectivity.restarting}
	<section class="card answer off" aria-labelledby="answer-title">
		<div class="say">
			<span class="sign" aria-hidden="true"><Icon name="refresh" size={30} weight={2.2} /></span>
			<div class="words">
				<h2 class="headline" id="answer-title">Restarting…</h2>
				<p>{connectivity.restarting.opens}</p>
			</div>
		</div>
	</section>
{:else if error && !health}
	<section class="card answer problem" aria-labelledby="answer-title">
		<div class="say">
			<span class="sign" aria-hidden="true"><Icon name="alert" size={30} weight={2} /></span>
			<div class="words">
				<h2 class="headline" id="answer-title">The station isn’t answering.</h2>
				<p>
					{connectivity.down
						? 'Nothing here can be checked until it does. Make sure it’s switched on and that this device is on the same network: this page fills in by itself the moment the station answers.'
						: `It said: ${error}`}
				</p>
			</div>
		</div>
	</section>
{:else if !ready || !health || !settings}
	<div class="skeleton" style="height: 124px; border-radius: 20px" aria-hidden="true"></div>
	<div class="parts" aria-hidden="true">
		{#each Array(5) as _, i (i)}<div class="skeleton" style="height: 158px; border-radius: 20px"></div>{/each}
	</div>
{:else}
	<section class="card answer {answer.tone}" aria-labelledby="answer-title">
		<div class="say">
			<span class="sign" aria-hidden="true"><Icon name={answer.icon} size={answer.icon === 'pause' ? 24 : 30} weight={2.2} /></span>
			<div class="words">
				<h2 class="headline" id="answer-title">{answer.title}</h2>
				<p class="status">{answer.line}</p>
				{#if toolNote}
					<p class="tool-note" role="status">{toolNote}</p>
				{:else if pause?.by === 'pause' && health.status !== 'paused'}
					<p class="tool-note" role="status">Listening is paused {untilText(pause.until_utc_ms)}, even if the station restarts.</p>
				{/if}
				{#if lead && said[lead.key]}<p class="tool-note" class:failed={!said[lead.key].ok} role="status">{said[lead.key].text}</p>{/if}
			</div>
			{#if admin && !connectivity.restarting}
				<div class="controls" id="tools" role="group" aria-label="Looking after the station">
					{#if pause?.by === 'pause'}
						<button class="btn btn-ink" type="button" onclick={resume} disabled={busy}><Icon name="play" size={14} />Listen again</button>
					{:else if pause?.by === 'sources'}
						<a class="btn btn-ink" href="/station/settings/listening"><Icon name="mic" size={16} />Turn a microphone on</a>
					{:else if pause?.by === 'none'}
						<a class="btn btn-ink" href="/station/settings/listening"><Icon name="mic" size={16} />Add a microphone or stream</a>
					{:else}
						<button class="btn btn-line" type="button" onclick={() => (pauseOpen = true)} disabled={busy}><Icon name="pause" size={14} />Pause listening</button>
					{/if}
					{#if health.status === 'ok'}
						<button class="btn btn-line" type="button" onclick={() => (restartOpen = true)} disabled={busy}><Icon name="refresh" size={16} />Restart listening</button>
					{/if}
					<!-- What the check-up offers for a station that isn't listening, beside the page's own. -->
					{#if lead?.fix && lead.fix.name !== 'resume'}
						<button class="btn btn-line" type="button" onclick={() => fix(lead)} disabled={busy || fixing !== null}>
							{fixing === lead.key ? 'Working…' : lead.fix.label}
						</button>
					{/if}
					{#if lead?.link && !pause}
						<a class="btn btn-line" href={lead.link.href}>{lead.link.label}<Icon name="arrowRight" size={15} /></a>
					{/if}
				</div>
			{/if}
		</div>

		{#if needs.length && !connectivity.restarting}
			<ul class="needs" aria-label="What needs you">
				{#each needs.slice(0, SHOWN) as item (item.key)}
					<li class={item.state}>
						<span class="mark" aria-hidden="true">!</span>
						<div class="what">
							<h3>{item.title}</h3>
							<p>{item.text}</p>
							{#if said[item.key]}<p class="said" class:failed={!said[item.key].ok} role="status">{said[item.key].text}</p>{/if}
						</div>
						{#if item.fix || item.link}
							<span class="actions">
								{#if item.fix}
									<button class="btn btn-ink sm" type="button" onclick={() => fix(item)} disabled={busy || fixing !== null}>
										{fixing === item.key ? 'Working…' : item.fix.label}
									</button>
								{/if}
								{#if item.link}
									<a class="btn btn-quiet sm" href={item.link.href}>{item.link.label}<Icon name="arrowRight" size={14} /></a>
								{/if}
							</span>
						{/if}
					</li>
				{/each}
			</ul>
			{#if needs.length > SHOWN}
				<a class="more-link rest" href="/station/checkup">All {needs.length} in the check-up<Icon name="arrowRight" size={15} /></a>
			{/if}
		{/if}
	</section>

	{#if station.newer && software}
		<div class="notice" role="status">
			<span class="notice-text">
				<strong>Wrennie {station.newer} is out.</strong>
				This station runs {software.version}{software.installed && software.automatic && !software.failed_here && !software.restore_waits ? (software.held ? ', and will install the new one overnight, once it has been out for a day' : ', and will install the new one tonight') : ''}.
			</span>
			<span class="notice-actions">
				{#if software.latest.url}
					<a class="btn btn-quiet sm" href={software.latest.url} target="_blank" rel="noopener noreferrer"><Icon name="external" size={14} />What’s new</a>
				{/if}
				{#if software.installed}
					<button class="btn btn-ink sm" type="button" onclick={update} disabled={software.requested}>
						{software.requested ? 'Update requested' : 'Update now'}
					</button>
				{/if}
				<button class="btn btn-quiet sm" type="button" onclick={() => station.newer && station.putAside(station.newer)}>Not now</button>
			</span>
		</div>
	{/if}

	<div class="parts" role="group" aria-label="The parts of the station">
		{#each parts as p (p.key)}
			<button class="card part {p.tone}" class:on={open === p.key} type="button" id={p.id} aria-expanded={open === p.key} aria-controls="part-detail" onclick={() => show(p.key)}>
				<span class="part-head">
					<span class="part-name"><Icon name={p.icon} size={17} />{p.title}</span>
					<span class="dot" aria-hidden="true"></span>
				</span>
				<span class="part-state">{p.state}</span>
				<span class="part-note">{p.note}</span>
				{#if p.bar !== undefined}
					<span class="bar-track" aria-hidden="true"><i style:width="{p.bar}%"></i></span>
				{/if}
				<span class="part-more">{open === p.key ? 'Hide details' : 'Details'}<Icon name="chevDown" size={14} /></span>
			</button>
		{/each}
	</div>

	{#if shown}
		<section class="card detail" id="part-detail" aria-labelledby="part-title" bind:this={detail}>
			<header class="detail-head">
				<h2 class="section-title" id="part-title">{shown.title}</h2>
				<span class="detail-tools">
					{#if shown.more && admin}<a class="more-link" href={shown.more.href}>{shown.more.label}<Icon name="arrowRight" size={15} /></a>{/if}
					<button class="btn btn-quiet btn-icon sm" type="button" aria-label="Hide the details of {shown.title}" onclick={() => (open = null)}><Icon name="x" size={16} /></button>
				</span>
			</header>
			{#if shown.key === 'updates' && admin}
				<p class="say-line" role="status">
					<strong>Wrennie {software?.version ?? health.version}.</strong>
					{softwareLine}
				</p>
				{#if updateNote}<p class="small-note" role="status">{updateNote}</p>{/if}
				<div class="row-actions">
					{#if connectivity.updating}
						<!-- (Nothing to press while an update is installed.) -->
					{:else if software?.installed && software.latest.available}
						<button class="btn btn-ink" type="button" onclick={update} disabled={software.requested}>
							<Icon name="refresh" size={16} />{software.requested ? 'Update requested' : `Update to ${software.latest.version}`}
						</button>
					{:else}
						<button class="btn btn-line" type="button" onclick={checkNow} disabled={checking || !software}>
							<Icon name="refresh" size={16} />{checking ? 'Looking…' : 'Check for updates'}
						</button>
					{/if}
					<button class="btn btn-quiet" type="button" onclick={() => whatsNew.readAgain()}><Icon name="sparkle" size={16} />What’s new in this version</button>
				</div>
			{:else if shown.key === 'updates'}
				<div class="row-actions">
					<button class="btn btn-quiet" type="button" onclick={() => whatsNew.readAgain()}><Icon name="sparkle" size={16} />What’s new in this version</button>
				</div>
			{/if}
			<dl class="facts">
				{#each shown.facts as f (f.k)}
					<div>
						<dt>{f.k}</dt>
						<dd>
							{#if f.href}<a href={f.href} target={f.outside ? '_blank' : undefined} rel={f.outside ? 'noopener' : undefined}>{f.v}</a>{:else}{f.v}{/if}
						</dd>
					</div>
				{/each}
			</dl>
			{#if shown.key === 'computer' && system}
				<div class="copy">
					<button class="btn btn-line sm" type="button" onclick={copyVersions}>
						<Icon name={copied === 'done' ? 'check' : 'share'} size={14} />{copied === 'done' ? 'Copied' : 'Copy version info'}
					</button>
					<span class="small-note">Copies the version numbers, so you can paste them when you ask for help.</span>
					{#if copied === 'by-hand'}
						<label class="by-hand">
							<span class="small-note">Your browser didn’t allow copying. Select the text here instead:</span>
							<textarea class="code" readonly rows="6" value={system.versions} onfocus={(e) => e.currentTarget.select()}></textarea>
						</label>
					{/if}
				</div>
			{/if}
		</section>
	{/if}

	<div class="lower">
		{#if !auth.guest && auth.can('viewer')}
			<section class="card set" aria-labelledby="settings-title">
				<header class="set-head">
					<h2 class="section-title" id="settings-title">Settings</h2>
					{#if admin}
						<button class="find" type="button" onclick={() => searchUI.show()}><Icon name="search" size={16} />Find a setting</button>
					{/if}
				</header>
				<SettingsList settings={setup} {access} targets={outward} />
			</section>
		{/if}

		<div class="aside">
			{#if admin}
				<section class="card block" aria-labelledby="power">
					<h2 class="section-title" id="power">Restart or shut down</h2>
					{#if helper}
						<p class="say-line">Restarting Wrennie is quick, and you won’t lose anything. Always shut the computer down before you unplug it, to protect its memory card.</p>
						<div class="row-actions">
							<button class="btn btn-line" type="button" onclick={() => askPower('restart')}><Icon name="refresh" size={16} />Restart Wrennie</button>
							<button class="btn btn-line" type="button" onclick={() => askPower('reboot')}>Restart the computer</button>
							<button class="btn btn-danger" type="button" onclick={() => askPower('shutdown')}><Icon name="power" size={16} />Shut down</button>
						</div>
					{:else if system}
						<p class="say-line">
							This station wasn’t set up with Wrennie’s installer, so you can’t restart it from here. Restart Wrennie the way you
							started it.
						</p>
					{/if}
					{#if powerNote}{#if !connectivity.restarting}<p class="small-note" role="status">{powerNote}</p>{/if}{:else if refused}<p class="small-note" role="status">The last request wasn’t carried out: {refused}</p>{/if}
				</section>
			{/if}

			<section class="card block" aria-labelledby="privacy-title">
				<h2 class="section-title" id="privacy-title">Privacy</h2>
				<dl class="kv private">
					{#each privacy as f (f.k)}
						<div><dt>{f.k}</dt><dd class="end">{f.v}</dd></div>
					{/each}
				</dl>
			</section>

			<section class="card block" aria-label="Other ways to see the station">
				<div class="kv ways">
					<div>
						<span class="icon-tile" aria-hidden="true"><Icon name="screen" size={20} /></span>
						<span class="way"><strong>Put it on a screen</strong><span>A simple full-screen view for a TV or a spare tablet.</span></span>
						<a class="btn btn-line sm" href="/display">Open display</a>
					</div>
					<!-- (Only while the old app runs beside this one. Once the station has moved, the old app
					     is stopped and its address is this app's own: the link opened Wrennie again.) -->
					{#if settings.classic_url && !auth.me?.moved}
						<div>
							<span class="icon-tile" aria-hidden="true"><Icon name="external" size={20} /></span>
							<span class="way"><strong>{old} (classic)</strong><span>The old app, still running alongside this one.</span></span>
							<a class="btn btn-line sm" href={settings.classic_url} target="_blank" rel="noopener">Open it</a>
						</div>
					{/if}
				</div>
			</section>
		</div>
	</div>

	<section class="card block credits" aria-labelledby="credits-title">
		<h2 class="section-title" id="credits-title">Credits</h2>
		<ul>
			<li>
				Wrennie is made by Zach Waddle, and is free for any noncommercial use under the
				<a href="https://polyformproject.org/licenses/noncommercial/1.0.0" target="_blank" rel="noopener noreferrer">PolyForm Noncommercial License 1.0.0</a>.
			</li>
			{#if settings.detection.model === 'fake'}
				<li>This demo’s birds and weather are made up. A real station identifies birds with BirdNET and gets its weather from Open-Meteo:</li>
			{/if}
			<li>
				Birds are identified by <a href="https://birdnet.cornell.edu/" target="_blank" rel="noopener noreferrer">BirdNET</a>, made by the K. Lisa
				Yang Center for Conservation Bioacoustics at the Cornell Lab of Ornithology and Chemnitz University of Technology.
				Its BirdNET+ V3.0 model is used unchanged under the
				<a href="https://www.apache.org/licenses/LICENSE-2.0" target="_blank" rel="noopener noreferrer">Apache License 2.0</a>. Wrennie is
				not made or endorsed by the BirdNET team.
			</li>
			<li>
				Weather data by <a href="https://open-meteo.com/" target="_blank" rel="noopener noreferrer">Open-Meteo.com</a>, under
				<a href="https://creativecommons.org/licenses/by/4.0/" target="_blank" rel="noopener noreferrer">CC BY 4.0</a>.
			</li>
			<li>
				Bird photos come from Wikipedia and Wikimedia Commons, each credited to its author under its own license. The sentence or two about each
				bird is the opening of its Wikipedia article, under
				<a href="https://creativecommons.org/licenses/by-sa/4.0/" target="_blank" rel="noopener noreferrer">CC BY-SA 4.0</a>, with a link to the article beside it.
			</li>
			<li>Type: Instrument Sans, Newsreader and DM Mono, under the SIL Open Font License. Wrennie is also built with open-source software, each under its own license.</li>
		</ul>
	</section>
{/if}

<ConfirmDialog bind:open={pauseOpen} title="Pause listening?" action="Pause listening" {busy} onconfirm={pauseListening}>
	<p>While listening is paused, nothing is recorded or counted. Your earlier detections stay, and you can still use the app.</p>
	<div class="choice" role="radiogroup" aria-label="How long to pause for">
		{#each PAUSES as p (p.value)}
			<label class:on={pauseFor === p.value}>
				<input type="radio" name="pause-for" value={p.value} bind:group={pauseFor} />
				<span><strong>{p.title}</strong><span>{p.text}</span></span>
			</label>
		{/each}
	</div>
</ConfirmDialog>

<ConfirmDialog bind:open={restartOpen} title="Restart listening?" action="Restart listening" {busy} onconfirm={restartListening}>
	<p>
		This stops every microphone and stream and starts them again. The station misses a few seconds of sound, but you won’t lose any detections.
	</p>
	<p>Try this if there’s a problem with the sound, such as a microphone that was unplugged or a stream that stopped.</p>
</ConfirmDialog>

<ConfirmDialog bind:open={powerOpen} title={POWER[powerAsk].title} action={POWER[powerAsk].action} danger={POWER[powerAsk].danger} {busy} onconfirm={power}>
	<p>{POWER[powerAsk].what}</p>
</ConfirmDialog>

<style>
	/* ---- the answer ---- */
	.answer {
		padding: 26px 28px;
	}
	.say {
		display: grid;
		grid-template-columns: auto minmax(0, 1fr) auto;
		align-items: center;
		gap: 16px 22px;
	}
	.sign {
		display: grid;
		place-items: center;
		width: 64px;
		height: 64px;
		border-radius: 50%;
		background: var(--moss-soft);
		color: var(--moss-ink);
	}
	.look .sign {
		background: var(--ember-soft);
		color: var(--ember);
	}
	.problem .sign {
		background: var(--danger-soft);
		color: var(--danger);
	}
	.off .sign {
		background: var(--sunken);
		color: var(--ink-2);
	}
	.answer .headline {
		font-size: clamp(26px, 2.5vw, 34px);
		line-height: 1.1;
	}
	.words p {
		margin-top: 6px;
		max-width: 76ch;
		font-size: 15.5px;
		color: var(--ink-2);
	}
	.words .tool-note {
		font-size: 14px;
		font-weight: 600;
		color: var(--moss-ink);
	}
	.words .tool-note.failed {
		color: var(--danger);
	}
	.controls {
		display: flex;
		justify-content: flex-end;
		flex-wrap: wrap;
		gap: 10px;
	}
	/* What needs someone, under the answer: the only gold and red on the page. */
	.needs {
		list-style: none;
		margin: 22px 0 0;
		padding: 0;
		border-top: 1px solid var(--line);
	}
	.needs li {
		display: grid;
		grid-template-columns: 28px minmax(0, 1fr) auto;
		align-items: start;
		gap: 4px 14px;
		padding: 14px 0;
		border-top: 1px solid var(--line);
	}
	.needs li:first-child {
		border-top: 0;
	}
	.needs li:last-child {
		padding-bottom: 0;
	}
	.mark {
		display: grid;
		place-items: center;
		width: 28px;
		height: 28px;
		border-radius: 50%;
		background: var(--ember-soft);
		color: var(--ember);
		font-size: 14px;
		font-weight: 700;
		line-height: 1;
	}
	.needs .problem .mark {
		background: var(--danger-soft);
		color: var(--danger);
	}
	.what {
		min-width: 0;
	}
	.what h3 {
		font-size: 15px;
		line-height: 28px;
	}
	.what p {
		max-width: 76ch;
		font-size: 14px;
		color: var(--ink-2);
	}
	.what .said {
		margin-top: 4px;
		font-weight: 600;
		color: var(--moss-ink);
	}
	.what .said.failed {
		color: var(--danger);
	}
	.actions {
		display: flex;
		justify-content: flex-end;
		flex-wrap: wrap;
		gap: 8px;
	}
	.rest {
		margin-top: 14px;
	}

	.notice {
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: 12px;
		flex-wrap: wrap;
		margin-top: 16px;
		padding: 12px 16px;
		border-radius: var(--radius);
		background: var(--moss-soft);
		color: var(--moss-ink);
		font-size: 14.5px;
	}
	.notice-actions {
		display: flex;
		gap: 8px;
		flex-wrap: wrap;
	}

	/* ---- the parts people check ---- */
	.parts {
		display: grid;
		grid-template-columns: repeat(5, minmax(0, 1fr));
		gap: 16px;
		margin-top: 20px;
	}
	.part {
		display: flex;
		flex-direction: column;
		min-width: 0;
		padding: 18px 18px 14px;
		color: var(--ink);
		text-align: left;
		transition:
			border-color 0.16s ease,
			box-shadow 0.16s ease;
	}
	.part:hover {
		border-color: var(--line-2);
	}
	.part.on {
		border-color: var(--primary);
		box-shadow: inset 0 0 0 1px var(--primary);
	}
	.part-head {
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: 8px;
		margin-bottom: 14px;
	}
	.part-name {
		display: flex;
		align-items: center;
		gap: 9px;
		min-width: 0;
		font-size: 13.5px;
		font-weight: 600;
		color: var(--ink-2);
	}
	.dot {
		flex: none;
		width: 9px;
		height: 9px;
		margin-right: 4px;
		border-radius: 50%;
		background: var(--moss);
		box-shadow: 0 0 0 4px color-mix(in oklab, var(--moss) 18%, transparent);
	}
	.look .dot {
		background: var(--gold);
		box-shadow: 0 0 0 4px color-mix(in oklab, var(--gold) 26%, transparent);
	}
	.problem .dot {
		background: var(--danger);
		box-shadow: 0 0 0 4px color-mix(in oklab, var(--danger) 18%, transparent);
	}
	.off .dot {
		background: var(--ink-3);
		box-shadow: none;
	}
	.part-state {
		font-size: 22px;
		font-weight: 650;
		line-height: 1.15;
		letter-spacing: -0.02em;
		text-wrap: balance;
	}
	.part.look .part-state {
		color: var(--ember);
	}
	.part.problem .part-state {
		color: var(--danger);
	}
	.part-note {
		margin-top: 4px;
		font-size: 13px;
		line-height: 1.4;
		color: var(--ink-3);
	}
	.part .bar-track {
		display: block;
		margin-top: 12px;
	}
	.part.look .bar-track > i {
		background: var(--gold);
	}
	.part.problem .bar-track > i {
		background: var(--danger);
	}
	.part-more {
		display: inline-flex;
		align-items: center;
		gap: 5px;
		margin-top: auto;
		padding-top: 14px;
		font-size: 13px;
		font-weight: 600;
		color: var(--moss-ink);
	}
	.part-more :global(svg) {
		transition: transform 0.16s ease;
	}
	.part.on .part-more :global(svg) {
		transform: rotate(180deg);
	}

	.detail {
		display: flex;
		flex-direction: column;
		gap: 14px;
		margin-top: 16px;
		padding: 22px 24px;
		scroll-margin: 16px 0 calc(24px + var(--player-room));
		animation: rise 0.2s ease-out;
	}
	.detail-head {
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: 12px;
	}
	.detail-tools {
		display: flex;
		align-items: center;
		gap: 16px;
	}
	.facts {
		display: grid;
		grid-template-columns: repeat(2, minmax(0, 1fr));
		column-gap: 44px;
		margin: 0;
	}
	.facts div {
		display: flex;
		justify-content: space-between;
		gap: 16px;
		padding: 11px 0;
		border-top: 1px solid var(--line);
		font-size: 14px;
	}
	.facts dt {
		flex-shrink: 0;
		color: var(--ink-3);
	}
	.facts dd {
		min-width: 0;
		margin: 0;
		font-weight: 550;
		text-align: right;
		overflow-wrap: anywhere;
	}
	.facts a {
		text-decoration: underline;
	}
	.say-line {
		max-width: 76ch;
		font-size: 14.5px;
		color: var(--ink-2);
	}
	.say-line strong {
		color: var(--ink);
	}
	.small-note {
		font-size: 13px;
		color: var(--ink-3);
	}
	.row-actions {
		display: flex;
		gap: 10px;
		flex-wrap: wrap;
	}
	.copy {
		display: flex;
		align-items: center;
		gap: 10px 14px;
		flex-wrap: wrap;
	}
	.by-hand {
		display: flex;
		flex-direction: column;
		gap: 6px;
		width: 100%;
	}
	.by-hand textarea {
		width: 100%;
		padding: 10px 12px;
		border: 1px solid var(--line-2);
		border-radius: var(--radius-sm);
		background: var(--sunken);
		color: var(--ink);
		font-size: 12.5px;
		line-height: 1.5;
		resize: vertical;
	}

	/* ---- settings, and beside them what is done to the station itself ---- */
	.lower {
		display: grid;
		grid-template-columns: minmax(0, 1.62fr) minmax(0, 1fr);
		align-items: start;
		gap: 20px;
		margin-top: 40px;
	}
	/* (A visitor with a share link has no settings: what is left takes one modest column.) */
	.lower:not(:has(> .set)) {
		grid-template-columns: minmax(0, 560px);
	}
	.set {
		overflow: hidden;
	}
	.set-head {
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: 12px;
		flex-wrap: wrap;
		padding: 20px 22px 10px;
	}
	/* It opens the app's own search, which knows every setting by name. */
	.find {
		display: flex;
		align-items: center;
		gap: 9px;
		height: 40px;
		min-width: 200px;
		padding: 0 16px 0 14px;
		border: 1px solid var(--line-2);
		border-radius: 999px;
		background: var(--surface);
		color: var(--ink-3);
		font-size: 14px;
	}
	.find:hover {
		border-color: var(--ink-3);
		color: var(--ink-2);
	}
	.aside {
		display: grid;
		gap: 20px;
		min-width: 0;
	}
	.block {
		display: flex;
		flex-direction: column;
		gap: 14px;
		padding: 22px 24px;
	}
	.private {
		margin: 0;
	}
	.private > div {
		align-items: baseline;
		padding: 11px 0;
	}
	.private dt {
		flex-shrink: 0;
		font-size: 14px;
		color: var(--ink-3);
	}
	.private dd {
		margin: 0 0 0 auto;
		min-width: 0;
		font-weight: 550;
		color: var(--ink);
	}
	.way {
		display: flex;
		flex-direction: column;
		gap: 1px;
		min-width: 0;
		margin-right: auto;
		font-size: 13px;
		color: var(--ink-3);
	}
	.way strong {
		font-size: 15px;
		font-weight: 650;
		color: var(--ink);
	}
	.credits {
		margin-top: 20px;
	}
	.credits ul {
		display: flex;
		flex-direction: column;
		gap: 6px;
		max-width: 92ch;
		margin: 0;
		padding-left: 18px;
		font-size: 13.5px;
		color: var(--ink-2);
	}
	.credits a {
		font-weight: 600;
		text-decoration: underline;
	}

	/* The choices in the pause dialog: one to a row, the chosen one marked. */
	.choice {
		display: flex;
		flex-direction: column;
		gap: 8px;
	}
	.choice label {
		display: flex;
		align-items: flex-start;
		gap: 12px;
		padding: 12px 14px;
		border: 1px solid var(--line);
		border-radius: var(--radius-sm);
		cursor: pointer;
	}
	.choice label.on {
		border-color: var(--moss);
		background: var(--moss-soft);
	}
	.choice input {
		margin-top: 3px;
		accent-color: var(--moss);
	}
	.choice label > span {
		display: flex;
		flex-direction: column;
		gap: 2px;
	}
	.choice strong {
		color: var(--ink);
	}

	@media (max-width: 1180px) {
		.part {
			padding: 16px 14px 12px;
		}
		.part-state {
			font-size: 19px;
		}
	}
	@media (max-width: 1000px) {
		.lower {
			grid-template-columns: minmax(0, 1fr);
		}
	}
	@media (max-width: 860px) {
		/* Two to a row, and the last one the width of both, so none stands alone. */
		.parts {
			grid-template-columns: repeat(2, minmax(0, 1fr));
			gap: 12px;
		}
		.part:last-child {
			grid-column: 1 / -1;
		}
		.say {
			grid-template-columns: auto minmax(0, 1fr);
		}
		.controls {
			grid-column: 1 / -1;
			justify-content: flex-start;
		}
		.facts {
			grid-template-columns: minmax(0, 1fr);
		}
	}
	@media (max-width: 560px) {
		.answer {
			padding: 20px 18px;
		}
		.say {
			gap: 14px;
		}
		.sign {
			width: 48px;
			height: 48px;
		}
		.controls .btn {
			flex: 1 1 calc(50% - 5px);
		}
		.needs li {
			grid-template-columns: 28px minmax(0, 1fr);
		}
		.needs .actions {
			grid-column: 2;
			justify-content: flex-start;
			margin-top: 6px;
		}
		.detail,
		.block {
			padding: 18px;
		}
		.find {
			min-width: 0;
			height: 44px;
		}
		.ways > div {
			flex-wrap: wrap;
		}
		/* A thumb's worth of button on a phone. */
		.needs .btn.sm,
		.detail .btn.sm,
		.notice .btn.sm,
		.ways .btn.sm {
			height: 44px;
		}
		.detail .btn-icon.sm {
			width: 44px;
		}
	}
</style>
