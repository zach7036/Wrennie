<script module lang="ts">
	import { api, type QuestionOutcome, type Resettled, type ReviewItem, type Said } from '$lib/api';
	import { number, plural } from '$lib/format';
	import { aBird, COUNTS_ONCE } from '$lib/text';
	import type { IconName } from './Icon.svelte';

	/** An answer that was given: to which recording, what was said, and what came of it. */
	export interface Answered {
		item: ReviewItem;
		said: Said;
		/** The answer, to take back. */
		review_id: number;
		/** The other bird, when it was said to be a different one. */
		named?: string;
		/** That bird has its own detection at that moment: this one isn't counted beside it. */
		once?: boolean;
		/** What the answer did to the bird's other detections. */
		changed?: Resettled;
		/** What it came to for the bird, when it answered Review's question about it. */
		question?: QuestionOutcome | null;
	}

	/** What an answer did to the bird's other detections, in words ("" when nothing). */
	function alsoChanged(changed: Resettled | undefined): string {
		const more = changed ? changed.established + changed.restored : 0;
		const held = changed ? changed.doubted + changed.withdrawn : 0;
		const out: string[] = [];
		if (more) out.push(`${number(more)} more of its detections now ${more === 1 ? 'counts' : 'count'}`);
		if (held) out.push(`${number(held)} more of its detections no longer ${held === 1 ? 'counts' : 'count'}`);
		const said = out.join(', and ');
		return said ? `${said.charAt(0).toUpperCase()}${said.slice(1)}.` : '';
	}

	/**
	 * What an answer did, to say right after it: a few words in bold, and a sentence after them
	 * (which may be empty). An answer to Review's question says what became of the bird; any other
	 * says what became of the recording.
	 */
	export function whatItDid(a: Answered): { lead: string; rest: string } {
		const name = a.item.common_name;
		const q = a.question;
		const gone =
			a.said === 'different'
				? `Moved to ${a.named ?? 'another bird'}.`
				: a.said === 'not_wild'
					? 'Marked as not a wild bird.'
					: a.said === 'not_bird'
						? 'Marked as no bird at all.'
						: a.said === 'other_bird'
							? 'Marked as another bird.'
							: 'That recording is ruled out.';
		if (q) {
			if (q.outcome === 'unsure') {
				return { lead: 'That’s fine.', rest: q.counted ? `${name} still counts, as “Identified by BirdNET”.` : `${name} isn’t counted. You can still confirm it later.` };
			}
			if (q.outcome === 'next') return { lead: gone, rest: a.said === 'no' || a.said === 'not_bird' ? 'Here is the next clearest one.' : 'Here is the next clearest recording.' };
			if (q.outcome === 'dropped') {
				return { lead: `${name} is ${q.counted ? 'off your list' : 'set aside'} for now.`, rest: 'Wrennie will only ask again if it gets a clearly better recording.' };
			}
			if (a.said !== 'yes') return { lead: gone, rest: `${name} stays on your list.` };
			if (q.counted) return { lead: `${name}: confirmed by you.`, rest: '' };
			const days = q.days ?? 0;
			return { lead: `${name} is on your list.`, rest: days > 1 ? `All ${plural(days, 'day')} it was heard now count.` : days === 1 ? 'The day it was heard now counts.' : '' };
		}
		const counted = a.item.status === 'confirmed' || a.item.status === 'verified';
		const also = alsoChanged(a.changed);
		switch (a.said) {
			case 'yes':
				return { lead: `${name}: confirmed by you.`, rest: [counted ? '' : 'This recording counts now.', also].filter(Boolean).join(' ') };
			case 'unsure':
				return { lead: 'That’s fine.', rest: 'Nothing changes.' };
			case 'different':
				return { lead: gone, rest: [a.once ? COUNTS_ONCE : 'BirdNET’s original answer is saved.', also].filter(Boolean).join(' ') };
			case 'not_wild':
				return { lead: gone, rest: ['It’s no longer counted. This won’t affect the bird’s other detections.', also].filter(Boolean).join(' ') };
			case 'not_bird':
				return { lead: gone, rest: ['It’s no longer counted.', also].filter(Boolean).join(' ') };
			default:
				return { lead: counted ? 'That recording is no longer counted.' : 'That recording still isn’t counted.', rest: also };
		}
	}

	/** What was said of a recording, as a mark in a list. */
	export function saidLabel(a: { said: Said; named?: string }): { label: string; icon: IconName; tone: 'yes' | 'no' | 'quiet' } {
		switch (a.said) {
			case 'yes':
				return { label: 'Confirmed', icon: 'check', tone: 'yes' };
			case 'no':
				return { label: 'Not it', icon: 'x', tone: 'no' };
			case 'different':
				return { label: a.named ? `It was ${aBird(a.named)}` : 'A different bird', icon: 'birds', tone: 'no' };
			case 'not_wild':
				return { label: 'Not a wild bird', icon: 'x', tone: 'quiet' };
			case 'not_bird':
				return { label: 'No bird at all', icon: 'x', tone: 'no' };
			case 'other_bird':
				return { label: 'Another bird', icon: 'birds', tone: 'no' };
			default:
				return { label: 'Can’t tell', icon: 'help', tone: 'quiet' };
		}
	}

	/** Take an answer back: the recording, and its bird, are as they were before it. */
	export async function undoAnswered(a: Pick<Answered, 'review_id'>): Promise<void> {
		await api.undoReview(a.review_id);
	}
</script>

<script lang="ts">
	/**
	 * The answers to "Do you hear that bird?", each with what it does written under it: yes, I hear
	 * it (with others or alone); no, another bird; no bird at all (a dog, a gate, the wind); can't
	 * tell. "Another bird" asks which: the one the station thinks it sounds like, any from the list,
	 * or one nobody knows. Under them, quietly, the last answer there is: not a wild bird.
	 *
	 * Asked as Review's question about the bird (`question`), a no drops only that recording and the
	 * next clearest is played; said no to each, the bird is set aside for now. Anywhere else (a spot
	 * check, an answer being changed) the answer is about that one recording.
	 */
	import BirdPicker from './BirdPicker.svelte';
	import Icon from './Icon.svelte';
	import { requestId, type FoundBird, type NoReason, type SoundAlike } from '$lib/api';
	import { nowPlaying } from '$lib/nowplaying.svelte';

	let {
		item,
		question = false,
		keys = false,
		explain = true,
		alike = null,
		busy = $bindable(false),
		onanswered
	}: {
		item: ReviewItem;
		/** The answer is to Review's question about the bird. */
		question?: boolean;
		/** Answer from the keyboard: Y; N (another bird: once more for "I don't know which", H for the
		 * bird it sounds like, E to choose one); B (no bird at all); C (can't tell; U too); W (not a wild bird). */
		keys?: boolean;
		/** Say under each answer what it does (not where an answer already given is being changed). */
		explain?: boolean;
		/** The bird the station thinks this one may be mixed up with: offered by name. */
		alike?: Pick<SoundAlike, 'sci_name' | 'common_name'> | null;
		busy?: boolean;
		/** (While what it promises isn't done, the next question isn't here, and no other answer is taken.) */
		onanswered: (a: Answered) => void | Promise<void>;
	} = $props();

	/** "No, another bird" was pressed: which one is asked. */
	let which = $state(false);
	/** Where it is asked: brought into view when it opens below the window's foot. */
	let what = $state<HTMLElement | null>(null);
	let picking = $state(false);
	let error = $state<string | null>(null);
	const uid = $props.id();

	const counted = $derived(item.status === 'confirmed' || item.status === 'verified');
	const other = $derived(alike && alike.sci_name !== item.sci_name ? alike : null);
	/** Whether another recording of the bird is played after a no to this one. */
	const another = $derived(!!item.recording && item.recording.n < item.recording.of);

	/** Whether the sound of it is learned from (the sound check's: Wrennie's own recordings only). */
	const learns = $derived(item.learns ?? true);
	const NOISE = $derived(`A dog, a gate or the wind${learns ? '. Wrennie learns the sound' : ''}`);
	const and = $derived(learns ? '. Wrennie learns the sound' : '');

	// What each answer does, in a few words under it.
	const does = $derived.by(() => {
		if (!question) {
			return {
				yes: `${counted ? 'Keeps it' : 'Counts it'}, confirmed by you${and}`,
				no: counted ? 'Removes this recording from your counts' : 'Leaves this recording out of your counts',
				noise: NOISE,
				unsure: 'Nothing changes'
			};
		}
		const days = item.heard_days ?? 0;
		return {
			yes: `${item.counts ? 'Confirms it' : days > 1 ? `Adds it, with all ${plural(days, 'day')}` : 'Adds it to your list'}${and}`,
			no: another ? 'Rules out this recording and plays the next' : item.counts ? 'Rules out this recording and takes the bird off your list for now' : 'Rules out this recording and sets the bird aside for now',
			noise: NOISE,
			unsure: 'Nothing changes, and it won’t be asked again'
		};
	});

	async function run(work: () => Promise<Answered>) {
		if (busy) return;
		busy = true;
		error = null;
		try {
			const done = await work();
			void nowPlaying.check();
			await onanswered(done);
		} catch (e) {
			error = e instanceof Error ? e.message : String(e);
		} finally {
			busy = false;
		}
	}

	const answer = (verdict: 'yes' | 'no' | 'unsure', reason?: NoReason) =>
		run(async () => {
			const r = await api.review(item.id, verdict, requestId(), { reason, question: question || undefined });
			return { item, said: reason ?? verdict, review_id: r.review_id, changed: r.changed, question: r.question };
		});
	/** It was another bird: the one chosen from the list, or the one the station says it sounds like. */
	const different = (bird: Pick<FoundBird, 'sci_name' | 'common_name'>) =>
		run(async () => {
			const r = await api.changeBird(item.id, bird.sci_name, requestId(), false, question);
			return { item, said: 'different', review_id: r.review_id, named: bird.common_name, once: r.counted_already, changed: r.changed, question: r.question };
		});

	$effect(() => {
		if (which && what) what.scrollIntoView({ block: 'nearest' });
	});

	$effect(() => {
		if (!keys) return;
		const onKey = (e: KeyboardEvent) => {
			if (e.metaKey || e.ctrlKey || e.altKey || picking) return;
			if (e.target instanceof HTMLElement && e.target.closest('input:not([type="checkbox"]), textarea, select, dialog')) return;
			const key = e.key.toLowerCase();
			const verdict = ({ y: 'yes', c: 'unsure', u: 'unsure' } as const)[key as 'y' | 'c' | 'u'];
			// One press, one answer: a key held down would go on to answer for birds nobody has heard yet.
			if (e.repeat) return;
			if (verdict) answer(verdict);
			else if (key === 'n') {
				if (!which) which = true;
				else answer('no', 'other_bird');
			} else if (key === 'h' && other) different(other);
			else if (key === 'e' && which) picking = true;
			else if (key === 'b') answer('no', 'not_bird');
			else if (key === 'w') answer('no', 'not_wild');
			else return;
			e.preventDefault();
		};
		window.addEventListener('keydown', onKey);
		return () => window.removeEventListener('keydown', onKey);
	});
</script>

<div class="review-answer">
	{#if error}<p class="err" role="alert">{error}</p>{/if}
	<div class="answers">
		<div class="choice first">
			<button class="btn btn-ink ans" type="button" onclick={() => answer('yes')} disabled={busy} aria-describedby={explain ? `${uid}-yes` : undefined}>
				<Icon name="check" size={18} weight={2.25} />Yes, I hear it{#if keys}<kbd>Y</kbd>{/if}
			</button>
			{#if explain}<span class="does" id="{uid}-yes">{does.yes}</span>{/if}
		</div>
		<div class="choice">
			<button class="btn btn-line ans" type="button" onclick={() => (which = !which)} disabled={busy} aria-expanded={which} aria-controls={which ? `${uid}-which` : undefined} aria-describedby={explain ? `${uid}-no` : undefined}>
				No, another bird{#if keys}<kbd>N</kbd>{/if}
			</button>
			{#if explain}<span class="does" id="{uid}-no">{does.no}</span>{/if}
		</div>
		<div class="choice">
			<button class="btn btn-line ans" type="button" onclick={() => answer('no', 'not_bird')} disabled={busy} aria-describedby={explain ? `${uid}-noise` : undefined}>
				No bird at all{#if keys}<kbd>B</kbd>{/if}
			</button>
			{#if explain}<span class="does" id="{uid}-noise">{does.noise}</span>{/if}
		</div>
		<div class="choice">
			<button class="btn btn-quiet ans" type="button" onclick={() => answer('unsure')} disabled={busy} aria-describedby={explain ? `${uid}-unsure` : undefined}>
				Can’t tell{#if keys}<kbd>C</kbd>{/if}
			</button>
			{#if explain}<span class="does" id="{uid}-unsure">{does.unsure}</span>{/if}
		</div>
	</div>

	{#if which}
		<div class="what" id="{uid}-which" role="group" aria-label="Which bird it is" bind:this={what}>
			{#if other}
				<button class="btn btn-line sm" type="button" onclick={() => different(other)} disabled={busy}>
					It’s {aBird(other.common_name)}{#if keys}<kbd>H</kbd>{/if}
				</button>
			{/if}
			<button class="btn btn-line sm" type="button" onclick={() => (picking = true)} disabled={busy}>Choose the bird…{#if keys}<kbd>E</kbd>{/if}</button>
			<button class="btn btn-line sm" type="button" onclick={() => answer('no', 'other_bird')} disabled={busy}>
				I don’t know which{#if keys}<kbd>N</kbd>{/if}
			</button>
		</div>
	{/if}
	<p class="wild">
		<button class="wild-link" type="button" onclick={() => answer('no', 'not_wild')} disabled={busy} title="It won’t be counted, and it won’t affect the bird’s other detections">
			Not a wild bird: a recording, a pet bird or the TV
		</button>
	</p>

	<BirdPicker
		bind:open={picking}
		exclude={item.sci_name}
		title="Which bird is it?"
		lead="The recording will move to the bird you choose. BirdNET’s original answer is saved, so you can undo this."
		onchoose={different}
	/>
</div>

<style>
	.review-answer {
		display: flex;
		flex-direction: column;
		gap: 12px;
		min-width: 0;
		container-type: inline-size;
	}
	.err {
		color: var(--danger);
		font-size: 14px;
	}
	/* The answers side by side, each a share of the row, with what it does under it. */
	.answers {
		display: flex;
		gap: 10px;
	}
	.choice {
		display: flex;
		flex: 1 1 0;
		flex-direction: column;
		gap: 6px;
		min-width: 0;
	}
	.choice.first {
		flex-grow: 1.25;
	}
	.ans {
		width: 100%;
		height: 48px;
		padding: 0 10px;
		font-size: 15px;
	}
	.does {
		padding: 0 4px;
		font-size: 12.5px;
		line-height: 1.35;
		text-align: center;
		text-wrap: balance;
		color: var(--ink-2);
	}
	kbd {
		display: inline-grid;
		place-items: center;
		min-width: 20px;
		height: 20px;
		padding: 0 5px;
		border-radius: 6px;
		background: var(--sunken);
		color: var(--ink-2);
		font-family: var(--sans);
		font-size: 11px;
		font-weight: 600;
		line-height: 1;
	}
	.btn-ink kbd {
		background: color-mix(in oklab, var(--on-primary) 20%, transparent);
		color: var(--on-primary);
	}
	.btn-quiet kbd,
	.what kbd {
		background: var(--surface);
		border: 1px solid var(--line-2);
	}
	.wild {
		text-align: center;
	}
	.wild-link {
		min-height: 24px;
		border: 0;
		background: none;
		padding: 0;
		color: var(--ink-2);
		font-size: 14px;
		font-weight: 600;
		text-decoration: underline;
		text-decoration-color: var(--line-2);
		text-underline-offset: 3px;
	}
	.wild-link:hover {
		color: var(--ink);
		text-decoration-color: currentColor;
	}
	.what {
		display: flex;
		flex-wrap: wrap;
		justify-content: center;
		gap: 8px;
		scroll-margin: 24px 0;
	}
	/* (On a phone the bars along its top and its foot cover the page's ends.) */
	@media (max-width: 760px) {
		.what {
			scroll-margin: 76px 0 104px;
		}
	}
	.what .btn {
		gap: 7px;
	}
	@container (max-width: 640px) {
		kbd {
			display: none;
		}
	}
	/* A phone: the yes the full width, the two noes side by side under it, then the last. */
	@container (max-width: 520px) {
		.answers {
			display: grid;
			grid-template-columns: repeat(2, minmax(0, 1fr));
		}
		.choice.first,
		.choice:last-child {
			grid-column: 1 / -1;
		}
		.ans {
			height: 50px;
		}
		.wild-link {
			min-height: 44px;
		}
		.what .btn {
			width: 100%;
			min-height: 44px;
			height: auto;
			white-space: normal;
		}
	}
</style>
