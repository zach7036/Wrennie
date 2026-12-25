<script lang="ts">
	/**
	 * One detection: what it is and when, its recording, what the station heard and how surely,
	 * whether it counts and why, and what can be done with it (answer, say it's a different bird,
	 * add a note, download, share, pin, delete). Alert links land here.
	 */
	import { goto } from '$app/navigation';
	import { page } from '$app/state';
	import { tick } from 'svelte';
	import BirdArt from '$components/BirdArt.svelte';
	import BirdPicker from '$components/BirdPicker.svelte';
	import DeleteChoice from '$components/DeleteChoice.svelte';
	import Icon, { type IconName } from '$components/Icon.svelte';
	import Meter from '$components/Meter.svelte';
	import PlayButton from '$components/PlayButton.svelte';
	import Spectrogram from '$components/Spectrogram.svelte';
	import { activity } from '$lib/activity.svelte';
	import { api, ApiError, requestId, type DetectionPage, type FoundBird, type NoReason, type Note } from '$lib/api';
	import { auth } from '$lib/auth.svelte';
	import { copyText } from '$lib/copy';
	import { ago, dayWord, fixed, longDate, plural, shortDate, time, timeSeconds, weekdayDate } from '$lib/format';
	import { nowPlaying } from '$lib/nowplaying.svelte';
	import { player } from '$lib/player.svelte';
	import { station } from '$lib/station.svelte';
	import { aBird, COUNTS_ONCE, STILL_YES } from '$lib/text';
	import { degrees, tempUnit, weatherWord, windSpeed } from '$lib/weather';
	import { oldApp } from '$lib/oldapp';

	// The app this station came from, by the name its owner knows (BirdNET is the model).
	const old = $derived(oldApp());

	const id = $derived(Number(page.params.id));
	let d = $state<DetectionPage | null>(null);
	let missing = $state(false);
	let error = $state<string | null>(null);
	let busy = $state(false);
	/** What was just done, with how to take it back. */
	let said = $state<{ text: string; undo?: () => Promise<void> } | null>(null);
	let pickerOpen = $state(false);
	/** "No, another bird" was pressed: which one is asked. */
	let which = $state(false);
	/** An answered detection's question is open again: "Change your answer" was pressed. */
	let changing = $state(false);
	/** The answer given on this visit to the page, which "Undo" takes back. */
	let given = $state<number | null>(null);
	/** That answer was a yes to one the sound check had labelled: what became of the label is said. */
	let unlabelled = $state(false);
	/** The heading of the question, or of the answer in its place: the reader is brought to it as they change. */
	let askTitle = $state<HTMLElement | null>(null);
	/** Where it is asked: brought into view when it opens below the window's foot. */
	let asked = $state<HTMLElement | null>(null);
	$effect(() => {
		if (which && asked) asked.scrollIntoView({ block: 'nearest' });
	});
	let deleteOpen = $state(false);
	// A note being written, and the ones written here since the page was opened.
	let noteOpen = $state(false);
	let noteText = $state('');
	let noteField = $state<HTMLTextAreaElement | null>(null);
	let written = $state<Note[]>([]);

	const tz = $derived(station.tz);
	const e = $derived(d?.event ?? null);
	const canAnswer = $derived(auth.can('member'));
	const canDelete = $derived(auth.can('admin'));

	async function load(which: number) {
		// (Gone on to another detection meanwhile: this one's page would stand under the other's address,
		// and an answer given to what it shows would be the other's.)
		const moved = () => which !== id;
		try {
			const got = await api.detection(which);
			if (moved()) return;
			d = got;
			nowPlaying.named(which, got.event);
			missing = false;
			error = null;
		} catch (err) {
			if (moved()) return;
			if (err instanceof ApiError && err.status === 404) missing = true;
			else error = err instanceof Error ? err.message : String(err);
		}
	}

	$effect(() => {
		d = null;
		said = null;
		noteOpen = false;
		which = false;
		changing = false;
		given = null;
		unlabelled = false;
		written = [];
		if (Number.isFinite(id)) load(id);
		else missing = true;
	});

	// Whether it counts, and why, in the words the rest of the app uses.
	const standing = $derived.by((): { chip: string; cls: string; icon?: IconName; why: string } | null => {
		if (!d || !e) return null;
		const flags = e.flags;
		if (d.original)
			return {
				chip: 'You identified it',
				cls: 'chip-moss',
				icon: 'check',
				why: d.counted_in
					? `BirdNET called this ${aBird(d.original.common_name)}. You said it was ${aBird(e.common_name)}, which has its own detection at that moment (${timeSeconds(d.counted_in.start_utc_ms, tz)}). That one counts, so this one isn’t counted again.`
					: `BirdNET called this ${aBird(d.original.common_name)}. You said it was ${aBird(e.common_name)}, so it counts as one.`
			};
		if (e.status === 'verified') return { chip: 'You said yes', cls: 'chip-moss', icon: 'check', why: 'You listened and confirmed it, so it counts.' };
		if (e.status === 'rejected') return { chip: 'You said no', cls: 'chip-ember', icon: 'x', why: 'You said this wasn’t the bird, so it’s left out of every count. It isn’t deleted.' };
		if (e.status === 'confirmed') {
			if (flags.includes('established')) return { chip: 'Counted', cls: 'chip-moss', why: 'This bird is well established here, so one clear detection is enough to count.' };
			if (flags.includes('birdnetpi_word'))
				return {
					chip: 'Counted',
					cls: 'chip-moss',
					why: `${old} counted this, so it counts here too. It was heard faintly or only once, so Wrennie on its own would have waited to hear more.`
				};
			return { chip: 'Counted', cls: 'chip-moss', why: 'Heard clearly, more than once, so the station counted it.' };
		}
		if (flags.includes('doubted'))
			return { chip: 'Not counted', cls: 'chip-quiet', why: 'This bird is left out at your station (by “Never count this bird”, or by your answers in Review), so nothing of it counts. Its own page can bring it back.' };
		if (flags.includes('under_score'))
			return { chip: 'Not counted', cls: 'chip-quiet', why: 'It scored under this bird’s own score to count from, which was set to hold for earlier detections too. It isn’t deleted: the bird’s own page can count it again, and so does a yes here.' };
		if (flags.includes('out_of_range'))
			return {
				chip: 'Set aside',
				cls: 'chip-quiet',
				why: 'Hardly anyone reports this bird near here at this time of year, so it was set aside: not counted, however sure the sound was. If it really was here, say so in Review, under Set aside.'
			};
		if (flags.includes('less_likely') && (e.hits >= 2 || e.max_conf >= 0.85))
			return { chip: 'Waits for your yes', cls: 'chip-quiet', why: 'This bird is only possible here at this time of year and isn’t on your list yet, so it waits in Review for your yes.' };
		return { chip: 'Heard faintly', cls: 'chip-quiet', why: 'Heard too briefly or too faintly to count on its own. It’s kept, and counts once you say yes.' };
	});

	const facts = $derived.by(() => {
		if (!d || !e) return [];
		const out: { k: string; v: string }[] = [];
		out.push({ k: 'When', v: `${weekdayDate(e.start_utc_ms, tz)}, ${timeSeconds(e.start_utc_ms, tz)}` });
		out.push({
			k: 'How sure',
			// (The score is of the bird BirdNET named, whatever a person has said it was since.)
			v: `${e.confidence_word} · best score ${fixed(e.max_conf, 2)}${e.hits > 1 ? `, ${fixed(e.mean_conf, 2)} on average over ${plural(e.hits, 'listen')}` : ''}${d.original ? `, for ${d.original.common_name}` : ''}`
		});
		const sang = Math.max(1, Math.round(d.heard.seconds));
		const kept = e.clip ? Math.round(e.clip.duration_ms / 1000) : 0;
		out.push({ k: 'Heard for', v: `${plural(sang, 'second')}${kept && kept < sang ? `; the recording keeps the clearest ${kept}` : ''}` });
		out.push({ k: 'Heard by', v: d.heard.origin === 'import' ? `${d.heard.source} (brought in from ${old})` : d.heard.source });
		const model = d.heard.model;
		out.push({
			k: 'Identified by',
			v: /^(demo|fake) /.test(model) ? 'The demo’s stand-in for BirdNET' : model.startsWith('birdnet-pi') ? `BirdNET, in ${old}` : model
		});
		if (d.weather && d.weather.temp_c !== null) {
			const sky = weatherWord(d.weather.condition_code);
			out.push({
				k: 'Weather then',
				v: `${degrees(d.weather.temp_c)}${tempUnit()}${sky ? `, ${sky.toLowerCase()}` : ''}${d.weather.wind_ms !== null ? `, wind ${windSpeed(d.weather.wind_ms)}` : ''}`
			});
		}
		return out;
	});

	/** What the sound check thinks, where it thinks this might not be a bird and nobody has said. */
	const doubt = $derived.by(() => {
		const found = d?.sound_check;
		if (!found?.label || !e || e.status === 'verified' || e.status === 'rejected') return null;
		const birdnet = found.reasons.find((r) => r.part === 'birdnet');
		const alike = found.reasons.find((r) => r.part === 'alike');
		return {
			birdnet: birdnet && `BirdNET is surer of ${birdnet.sound ?? 'another sound'} than of the bird${birdnet.score === null ? '' : ` (${Math.round(birdnet.score * 100)} out of 100)`}.`,
			alike: !!alike,
			like: alike?.like ?? null,
			/** Nobody has said yes to one of this bird: there is no real one to hold this against. */
			none: !!alike && !found.real
		};
	});

	const answers = $derived((d?.reviews ?? []).filter((r) => !r.undone));
	const latest = $derived(answers[0] ?? null);
	type Given = NonNullable<typeof d>['reviews'][number];
	/** An answer in words: a no can name another bird, or say it wasn't a wild bird. */
	const words = (r: Given, own = false) =>
		r.verdict === 'no' && r.common_name
			? `No, ${own ? 'it’s ' : ''}${aBird(r.common_name)}`
			: r.reason
				? REASONS[r.reason]
				: VERDICTS[r.verdict];
	/**
	 * The answer that stands, as it is said in the question's place: who heard what, and what came of
	 * it. `settles`: it decides whether this counts, so nothing else on the page needs to say why.
	 */
	const reply = $derived.by((): { title: string; text: string; icon: IconName; settles: boolean } | null => {
		if (!latest || !e) return null;
		const who = latest.by && latest.by !== auth.name ? latest.by : 'You';
		if (d?.original)
			return {
				title: `${who} heard ${aBird(e.common_name)}`,
				text: `This replaces BirdNET’s answer, ${d.original.common_name}. ${d.counted_in ? COUNTS_ONCE : `It counts as ${aBird(e.common_name)} now.`}`,
				icon: 'check',
				settles: true
			};
		if (latest.verdict === 'yes') return { title: `${who} heard ${aBird(e.common_name)}`, text: 'Confirmed, so it counts.', icon: 'check', settles: true };
		if (latest.verdict === 'unsure') return { title: `${who} couldn’t tell`, text: 'Nothing changes.', icon: 'help', settles: false };
		const out = 'It’s left out of every count';
		if (latest.reason === 'not_bird') return { title: `${who} heard no bird at all`, text: `${out}.`, icon: 'x', settles: true };
		if (latest.reason === 'other_bird') return { title: `${who} heard another bird`, text: 'Nobody has said which, so it’s left out of every count.', icon: 'birds', settles: true };
		if (latest.reason === 'not_wild') return { title: `${who} said it isn’t a wild bird`, text: `${out}, with no mark against the bird.`, icon: 'x', settles: true };
		return { title: `${who} said it isn’t ${aBird(e.common_name)}`, text: `${out}.`, icon: 'x', settles: true };
	});
	/** For whoever can answer: the answer stands where the question was, until they change it. */
	const stands = $derived(canAnswer ? reply : null);
	const answered = $derived(changing ? null : stands);

	// Who answered is worth saying only where more than one person does.
	const several = $derived(new Set((d?.reviews ?? []).map((r) => r.by).filter(Boolean)).size > 1);
	// The notes shown: the ones kept with this detection, and the ones written here just now.
	const notes = $derived([...written, ...(d?.notes ?? [])]);

	/** What was just done, said on the page of the detection it was done to and on no other. */
	const say = (at: number, what: typeof said) => {
		if (at === id) said = what;
	};

	async function act(work: (at: number) => Promise<void>) {
		const at = id;
		if (!d || d.event.id !== at) return;
		busy = true;
		try {
			await work(at);
		} catch (err) {
			say(at, { text: err instanceof ApiError ? err.message : 'That didn’t work. Try again.' });
		} finally {
			busy = false;
		}
	}

	/** Take back what was just done. If that doesn't work, it is said, and can be tried again. */
	const takeBack = () => {
		const undo = said?.undo;
		return act(async (at) => {
			try {
				await undo?.();
			} catch (err) {
				say(at, { text: err instanceof ApiError ? err.message : 'That didn’t work. Try again.', undo });
			}
		});
	};

	/**
	 * An answer was given (`review`) or taken back: the page is read again, and what stands in the
	 * question's place now, the answer or the question, is brought before the reader.
	 */
	async function settled(at: number, review: number | null, label = false) {
		await load(at);
		station.refreshReviewCount();
		activity.again();
		if (at !== id) return;
		said = null;
		which = false;
		changing = false;
		given = review;
		unlabelled = label;
		await toQuestion();
	}
	async function toQuestion() {
		await tick();
		askTitle?.focus({ preventScroll: true });
		askTitle?.scrollIntoView({ block: 'nearest' });
	}

	const answer = (verdict: 'yes' | 'no' | 'unsure', reason?: NoReason) =>
		act(async (at) => {
			const labelled = !!doubt && verdict === 'yes';
			const done = await api.review(at, verdict, requestId(), { reason });
			await settled(at, done.review_id, labelled);
		});

	const changeBird = (bird: FoundBird) =>
		act(async (at) => {
			const done = await api.changeBird(at, bird.sci_name, requestId());
			await settled(at, done.review_id);
		});

	const undoAnswer = () =>
		act(async (at) => {
			if (given === null) return;
			await api.undoReview(given);
			await settled(at, null);
		});

	function change(open: boolean) {
		changing = open;
		which = false;
		void toQuestion();
	}

	const pin = () =>
		act(async (at) => {
			if (!e?.clip) return;
			await api.pinRecordings([at], !e.clip.pinned);
			await load(at);
		});

	// Deleting asks first: the detection with its recording, or only the recording.
	const remove = (what: 'detections' | 'recordings') =>
		act(async (at) => {
			if (!e) return;
			deleteOpen = false;
			if (what === 'recordings') {
				const done = await api.deleteRecordings([at]);
				await load(at);
				say(at, {
					text: `Recording deleted; the detection stays and still counts. ${done.days} days to change your mind.`,
					undo: async () => {
						await api.restoreRecordings({ deleted_utc_ms: done.deleted_utc_ms });
						await load(at);
						say(at, { text: 'Recording put back.' });
					}
				});
				return;
			}
			await api.deleteDetections([at]);
			if (at === id) await goto(`/journal/${e.local_date}`);
		});

	async function openNote() {
		noteOpen = true;
		await tick();
		noteField?.focus();
	}

	// The station keeps notes with the bird, each with its day: one written here is the bird's note
	// for the day of this detection.
	const saveNote = (event: SubmitEvent) => {
		event.preventDefault();
		const body = noteText.trim();
		if (!e || !body) return;
		const bird = e;
		return act(async (at) => {
			const note = await api.addNote(bird.species_id, body, bird.local_date);
			if (at !== id) return; // saved, and shown with its own detection
			written = [note, ...written];
			noteText = '';
			noteOpen = false;
			say(at, {
				text: `Note saved. It is kept with the ${bird.common_name}’s notes, under ${shortDate(bird.local_date)}.`,
				undo: async () => {
					await api.deleteNote(note.id);
					written = written.filter((n) => n.id !== note.id);
					say(at, { text: 'Note taken back.' });
				}
			});
		});
	};

	async function share() {
		if (!e) return;
		const url = location.href;
		const copy = async () => {
			said = { text: (await copyText(url)) ? 'Link copied. It opens this page for anyone who can open your station.' : `Copy this link by hand: ${url}` };
		};
		if (!navigator.share) return copy();
		try {
			await navigator.share({ title: `${e.common_name}, ${time(e.start_utc_ms, tz)}`, url });
		} catch (err) {
			// Closing the share sheet is an answer; anything else, and the link is copied instead.
			if (!(err instanceof DOMException && err.name === 'AbortError')) await copy();
		}
	}

	// ("Can't tell" is the word for one recording, here as in Review; "Not sure" is said of a whole bird.)
	const REASONS: Record<NoReason, string> = {
		not_wild: 'Not a wild bird (a recording, a pet bird or the TV)',
		not_bird: 'No bird at all',
		other_bird: 'No, another bird'
	};
	const VERDICTS: Record<string, string> = { yes: 'Yes, I hear it', no: 'Not this bird', unsure: 'Can’t tell' };
	const sinceOf = (ms: number) => ago(Math.max(0, Math.round((Date.now() - ms) / 1000)));
</script>

<svelte:head><title>{e ? `${e.common_name}, ${time(e.start_utc_ms, tz)} · Wrennie` : 'Detection · Wrennie'}</title></svelte:head>

<div class="top-row">
	<nav class="trail" aria-label="Breadcrumb">
		{#if e}
			<a href="/journal/{e.local_date}">Journal, {longDate(e.local_date)}</a>
			<Icon name="chevRight" size={14} />
			<a href="/birds/{e.species_id}">{e.common_name}</a>
			<Icon name="chevRight" size={14} />
			<span aria-current="page">{time(e.start_utc_ms, tz)}</span>
		{:else}
			<a href="/journal">Journal</a>
		{/if}
	</nav>
	{#if d && e && (d.previous_id || d.next_id)}
		<!-- The same bird's detection before this one, and the one after. -->
		<div class="around">
			{#if d.previous_id}
				<a href="/detections/{d.previous_id}" aria-label="The {e.common_name} detection before this one"><Icon name="chevLeft" size={15} />Earlier</a>
			{/if}
			{#if d.next_id}
				<a href="/detections/{d.next_id}" aria-label="The {e.common_name} detection after this one">Later<Icon name="chevRight" size={15} /></a>
			{/if}
		</div>
	{/if}
</div>

{#if missing}
	<section class="card gone">
		<h1 class="page-title">That detection isn’t here</h1>
		<p>It may have been deleted. Deleted detections wait in Recently deleted for 30 days, where an admin can put them back.</p>
		<div class="gone-ways">
			<a class="btn btn-ink" href="/journal">Open the Journal</a>
			{#if canDelete}<a class="btn btn-line" href="/recordings/deleted">Recently deleted</a>{/if}
		</div>
	</section>
{:else if error}
	<p class="card gone">Couldn’t load this detection: {error}</p>
{:else if !d || !e}
	<div class="skeleton" style="height: 420px; border-radius: 20px" aria-hidden="true"></div>
{:else}
	<header class="head">
		<a class="art" href="/birds/{e.species_id}" aria-label="About the {e.common_name}">
			<BirdArt sci={e.sci_name} size={92} radius={20} />
		</a>
		<div class="head-text">
			<h1 class="bird-name">{e.common_name}</h1>
			<p class="when">
				<span>{weekdayDate(e.start_utc_ms, tz)} at {timeSeconds(e.start_utc_ms, tz)}</span>
				<span class="latin">{e.sci_name}</span>
			</p>
			<div class="marks">
				<Meter conf={e.max_conf} word={e.confidence_word} />
				{#if standing}<span class="chip {standing.cls}">{#if standing.icon}<Icon name={standing.icon} size={13} weight={2.4} />{/if}{standing.chip}</span>{/if}
				{#if doubt}<span class="chip chip-ember">Might not be a bird</span>{/if}
				{#if e.clip?.pinned}<span class="chip chip-quiet"><Icon name="pin" size={13} />Pinned</span>{/if}
			</div>
		</div>
		<!-- What can be done with it that isn't an answer. (Answering is the card under this.) -->
		<div class="page-tools tools">
			{#if canAnswer}
				<button class="btn btn-line" type="button" aria-expanded={noteOpen} aria-controls="note-form" onclick={() => (noteOpen ? (noteOpen = false) : openNote())}>
					<Icon name="plus" size={16} />Add a note
				</button>
			{/if}
			{#if e.clip}
				<a class="btn btn-line" href={player.download(e.clip.url, d.formats[0] ?? 'original')} download title="The recording as the station saved it. Other forms are in the ⋯ menu on its picture.">
					<Icon name="download" size={16} />Download
				</a>
			{/if}
			<button class="btn btn-line" type="button" onclick={share} title="A link to this page"><Icon name="share" size={16} />Share</button>
			{#if canAnswer && e.clip}
				<button
					class="btn btn-line"
					type="button"
					disabled={busy}
					onclick={pin}
					aria-pressed={e.clip.pinned}
					title="A pinned recording is never tidied away, and leads the bird’s best recordings."
				>
					<Icon name="pin" size={16} />{e.clip.pinned ? 'Unpin' : 'Pin'}<span class="visually-hidden">{' '}the recording</span>
				</button>
			{/if}
		</div>
	</header>

	{#if noteOpen && canAnswer}
		<form class="card note-form" id="note-form" onsubmit={saveNote}>
			<label class="field">
				<span class="label">A note about this {e.common_name}</span>
				<textarea bind:this={noteField} bind:value={noteText} rows="2" maxlength="4000" placeholder="What you saw or heard, or why you are sure"></textarea>
				<span class="hint">Notes are kept with the bird. This one goes under {longDate(e.local_date)}, the day of this detection.</span>
			</label>
			<div class="note-ways">
				<button class="btn btn-ink" type="submit" disabled={busy || !noteText.trim()}>Save the note</button>
				<button class="btn btn-quiet" type="button" onclick={() => (noteOpen = false)}>Cancel</button>
			</div>
		</form>
	{/if}

	{#if answered && latest}
		<!-- Once answered, the answer stands where the question was: what was heard, and what came of it. -->
		<section class="card ask answered" aria-labelledby="ask-title">
			<span class="icon-tile" class:quiet={answered.icon !== 'check'} aria-hidden="true"><Icon name={answered.icon} size={20} weight={2.25} /></span>
			<div class="answered-words">
				<h2 id="ask-title" class="section-title" tabindex="-1" aria-describedby="ask-what" bind:this={askTitle}>{answered.title}</h2>
				<p id="ask-what">
					{answered.text}
					{#if d.counted_in}<a class="counts" href="/detections/{d.counted_in.id}">Open the one that counts</a>{/if}
					{#if unlabelled}The “Might not be a bird” label is gone, and Wrennie compares others with this one.{/if}
					<span class="mono">{sinceOf(latest.created_utc_ms)}{latest.visit ? ', with the rest of its visit' : ''}{latest.from_birdnet_pi ? `, in ${old}` : ''}</span>
				</p>
			</div>
			<div class="answered-ways">
				{#if given !== null}<button class="btn btn-line" type="button" disabled={busy} onclick={undoAnswer}><Icon name="undo" size={16} />Undo</button>{/if}
				<button class="btn btn-line" type="button" disabled={busy} onclick={() => change(true)}>Change your answer</button>
			</div>
		</section>
	{:else if canAnswer}
		<section class="card ask" aria-labelledby="ask-title">
			<div class="ask-head">
				<h2 id="ask-title" class="section-title" tabindex="-1" bind:this={askTitle}>{d.original ? 'Which bird do you hear?' : `Do you hear ${aBird(e.common_name)}?`}</h2>
				{#if latest}<button class="btn btn-quiet sm" type="button" disabled={busy} onclick={() => change(false)}>Keep the answer</button>{/if}
			</div>
			<p class="still">
				{#if d.original}
					It’s {aBird(e.common_name)} now. BirdNET called it {aBird(d.original.common_name)}.
				{:else}
					{STILL_YES}{#if latest}{' '}Your answer now: <strong>{words(latest, true)}</strong>{/if}
				{/if}
			</p>
			<div class="answers">
				<button class="btn" class:btn-moss={latest?.verdict !== 'yes'} class:btn-line={latest?.verdict === 'yes'} type="button" disabled={busy || latest?.verdict === 'yes'} onclick={() => answer('yes')}>
					<Icon name="check" size={17} weight={2.25} />{d.original ? `It is ${aBird(d.original.common_name)}` : 'Yes, I hear it'}
				</button>
				<button class="btn btn-line" type="button" disabled={busy} aria-expanded={which} onclick={() => (which = !which)}><Icon name="birds" size={17} />{d.original ? 'Another bird' : 'No, another bird'}</button>
				<button
					class="btn btn-line"
					type="button"
					disabled={busy || latest?.reason === 'not_bird'}
					title="A dog, a gate, the wind: it leaves the counts, and Wrennie learns the sound"
					onclick={() => answer('no', 'not_bird')}><Icon name="x" size={17} />No bird at all</button
				>
				<button class="btn btn-line" type="button" disabled={busy} onclick={() => answer('unsure')}><Icon name="help" size={17} />Can’t tell</button>
				<button
					class="btn btn-quiet"
					type="button"
					disabled={busy || latest?.reason === 'not_wild'}
					title="It leaves the counts, with no mark against the bird or against BirdNET"
					onclick={() => answer('no', 'not_wild')}
				>
					Not a wild bird: a recording, a pet bird or the TV
				</button>
			</div>
			{#if which}
				<div class="which" role="group" aria-label="Which bird it is" bind:this={asked}>
					<button class="btn btn-line sm" type="button" disabled={busy} onclick={() => (pickerOpen = true)}>Choose the bird…</button>
					<button class="btn btn-line sm" type="button" disabled={busy || latest?.reason === 'other_bird'} onclick={() => answer('no', 'other_bird')}>I don’t know which</button>
				</div>
			{/if}
		</section>
	{/if}

	<div class="layout">
		<section class="card block rec" aria-labelledby="rec-title">
			<div class="block-head">
				<h2 id="rec-title" class="section-title">The recording</h2>
				<a class="more-link" href="/recordings?bird={e.species_id}">All {e.common_name} recordings<Icon name="arrowRight" size={15} /></a>
			</div>
			{#if e.clip}
				<Spectrogram src={e.clip.url} height={220} axis menu info={e.clip} formats={d.formats} label="{e.common_name} at {time(e.start_utc_ms, tz)}" />
				<p class="foot">
					Click the picture to play from there. The ⋯ menu has speed, your listening aids and downloads.
					{#if e.clip.from_birdnet_pi}This recording belongs to {old}; Wrennie only plays it.{/if}
				</p>
			{:else}
				<p class="quiet">No recording was kept for this detection{d.heard.origin === 'import' ? ` (${old}’s recordings aren’t linked here yet)` : ''}.</p>
			{/if}
		</section>

		{#if d.visit && d.visit.detections.length > 1}
			<section class="card block stay" aria-labelledby="visit-title">
				<div>
					<h2 id="visit-title" class="section-title">The visit it belongs to</h2>
					<p class="lead-in">
						{plural(d.visit.detections.length, 'detection')} between {time(d.visit.start_utc_ms, tz)} and {time(d.visit.end_utc_ms, tz)}, with no gap longer than {plural(d.visit.gap_minutes, 'minute')}.
					</p>
				</div>
				<ul class="visit">
					{#each d.visit.detections as v (v.id)}
						<li class:here={v.id === id}>
							<span class="v-play">
								{#if v.clip_url}
									<PlayButton clip={{ src: v.clip_url, title: e.common_name, sub: `${dayWord(e.local_date, station.info?.local_date)}, ${timeSeconds(v.start_utc_ms, tz)}`, sci: e.sci_name, detection: v.id }} size={32} label="{e.common_name} at {timeSeconds(v.start_utc_ms, tz)}" />
								{/if}
							</span>
							<span class="mono">{timeSeconds(v.start_utc_ms, tz)}</span>
							<span class="v-sure"><Meter conf={v.max_conf} size="sm" /><span class="score">score {fixed(v.max_conf, 2)}</span></span>
							{#if v.id === id}<span class="this">This one</span>{:else}<a href="/detections/{v.id}">Open{v.clip_url ? '' : ' (no recording)'}</a>{/if}
						</li>
					{/each}
				</ul>
			</section>
		{/if}

		<!-- Beside the recording: the facts, then what people have said of it. -->
		<div class="side">
			<section class="card block" aria-labelledby="heard-title">
				<h2 id="heard-title" class="section-title">What the station heard</h2>
				{#if standing && !stands?.settles}
					<p class="why">{standing.why}{#if d.counted_in}{' '}<a class="counts" href="/detections/{d.counted_in.id}">Open the one that counts</a>{/if}</p>
				{/if}
				{#if doubt}
					<div class="doubt">
						<h3>Why it might not be a bird</h3>
						{#if doubt.birdnet}<p>{doubt.birdnet}</p>{/if}
						{#if doubt.alike}
							<p>
								It sounds more like recordings marked “No bird at all” than like ones marked “Yes”.
								{#if doubt.like}<a href="/detections/{doubt.like.id}">The closest one: {doubt.like.common_name}, {shortDate(doubt.like.local_date)}, {time(doubt.like.start_utc_ms, tz)}</a>{/if}
							</p>
						{/if}
						{#if canAnswer}
							<p class="teach">
								<Icon name="check" size={16} weight={2.4} />
								<span>
									{#if doubt.none}No {e.common_name} has a “Yes” yet, so there’s no real one to compare it with. <strong>If you hear one here, say yes.</strong>{:else}<strong>If you do hear the bird, say yes.</strong>{/if}
									Wrennie learns from it.
								</span>
							</p>
						{/if}
						<p class="only">It’s only a label: your counts stay the same.</p>
					</div>
				{/if}
				<dl class="kv facts">
					{#each facts as f (f.k)}<div><dt>{f.k}</dt><dd>{f.v}</dd></div>{/each}
				</dl>
			</section>
			{#if d.reviews.length > (stands ? 1 : 0)}
				<section class="card block" aria-labelledby="answers-title">
					<h2 id="answers-title" class="section-title">Answers</h2>
					<ul class="kv history">
						{#each d.reviews as r (r.id)}
							<li class:undone={r.undone}>
								<span>
									{words(r)}{r.visit ? ' · with the rest of its visit' : ''}{several && r.by ? ` · by ${r.by}` : ''}{r.from_birdnet_pi
										? ` (in ${old})`
										: ''}{r.undone ? ' · taken back' : ''}
								</span>
								<span class="end mono">{sinceOf(r.created_utc_ms)}</span>
							</li>
						{/each}
					</ul>
				</section>
			{/if}
			{#if notes.length}
				<section class="card block" aria-labelledby="notes-title">
					<h2 id="notes-title" class="section-title">Notes</h2>
					{#each notes as n (n.id)}<p class="note-body">{n.body}</p>{/each}
				</section>
			{/if}
		</div>
	</div>

	{#if canDelete}
		<!-- Deleting stands last, and apart from everything else that can be done. -->
		<section class="away" aria-labelledby="away-title">
			<div>
				<h2 id="away-title">Delete this detection</h2>
				<p>You choose what goes: the detection with its recording, or only the recording. Either waits in Recently deleted for 30 days.</p>
			</div>
			<button class="btn btn-danger" type="button" disabled={busy} onclick={() => (deleteOpen = true)}><Icon name="trash" size={16} />Delete…</button>
		</section>
	{/if}

	<!-- What was just done (but for an answer, which says so in the question's place), and how to take
	     it back, comes to the reader at the foot of the window. (While it offers something, what floats over
	     the page, like the card for a new bird, keeps out of its way: data-asking. The card watches
	     for that word being set, so the tray is always in the page, and empty with nothing to say.) -->
	<div class="tray" class:up={!!said} data-asking={said?.undo ? '' : undefined}>
		{#if said}
			<p class="notice" role="status">
				<span>{said.text}</span>
				{#if said.undo}<button class="btn btn-line sm" type="button" disabled={busy} onclick={takeBack}><Icon name="undo" size={14} />Undo</button>{/if}
				<button class="dismiss" type="button" onclick={() => (said = null)} aria-label="Dismiss"><Icon name="x" size={15} /></button>
			</p>
		{/if}
	</div>

	<DeleteChoice bind:open={deleteOpen} count={1} recordings={!!e.clip} {busy} onconfirm={remove} />

	<BirdPicker
		bind:open={pickerOpen}
		title="Which bird is it?"
		lead="BirdNET called this {aBird(d.original ? d.original.common_name : e.common_name)}. Choose what it really was; its answer is kept alongside yours."
		exclude={e.sci_name}
		onchoose={changeBird}
	/>
{/if}

<style>
	.top-row {
		display: flex;
		align-items: flex-start;
		justify-content: space-between;
		gap: 4px 20px;
		flex-wrap: wrap;
	}
	.trail :global(svg) {
		flex: none;
	}
	.around {
		display: flex;
		gap: 18px;
		padding: 4px 0 14px;
		font-size: 13.5px;
		font-weight: 600;
	}
	.around a {
		display: inline-flex;
		align-items: center;
		gap: 3px;
		color: var(--ink-3);
	}
	.around a:hover {
		color: var(--ink);
	}

	/* What it is and when, with what can be done beside it. */
	.head {
		display: grid;
		grid-template-columns: auto minmax(0, 1fr) auto;
		align-items: center;
		gap: 14px 22px;
		margin-bottom: 18px;
	}
	.art {
		display: block;
		border-radius: 20px;
	}
	.head-text {
		display: flex;
		flex-direction: column;
		gap: 6px;
		min-width: 0;
	}
	h1.bird-name {
		font-size: clamp(30px, 3.2vw, 40px);
		line-height: 1.08;
		overflow-wrap: anywhere;
	}
	.when {
		display: flex;
		flex-wrap: wrap;
		gap: 2px 14px;
		font-size: 15px;
		color: var(--ink-2);
	}
	.marks {
		display: flex;
		align-items: center;
		gap: 8px 12px;
		flex-wrap: wrap;
		margin-top: 2px;
	}
	.tools {
		justify-content: flex-end;
	}
	/* A pinned recording's button is filled in. */
	.tools .btn[aria-pressed='true'] {
		background: var(--moss-soft);
		border-color: transparent;
		color: var(--moss-ink);
	}

	/* What was just done, and how to take it back: at the foot of the window, above the app's
	   player (and on a phone above its tabs), resting under the page's last thing at its end. */
	.tray {
		position: sticky;
		bottom: max(16px, calc(var(--player-room) + 4px));
		z-index: 5;
		display: none;
		margin-top: 16px;
	}
	.tray.up {
		display: block;
	}
	.notice {
		display: flex;
		align-items: center;
		gap: 8px 10px;
		flex-wrap: wrap;
		padding: 10px 12px 10px 18px;
		border-radius: var(--radius);
		background: var(--deep);
		color: var(--on-deep);
		box-shadow: var(--shadow-lg);
		font-size: 14.5px;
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

	.note-form {
		display: flex;
		flex-direction: column;
		gap: 12px;
		margin-bottom: 16px;
		padding: 18px 22px;
	}
	.note-ways,
	.gone-ways {
		display: flex;
		gap: 10px;
		flex-wrap: wrap;
	}

	/* The question, and its answers in one row. */
	.ask {
		display: flex;
		flex-direction: column;
		gap: 12px;
		margin-bottom: 16px;
		padding: 18px 22px;
	}
	.ask-head {
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: 4px 20px;
	}
	.ask-head .btn {
		flex: none;
		margin: -4px -8px -4px 0;
	}
	#ask-title,
	.which {
		scroll-margin: 24px 0;
	}
	/* (On a phone the bars along its top and its foot cover the page's ends.) */
	@media (max-width: 760px) {
		#ask-title,
		.which {
			scroll-margin: 76px 0 104px;
		}
	}
	/* The answer, where the question was. */
	.answered {
		flex-direction: row;
		align-items: center;
		gap: 12px 16px;
	}
	.answered .icon-tile.quiet {
		background: var(--sunken);
		color: var(--ink-2);
	}
	.answered-words {
		flex: 1 1 auto;
		min-width: 0;
	}
	.answered-words p {
		margin-top: 2px;
		font-size: 14.5px;
		line-height: 1.5;
		color: var(--ink-2);
	}
	.answered-words .mono {
		font-size: 13px;
		color: var(--ink-3);
		white-space: normal;
	}
	.answered-ways {
		display: flex;
		flex: none;
		gap: 10px;
	}
	.answered-words .counts,
	.why .counts {
		font-weight: 600;
		text-decoration: underline;
		text-underline-offset: 3px;
	}
	.still {
		margin-top: -8px;
		font-size: 14.5px;
	}
	.answers,
	.which {
		display: flex;
		flex-wrap: wrap;
		gap: 10px;
	}

	.layout {
		display: grid;
		grid-template-columns: minmax(0, 1.6fr) minmax(300px, 1fr);
		/* (When the right-hand column is the longer, the room it makes is under the visit, not
		   between the recording and it.) */
		grid-template-rows: auto 1fr;
		gap: 16px;
		align-items: start;
	}
	/* Two columns: the recording and its visit, and beside them the facts and what was said. */
	.rec,
	.stay {
		grid-column: 1;
	}
	.side {
		grid-column: 2;
		grid-row: 1 / span 2;
		display: flex;
		flex-direction: column;
		gap: 16px;
		min-width: 0;
	}
	.block {
		display: flex;
		flex-direction: column;
		gap: 14px;
		min-width: 0;
		padding: 20px 22px;
	}
	.block-head {
		display: flex;
		align-items: baseline;
		justify-content: space-between;
		gap: 6px 16px;
		flex-wrap: wrap;
	}
	.block-head .more-link {
		white-space: normal;
	}
	.foot {
		font-size: 13.5px;
		line-height: 1.5;
		color: var(--ink-3);
	}
	.lead-in,
	.quiet {
		font-size: 14.5px;
		line-height: 1.5;
		color: var(--ink-2);
	}
	.lead-in {
		margin-top: 4px;
	}
	.why {
		font-size: 15px;
		line-height: 1.5;
		color: var(--ink-2);
	}
	/* What the sound check thinks: a label, and why. */
	.doubt {
		padding: 12px 14px;
		border-radius: 12px;
		background: var(--ember-soft);
		font-size: 14px;
		line-height: 1.45;
	}
	.doubt h3 {
		margin: 0;
		font-size: 14.5px;
		font-weight: 600;
	}
	.doubt p {
		margin-top: 6px;
	}
	.doubt a {
		font-weight: 600;
		text-decoration: underline;
		text-underline-offset: 2px;
	}
	.doubt .teach {
		display: flex;
		gap: 8px;
		margin-top: 10px;
		padding: 9px 11px;
		border-radius: 10px;
		background: var(--surface);
	}
	.doubt .teach :global(svg) {
		flex: none;
		margin-top: 2px;
		color: var(--moss-ink);
	}
	.doubt .only {
		font-size: 13px;
	}
	/* The facts: what each is, and under one another what it says. */
	.facts {
		margin: 0;
	}
	.facts > div {
		align-items: baseline;
	}
	.facts dt {
		flex: none;
		width: 104px;
		font-size: 13.5px;
		font-weight: 600;
		color: var(--ink-3);
	}
	.facts dd {
		margin: 0;
		min-width: 0;
		font-size: 14.5px;
		line-height: 1.45;
		overflow-wrap: anywhere;
	}
	.visit,
	.history {
		list-style: none;
		margin: 0;
		padding: 0;
	}
	.visit li {
		display: grid;
		grid-template-columns: 32px 104px minmax(0, 1fr) auto;
		align-items: center;
		gap: 12px;
		min-height: 44px;
		padding: 4px 10px;
		border-radius: 10px;
		font-size: 14px;
	}
	.visit li.here {
		background: var(--moss-soft);
	}
	.v-play {
		display: grid;
	}
	.v-sure {
		display: inline-flex;
		align-items: center;
		gap: 10px;
		min-width: 0;
	}
	.score {
		font-size: 13px;
		color: var(--ink-3);
		font-variant-numeric: tabular-nums;
		white-space: nowrap;
	}
	.visit li a,
	.this {
		font-weight: 600;
	}
	.this {
		color: var(--moss-ink);
	}
	.history li {
		font-size: 14.5px;
	}
	.history li.undone {
		color: var(--ink-3);
	}
	.history .end {
		font-size: 13px;
		white-space: nowrap;
	}
	.note-body {
		padding: 12px 14px;
		border-radius: var(--radius-sm);
		background: var(--sunken);
		font-family: var(--serif);
		font-size: 16px;
		line-height: 1.5;
		white-space: pre-wrap;
		overflow-wrap: anywhere;
	}

	/* Deleting: last on the page, on its own. */
	.away {
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: 12px 24px;
		flex-wrap: wrap;
		margin-top: 40px;
		padding-top: 20px;
		border-top: 1px solid var(--line);
	}
	.away h2 {
		font-size: 16px;
		line-height: 1.3;
		letter-spacing: -0.01em;
	}
	.away p {
		margin-top: 3px;
		max-width: 64ch;
		font-size: 14px;
		line-height: 1.5;
		color: var(--ink-3);
	}

	.gone {
		display: flex;
		flex-direction: column;
		gap: 10px;
		max-width: 640px;
		padding: 28px;
		color: var(--ink-2);
	}
	.gone h1 {
		color: var(--ink);
	}

	@media (max-width: 1023px) {
		.tray {
			bottom: calc(82px + env(safe-area-inset-bottom) + var(--player-room));
		}
		.notice .btn {
			height: 44px;
		}
	}
	@media (max-width: 1100px) {
		.layout {
			grid-template-columns: minmax(0, 1fr);
			grid-template-rows: none;
		}
		.side {
			grid-column: 1;
			grid-row: auto;
		}
		.head {
			grid-template-columns: auto minmax(0, 1fr);
		}
		.tools {
			grid-column: 1 / -1;
			justify-content: flex-start;
		}
	}
	@media (max-width: 640px) {
		.head {
			gap: 12px 14px;
			align-items: start;
		}
		.art :global(.plate) {
			width: 68px !important;
			height: 68px !important;
		}
		.around {
			padding-top: 0;
		}
		.block,
		.ask,
		.note-form {
			padding: 18px;
		}
		.answered {
			flex-wrap: wrap;
			align-items: flex-start;
		}
		.answered-words {
			flex-basis: calc(100% - 56px);
			flex-shrink: 1;
			width: 0;
		}
		.answered-ways {
			flex: 1 1 100%;
		}
		.answered-ways .btn {
			flex: 1 1 auto;
			min-height: 44px;
		}
		/* As in Review: the yes the full width, the two noes side by side under it, then the rest. */
		.answers {
			display: grid;
			grid-template-columns: repeat(2, minmax(0, 1fr));
			gap: 8px;
		}
		.answers .btn {
			gap: 6px;
			padding: 0 10px;
		}
		.answers .btn:not(:nth-child(2), :nth-child(3)) {
			grid-column: 1 / -1;
		}
		.answers .btn:nth-child(2) :global(svg),
		.answers .btn:nth-child(3) :global(svg) {
			display: none;
		}
		.which .btn {
			flex: 1 1 auto;
			min-height: 44px;
		}
		.answers .btn:nth-child(5) {
			min-height: 44px;
			height: auto;
			padding: 8px 14px;
			white-space: normal;
			line-height: 1.2;
		}
		.visit li {
			grid-template-columns: 32px auto minmax(0, 1fr);
			gap: 6px 10px;
			padding: 6px 8px;
		}
		.visit li a,
		.this {
			grid-column: 2 / -1;
		}
		.facts > div {
			flex-direction: column;
			align-items: flex-start;
			gap: 2px;
		}
		.facts dt {
			width: auto;
		}
	}
</style>
