<script lang="ts">
	/**
	 * The sound check: detections that might not be a bird (a dog, a gate, the wind), labelled and
	 * nothing more. Its owner marks recordings by ear, one at a time, and the page shows how the labels would have done on them:
	 * how many false detections found out, and how many real birds taken for something else.
	 */
	import { onDestroy, onMount, tick } from 'svelte';
	import BirdArt from '$components/BirdArt.svelte';
	import BirdPicker from '$components/BirdPicker.svelte';
	import Icon, { type IconName } from '$components/Icon.svelte';
	import PlayButton from '$components/PlayButton.svelte';
	import Spectrogram from '$components/Spectrogram.svelte';
	import { api, ApiError, requestId, type SoundCheck, type SoundItem, type SoundResults, type SoundTally } from '$lib/api';
	import { auth } from '$lib/auth.svelte';
	import { dayWord, fixed, number, plural, shortDate, time } from '$lib/format';
	import { nowPlaying } from '$lib/nowplaying.svelte';
	import { scoreTip } from '$lib/scoretip.svelte';
	import { station } from '$lib/station.svelte';
	import { aBird, COUNTS_ONCE, STILL_YES } from '$lib/text';

	let check = $state<SoundCheck | null>(null);
	let results = $state<SoundResults | null>(null);
	let item = $state<SoundItem | null>(null);
	let error = $state<string | null>(null);
	let busy = $state(false);
	let innerWidth = $state(1200);
	const phone = $derived(innerWidth <= 760);

	// -- marking --
	/** "No, another bird" was pressed: which one is asked. */
	let which = $state(false);
	let picking = $state(false);
	/** What the last answer was, what the check had thought, and the way to take it back. */
	let last = $state<{ item: SoundItem; lead: string; rest: string; review_id: number } | null>(null);
	let tape = $state<Spectrogram | null>(null);
	let playing = $state(false);
	let progress = $state(0);
	let duration = $state(0);
	/** Something has been played or answered here: the next one plays by itself. */
	let listening = false;
	/** Z was pressed while the last answer was still being saved: it is taken back once it is. */
	let undoNext = false;

	const tz = $derived(station.tz);
	const today = $derived(station.info?.local_date);
	const marked = $derived(results?.marked ?? 0);
	/** What the check is doing stands first while it does something, went wrong, or has nothing to
	 * mark yet; else last, under what there is to do here. */
	const busyNow = $derived(!!check && (!check.checked || !!check.running || check.asked || !!check.error));
	const why = (e: unknown, otherwise: string) => (e instanceof ApiError ? e.message : otherwise);

	let timer: ReturnType<typeof setTimeout> | null = null;
	let gone = false;

	async function look() {
		try {
			const was = check;
			check = await api.soundCheck();
			error = null;
			const more = was && check.checked !== was.checked;
			if (results === null || more) results = await api.soundResults();
			if (check.on && check.checked && !item) await next(false);
		} catch (e) {
			error = why(e, 'The station didn’t answer. Trying again.');
		} finally {
			if (timer) clearTimeout(timer);
			// While something is under way, how far it has got is asked every few seconds.
			const moving = !check || check.running || check.asked || error;
			if (!gone) timer = setTimeout(look, moving ? 3000 : 30_000);
		}
	}
	function again(ms = 1200) {
		if (timer) clearTimeout(timer);
		timer = setTimeout(look, ms);
	}

	onMount(() => {
		if (!auth.can('admin')) return;
		look();
		const onKey = (e: KeyboardEvent) => {
			if (e.metaKey || e.ctrlKey || e.altKey || picking) return;
			if (e.target instanceof HTMLElement && e.target.closest('input, textarea, select, dialog')) return;
			if (e.repeat) return; // one press, one answer
			const key = e.key.toLowerCase();
			if (key === 'z' && busy) undoNext = true;
			else if (key === 'z' && last) undo();
			else if (!item) return;
			else if (key === 'y') say('yes');
			else if (key === 'n') {
				if (!which) which = true;
				else say('no', 'other_bird');
			}
			else if (key === 'b') say('no', 'not_bird');
			else if (key === 'c') say('unsure');
			else return;
			e.preventDefault();
		};
		window.addEventListener('keydown', onKey);
		return () => window.removeEventListener('keydown', onKey);
	});
	onDestroy(() => {
		gone = true;
		if (timer) clearTimeout(timer);
	});

	async function act(work: () => Promise<void>) {
		if (busy) return;
		busy = true;
		error = null;
		try {
			await work();
		} catch (e) {
			error = why(e, 'That didn’t work. Try again.');
			undoNext = false;
		} finally {
			busy = false;
		}
		if (undoNext) {
			undoNext = false;
			await undo();
		}
	}

	const turn = (on: boolean) =>
		act(async () => {
			check = await api.soundCheckTurn(on);
			if (!on) item = null;
			again();
		});
	const now = () =>
		act(async () => {
			check = await api.soundCheckNow();
			again();
		});
	/** The next recording to mark; ``play``: it starts by itself. */
	async function next(play: boolean) {
		const got = await api.soundToMark();
		item = got.item;
		which = false;
		if (check) check.left = got.left;
		if (play && item) {
			await tick();
			tape?.start();
		}
	}

	/** What the check had thought of it, once it has been answered. */
	function thought(it: SoundItem, bird: boolean): string {
		const c = it.check;
		if (!c) return '';
		if (c.label) {
			const heard = c.sounds_like ? `“${c.sounds_like}”` : 'something you’ve marked before';
			return bird ? `The check was wrong. It thought this was ${heard}. It will learn from your answer.` : `The check got this one right. It heard ${heard}.`;
		}
		return bird ? 'The check agrees.' : 'The check missed this one. It will learn from your answer.';
	}

	const say = (verdict: 'yes' | 'no' | 'unsure', reason?: 'not_bird' | 'other_bird') =>
		act(async () => {
			if (!item) return;
			const it = item;
			const done = await api.review(it.id, verdict, requestId(), { reason });
			const bird = verdict === 'yes' || reason === 'other_bird';
			last = {
				item: it,
				review_id: done.review_id,
				lead: verdict === 'yes' ? `${it.common_name}, confirmed.` : verdict === 'unsure' ? 'That’s fine.' : reason === 'not_bird' ? 'No bird at all.' : 'Another bird.',
				rest: verdict === 'unsure' ? 'Nothing changes.' : thought(it, bird)
			};
			await onward();
		});
	const itWas = (bird: { sci_name: string; common_name: string }) =>
		act(async () => {
			if (!item) return;
			const it = item;
			const done = await api.changeBird(it.id, bird.sci_name, requestId());
			last = { item: it, review_id: done.review_id, lead: `Moved to ${bird.common_name}.`, rest: [done.counted_already ? COUNTS_ONCE : '', thought(it, true)].filter(Boolean).join(' ') };
			await onward();
		});
	async function onward() {
		void nowPlaying.check();
		await next(listening);
		results = await api.soundResults();
	}
	const undo = () =>
		act(async () => {
			if (!last) return;
			await api.undoReview(last.review_id);
			void nowPlaying.check();
			tape?.halt();
			item = last.item;
			which = false;
			last = null;
			results = await api.soundResults();
			if (check) check.left += 1;
		});

	function play() {
		listening = true;
		tape?.toggle();
	}
	const clock = (s: number) => `${Math.floor(Math.max(0, Math.round(s)) / 60)}:${String(Math.max(0, Math.round(s)) % 60).padStart(2, '0')}`;

	// -- what is going on --
	const share = (done: number | undefined, of: number | undefined) => (of ? Math.max(0, Math.min(1, (done ?? 0) / of)) : 0);
	const left = $derived.by(() => {
		const r = check?.running;
		if (!r || r.done < 5) return '';
		const minutes = Math.ceil(((r.total - r.done) * (r.updated_utc_ms - r.started_utc_ms)) / r.done / 60_000);
		return minutes < 90 ? `about ${plural(Math.max(1, minutes), 'minute')} left` : `about ${number(Math.round(minutes / 60))} hours left`;
	});
	const took = $derived.by(() => {
		const t = check?.took;
		if (!t?.birdnet_s) return '';
		return `Time for each recording: ${fixed(t.birdnet_s, 1)} s${t.birdnet_mb ? `. Most memory used: ${number(t.birdnet_mb)} MB` : ''}.`;
	});

	// -- how it does --
	const PARTS: { key: 'birdnet' | 'alike'; title: string }[] = [
		{ key: 'alike', title: 'Like what you marked “No bird at all”' },
		{ key: 'birdnet', title: 'BirdNET was surer of another sound' }
	];
	const together = $derived<SoundTally>(results?.parts.together ?? { caught: 0, lost: 0 });
	/** Why your answers have nothing to show yet. */
	const not_yet = (key: 'birdnet' | 'alike') => (key === 'alike' && results && !results.learning ? `Starts at ${results.learn_from} birds and ${results.learn_from} other sounds` : '');
	const clip = (it: SoundItem) => ({ src: it.clip?.url ?? '', title: it.common_name, sub: `${shortDate(it.local_date)}, ${time(it.start_utc_ms, tz)}`, sci: it.sci_name, detection: it.id });

	const WAYS: { icon: IconName; title: string; text: string }[] = [
		{ icon: 'review', title: 'Your answers', text: 'Say yes to real birds and “No bird at all” to a gate, a fan or the wind. Wrennie learns both, and labels what sounds like the second.' },
		{ icon: 'station', title: 'What else BirdNET hears', text: 'Sometimes it’s surer of a dog or an engine than of the bird it named.' }
	];
</script>

<svelte:head><title>Sound check · Station · Wrennie</title></svelte:head>
<svelte:window bind:innerWidth />

<nav class="trail" aria-label="Breadcrumb">
	<a href="/station">Station</a>
	<Icon name="chevRight" size={14} />
	<span aria-current="page">Sound check</span>
</nav>

<header class="page-top">
	<div>
		<h1 class="page-title">Sound check</h1>
		<p class="lede">Labels detections that might not be a bird. These are only labels, so your counts don’t change.</p>
		{#if check?.on && check.checked}
			<p class="so-far">
				<span class="chip chip-quiet">{plural(check.checked, 'recording')} checked</span>
				{#if check.labelled}<a class="chip chip-ember" href="/recordings?answer=not_bird">{number(check.labelled)} might not be {check.labelled === 1 ? 'a bird' : 'birds'}<Icon name="arrowRight" size={13} /></a>{/if}
			</p>
		{/if}
	</div>
</header>

{#if error}<p class="form-error" role="alert">{error}</p>{/if}

{#snippet bar(label: string, done: number | undefined, of: number | undefined)}
	<div class="bar" role="progressbar" aria-label={label} aria-valuemin="0" aria-valuemax="100" aria-valuenow={Math.round(share(done, of) * 100)}>
		<span style:width="{share(done, of) * 100}%"></span>
	</div>
{/snippet}

{#snippet state(check: SoundCheck)}
	<section class="card pad state" aria-labelledby="state-title">
		<div class="state-top">
			<h2 class="section-title" id="state-title">
				{#if check.running}Checking recordings{:else if check.asked}Starting…{:else if check.waiting}{plural(check.waiting, 'recording')} to check{:else}Every recording is checked{/if}
			</h2>
			<div class="actions">
				{#if check.waiting && !check.running && !check.asked}
					<button class="btn btn-line sm" type="button" disabled={busy} onclick={now}>Check now</button>
				{/if}
				<button class="btn btn-quiet sm" type="button" disabled={busy} onclick={() => turn(false)}>Turn off</button>
			</div>
		</div>
		{#if check.running}
			{@render bar('Recordings checked', check.running.done, check.running.total)}
			<p class="hint">{number(check.running.done)} of {number(check.running.total)}{left ? `, ${left}` : ''}. The station keeps listening, and you can leave this page.</p>
		{:else if check.waiting}
			<p class="hint">New recordings are checked every hour.</p>
		{/if}
		{#if !check.available}<p class="hint" role="note">{check.why}</p>{/if}
		<!-- (What went wrong the last time is over once another check is on its way.) -->
		{#if check.error && !check.running && !check.asked}<p class="form-error" role="alert">The last check stopped. {check.error}</p>{/if}
		{#if took}<p class="hint">{took}</p>{/if}
	</section>
{/snippet}

{#if !auth.can('admin')}
	<p class="card only">Only admins can use the sound check.</p>
{:else if !check}
	{#if !error}<div class="skeleton" style="height: 320px; border-radius: 20px" aria-hidden="true"></div>{/if}
{:else}
	<div class="stack">
		{#if !check.on}
			<section class="card pad" aria-labelledby="off-title">
				<h2 class="section-title" id="off-title">Two ways to tell a bird from a dog or a gate</h2>
				<ul class="ways">
					{#each WAYS as w (w.title)}
						<li>
							<span class="way-icon"><Icon name={w.icon} size={20} /></span>
							<span><strong>{w.title}</strong>{w.text}</span>
						</li>
					{/each}
				</ul>
				{#if !check.available}
					<p class="hint" role="note">{check.why}</p>
				{:else}
					<div class="actions">
						<button class="btn btn-ink" type="button" disabled={busy} onclick={() => turn(true)}>Turn on</button>
					</div>
					<p class="hint">The first check goes through all of Wrennie’s recordings and can take hours. The station keeps listening while it runs.</p>
				{/if}
			</section>
		{:else}
			{#if busyNow}{@render state(check)}{/if}
			{#if check.checked}
				<section class="card pad mark" aria-labelledby="mark-title">
					<div class="state-top">
						<h2 class="section-title" id="mark-title">Listen, and say what it is</h2>
						<span class="n-of" role="status">{number(marked)} of {number(check.wanted)} marked</span>
					</div>
					{@render bar('Recordings marked', marked, check.wanted)}
					{#if last}
						<div class="done" role="status">
							<span><strong>{last.lead}</strong> {last.rest}</span>
							<button class="btn btn-line sm" type="button" disabled={busy} onclick={undo} title="Take that back (Z)"><Icon name="undo" size={15} />Undo</button>
						</div>
					{/if}
					{#if item}
						<div class="who">
							<BirdArt sci={item.sci_name} size={phone ? 56 : 64} radius={14} />
							<div>
								<h3>Do you hear {aBird(item.common_name)}?</h3>
								<p class="still">{STILL_YES}</p>
								<p class="hint">{dayWord(item.local_date, today)} at {time(item.start_utc_ms, tz)} · BirdNET: {item.confidence_word.toLowerCase()}</p>
							</div>
						</div>
						<div class="tape">
							{#key item.id}
								<Spectrogram bind:this={tape} bind:playing bind:progress bind:duration src={item.clip?.url ?? null} height={phone ? 96 : 110} axis plain info={item.clip} detection={item.id} label="recording to mark" />
							{/key}
							<div class="ctl">
								<button class="btn btn-gold play" type="button" onclick={play} disabled={!item.clip} aria-label={playing ? 'Pause this recording' : 'Play this recording'}>
									<Icon name={playing ? 'pause' : 'play'} size={17} />
								</button>
								{#if duration}<span class="mono">{clock(progress * duration)} / {clock(duration)}</span>{/if}
							</div>
						</div>
						<div class="answers" role="group" aria-label="What it is">
							<button class="btn btn-ink wide" type="button" disabled={busy} onclick={() => say('yes')}><Icon name="check" size={18} weight={2.25} />Yes, I hear it<kbd>Y</kbd></button>
							<button class="btn btn-line" type="button" disabled={busy} aria-expanded={which} onclick={() => (which = !which)}>No, another bird<kbd>N</kbd></button>
							<button class="btn btn-line" type="button" disabled={busy} onclick={() => say('no', 'not_bird')}>No bird at all<kbd>B</kbd></button>
							<button class="btn btn-quiet wide" type="button" disabled={busy} onclick={() => say('unsure')}>Can’t tell<kbd>C</kbd></button>
						</div>
						{#if which}
							<div class="which" role="group" aria-label="Which bird it is">
								{#each item.others as o (o.sci_name)}
									<button class="btn btn-line sm" type="button" disabled={busy} onclick={() => itWas(o)}>{o.common_name}</button>
								{/each}
								<button class="btn btn-line sm" type="button" disabled={busy} onclick={() => (picking = true)}>{item.others.length ? 'A different one…' : 'Choose the bird…'}</button>
								<button class="btn btn-line sm" type="button" disabled={busy} onclick={() => say('no', 'other_bird')}>I don’t know which<kbd>N</kbd></button>
							</div>
						{/if}
						<p class="hint">Your answers count, just as in Review.</p>
					{:else}
						<p class="hint">You’ve answered every recording that was checked.</p>
					{/if}
				</section>
			{/if}

			{#if check.checked}
				<!-- What helps most when it's the same few birds each time. -->
				<section class="card pad same" aria-labelledby="same-title">
					<div>
						<h2 class="section-title" id="same-title">The same few birds wrong again and again?</h2>
						<p class="hint">Giving just those birds a higher score often fixes most of it.</p>
					</div>
					<button class="btn btn-line sm" type="button" onclick={() => scoreTip.readAgain()}>See how</button>
				</section>
			{/if}

			{#if check.checked && results}
				<section class="card pad" id="learn" aria-labelledby="learn-title">
					<h2 class="section-title" id="learn-title">How the labels learn</h2>
					<div class="two kinds">
						<div class="kind yes">
							<Icon name="check" size={20} weight={2.4} />
							<p><strong>Yes, I hear it</strong>teaches what real birds sound like here.</p>
						</div>
						<div class="kind no">
							<Icon name="x" size={20} weight={2.4} />
							<p><strong>No bird at all</strong>teaches what your wind, gate or dog sounds like.</p>
						</div>
					</div>
					<p>Wrennie compares each recording with both kinds. If it’s closer to one marked “No bird at all”, it gets the label <span class="chip chip-ember">Might not be a bird</span></p>
					<p><strong>That’s why a yes matters as much as a no.</strong></p>
					<p class="hint">
						{#if !results.learning}It starts once you have {results.learn_from} of each. So far, you have {number(results.birds)} with a bird and {number(results.noises)} without.{/if}
						Your answers in Review and on a detection’s page help too. This only improves the labels. It doesn’t change BirdNET or what it detects.
					</p>
					{#if results.without_a_yes.length}
						<div class="none">
							<h3>Birds with no “Yes” yet</h3>
							<p class="hint">There’s no real recording of these birds to compare with yet, so a real one could be labeled by mistake. If you find one, say yes. Even one or two help.</p>
							<ul>
								{#each results.without_a_yes as b (b.species_id)}
									<li>
										<BirdArt sci={b.sci_name} size={44} radius={12} />
										<span class="name"><strong>{b.common_name}</strong><span class="hint">“No bird at all” {number(b.noes)} times</span></span>
										<a class="btn btn-line sm" href="/recordings?bird={b.species_id}&sort=clearest" aria-label="Look for a real {b.common_name}">Look for a real one<Icon name="arrowRight" size={14} /></a>
									</li>
								{/each}
							</ul>
						</div>
					{/if}
				</section>
			{/if}

			{#if results && results.birds + results.noises}
				<section class="card pad" aria-labelledby="does-title">
					<div class="state-top">
						<h2 class="section-title" id="does-title">How well the labels match your answers</h2>
						<a class="btn btn-line sm" href="/api/v2/sound-check/results.csv" download="wrennie-sound-check.csv"><Icon name="download" size={15} />Download the results</a>
					</div>
					<div class="two">
						<p class="big good">
							{#if results.noises}
								<span class="fig">{number(together.caught)} <small>of {number(results.noises)}</small></span>
								false detections caught
							{:else}
								No “No bird at all” marked yet
							{/if}
						</p>
						<p class="big" class:bad={together.lost > 0}>
							{#if results.birds}
								<span class="fig">{number(together.lost)} <small>of {number(results.birds)}</small></span>
								real birds labeled by mistake
							{:else}
								No bird marked yet
							{/if}
						</p>
					</div>
					<table>
						<caption class="visually-hidden">What each method found</caption>
						<thead><tr><th scope="col">What labeled them</th><th scope="col" class="num">Caught</th><th scope="col" class="num">Mistakes</th></tr></thead>
						<tbody>
							{#each PARTS as p (p.key)}
								{@const wait = not_yet(p.key)}
								<tr>
									<th scope="row">{p.title}{#if wait}<span class="hint">{wait}</span>{/if}</th>
									<td class="num mono">{wait ? '–' : number(results.parts[p.key].caught)}</td>
									<td class="num mono">{wait ? '–' : number(results.parts[p.key].lost)}</td>
								</tr>
							{/each}
						</tbody>
					</table>
					{#if marked < check.wanted}<p class="hint">These numbers are still rough. They’ll be more reliable after about {number(check.wanted)} answers.</p>{/if}
					{#each [{ title: 'Real birds labeled by mistake', items: results.lost }, { title: 'False detections it missed', items: results.missed }] as list (list.title)}
						{#if list.items.length}
							<details>
								<summary>{list.title} ({number(list.items.length)}{list.items.length === 20 ? ', the latest' : ''})</summary>
								<ul class="heard">
									{#each list.items as it (it.id)}
										<li>
											{#if it.clip}<PlayButton clip={clip(it)} size={36} label="the {it.common_name} from {shortDate(it.local_date)}, {time(it.start_utc_ms, tz)}" />{/if}
											<a href="/detections/{it.id}">{it.common_name}</a>
											<span class="hint">{shortDate(it.local_date)}, {time(it.start_utc_ms, tz)}{it.check?.sounds_like ? ` · it heard ${it.check.sounds_like}` : ''}</span>
										</li>
									{/each}
								</ul>
							</details>
						{/if}
					{/each}
				</section>
			{/if}
			{#if !busyNow}{@render state(check)}{/if}
		{/if}
	</div>
{/if}

<BirdPicker bind:open={picking} exclude={item?.sci_name ?? ''} title="Which bird is it?" lead="The recording moves to the bird you choose. You can undo this." onchoose={itWas} />

<style>
	.stack {
		display: flex;
		flex-direction: column;
		gap: 20px;
		max-width: 860px;
	}
	.pad {
		display: flex;
		flex-direction: column;
		gap: 14px;
		padding: 20px 24px 22px;
	}
	.same {
		flex-flow: row wrap;
		align-items: center;
		justify-content: space-between;
		gap: 12px 20px;
	}
	.same > div {
		flex: 1 1 260px;
	}
	.only {
		padding: 22px 24px;
		color: var(--ink-2);
	}
	.hint {
		color: var(--ink-2);
		font-size: 13.5px;
		line-height: 1.45;
	}
	.actions {
		display: flex;
		flex-wrap: wrap;
		gap: 8px;
	}
	.ways {
		display: grid;
		gap: 14px;
		margin: 0;
		padding: 0;
		list-style: none;
	}
	.ways li {
		display: flex;
		gap: 14px;
		max-width: 66ch;
		font-size: 14.5px;
		line-height: 1.45;
		color: var(--ink-2);
	}
	.ways strong {
		display: block;
		color: var(--ink);
		font-size: 15px;
	}
	.way-icon {
		display: grid;
		place-items: center;
		flex: none;
		width: 40px;
		height: 40px;
		border-radius: 12px;
		background: var(--moss-soft);
		color: var(--moss-ink);
	}
	.state-top {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		justify-content: space-between;
		gap: 10px 16px;
	}
	.bar {
		height: 8px;
		border-radius: 999px;
		background: var(--sunken);
		overflow: hidden;
	}
	.bar span {
		display: block;
		height: 100%;
		border-radius: 999px;
		background: var(--moss);
		transition: width 0.4s ease;
	}
	.so-far {
		display: flex;
		flex-wrap: wrap;
		gap: 8px;
		margin-top: 10px;
	}
	.so-far a:hover {
		text-decoration: underline;
	}
	.n-of {
		font-size: 14px;
		font-weight: 600;
		color: var(--ink-2);
		font-variant-numeric: tabular-nums;
	}
	.done {
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: 12px;
		padding: 8px 8px 8px 14px;
		border-radius: 12px;
		background: var(--moss-soft);
		font-size: 14.5px;
		line-height: 1.4;
	}
	.done .btn {
		flex: none;
		background: var(--surface);
	}
	.who {
		display: flex;
		align-items: center;
		gap: 14px;
	}
	.still {
		margin: 3px 0 2px;
		font-size: 14.5px;
		line-height: 1.4;
	}
	.who h3 {
		font-family: var(--serif);
		font-optical-sizing: auto;
		font-weight: 500;
		font-size: 26px;
		line-height: 1.12;
		letter-spacing: -0.015em;
	}
	/* The recording stands on a dark ground, as in Review. */
	.tape {
		color-scheme: dark;
		--paper: var(--deep);
		--surface: var(--deep-2);
		--sunken: var(--deep);
		--line: var(--deep-line);
		--line-2: var(--deep-line);
		--ink: var(--on-deep);
		--ink-2: var(--on-deep-2);
		--ink-3: var(--on-deep-2);
		--moss: var(--on-deep);
		--moss-ink: var(--on-deep);
		--moss-soft: var(--deep-line);
		--ember: var(--gold);
		--spec-bg: var(--deep-2);
		--spec-ink: var(--gold);
		display: flex;
		flex-direction: column;
		gap: 10px;
		min-width: 0;
		padding: 12px;
		border-radius: 18px;
		background: var(--deep);
		color: var(--on-deep);
	}
	.ctl {
		display: flex;
		align-items: center;
		gap: 12px;
		font-size: 13px;
	}
	.play {
		width: 44px;
		padding: 0;
	}
	.answers {
		display: flex;
		gap: 10px;
	}
	.answers .btn {
		flex: 1 1 auto;
		height: 48px;
		padding: 0 14px;
		font-size: 15px;
	}
	.answers .wide:first-child {
		flex-grow: 1.4;
	}
	kbd {
		display: inline-grid;
		place-items: center;
		min-width: 20px;
		height: 20px;
		padding: 0 5px;
		border-radius: 6px;
		background: color-mix(in oklab, currentColor 14%, transparent);
		font-family: var(--sans);
		font-size: 11px;
		font-weight: 600;
		line-height: 1;
	}
	.which {
		display: flex;
		flex-wrap: wrap;
		gap: 8px;
	}
	.two {
		display: grid;
		grid-template-columns: repeat(2, minmax(0, 1fr));
		gap: 12px;
	}
	.big {
		padding: 14px 16px;
		border-radius: 14px;
		background: var(--sunken);
		font-size: 14px;
		line-height: 1.4;
		color: var(--ink);
	}
	.big.good {
		background: var(--moss-soft);
	}
	.big.bad {
		background: var(--ember-soft);
	}
	/* The two kinds of answer, side by side: what each of them teaches. */
	.kind {
		display: flex;
		gap: 10px;
		padding: 14px 16px;
		border-radius: 14px;
		font-size: 14px;
		line-height: 1.4;
	}
	.kind strong {
		display: block;
		font-size: 15px;
	}
	.kind :global(svg) {
		flex: none;
	}
	.kind.yes {
		background: var(--moss-soft);
	}
	.kind.no {
		background: var(--ember-soft);
	}
	@media (max-width: 560px) {
		.two.kinds {
			grid-template-columns: minmax(0, 1fr);
			gap: 8px;
		}
	}
	#learn {
		scroll-margin-top: 90px;
		font-size: 14.5px;
		line-height: 1.6;
	}
	.none {
		padding-top: 14px;
		border-top: 1px solid var(--line);
	}
	.none h3 {
		font-size: 15px;
		font-weight: 600;
	}
	.none ul {
		display: grid;
		gap: 10px;
		margin: 12px 0 0;
		padding: 0;
		list-style: none;
	}
	.none li {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: 8px 12px;
	}
	.none .name {
		display: grid;
		flex: 1 1 150px;
		line-height: 1.35;
	}
	.fig {
		display: block;
		font-size: 30px;
		font-weight: 600;
		line-height: 1.15;
		font-variant-numeric: tabular-nums;
	}
	.fig small {
		font-size: 16px;
		font-weight: 500;
	}
	table {
		width: 100%;
		border-collapse: collapse;
		font-size: 14.5px;
	}
	th,
	td {
		padding: 9px 0;
		border-top: 1px solid var(--line);
		text-align: left;
		vertical-align: top;
	}
	thead th {
		border-top: 0;
		font-size: 13px;
		font-weight: 600;
		color: var(--ink-2);
	}
	tbody th {
		font-weight: 500;
	}
	tbody th .hint {
		display: block;
	}
	.num {
		padding-left: 14px;
		text-align: right;
		white-space: nowrap;
	}
	summary {
		min-height: 28px;
		font-size: 14.5px;
		font-weight: 600;
		cursor: pointer;
	}
	.heard {
		display: grid;
		gap: 8px;
		margin: 10px 0 0;
		padding: 0;
		list-style: none;
	}
	.heard li {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: 4px 12px;
	}
	.heard a {
		font-weight: 600;
	}
	@media (max-width: 760px) {
		.pad {
			padding: 16px;
		}
		.who h3 {
			font-size: 23px;
		}
		.answers {
			display: grid;
			grid-template-columns: repeat(2, minmax(0, 1fr));
		}
		.answers .wide {
			grid-column: 1 / -1;
		}
		.answers .btn {
			height: auto;
			min-height: 50px;
			white-space: normal;
		}
		.which .btn {
			min-height: 44px;
		}
		kbd {
			display: none;
		}
	}
</style>
