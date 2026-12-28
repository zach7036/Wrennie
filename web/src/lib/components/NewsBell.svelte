<script lang="ts">
	/**
	 * The bell: what is new at the station today, a click away from any page. A gold dot says there
	 * is something that hasn't been looked at; opening the list is looking at it.
	 */
	import { untrack } from 'svelte';
	import { auth } from '$lib/auth.svelte';
	import { dismissable } from '$lib/dismiss';
	import { isoDay, time } from '$lib/format';
	import { news, storyKey } from '$lib/news.svelte';
	import { station } from '$lib/station.svelte';
	import BirdArt from './BirdArt.svelte';
	import Icon from './Icon.svelte';

	let open = $state(false);
	// Which were new when the list was opened: they keep their mark while it is open.
	let fresh = $state<Set<string>>(new Set());

	function toggle() {
		open = !open;
		if (!open) return;
		fresh = new Set();
		look();
		void news.load();
	}

	/** Everything in the open list has been seen now. */
	function look() {
		const unseen = news.items.filter((s) => news.isFresh(s)).map(storyKey);
		if (!unseen.length) return;
		fresh = new Set([...fresh, ...unseen]);
		news.markSeen();
	}

	// Also what arrives while the list is open: it is read there, so the bell gets no dot for it.
	$effect(() => {
		if (open && news.items.length) untrack(look);
	});

	// A time is given only to what happened today: a bird that has gone quiet carries the moment
	// it was last heard, days ago, and its sentence already says which day that was.
	const today = $derived(isoDay(Date.now(), station.tz));
	const happenedToday = (s: (typeof news.items)[number]) => isoDay(s.utc_ms, station.tz) === today;

	const where = (s: (typeof news.items)[number]) => (s.event_id != null ? `/detections/${s.event_id}` : s.species_id != null ? `/birds/${s.species_id}` : '/');
</script>

<div class="bell" use:dismissable={() => (open = false)}>
	<button
		class="trigger"
		type="button"
		onclick={toggle}
		aria-expanded={open}
		aria-controls="news-panel"
		aria-label={news.fresh ? `What’s new: ${news.fresh} since you last looked` : 'What’s new'}
	>
		<Icon name="bell" size={20} />
		{#if news.fresh > 0}<span class="pip" aria-hidden="true"></span>{/if}
	</button>
	{#if open}
		<div class="panel" id="news-panel" role="group" aria-label="What’s new">
			<p class="head">What’s new today</p>
			{#if news.items.length}
				<ul>
					{#each news.items as s (storyKey(s))}
						<li>
							<a href={where(s)} onclick={() => (open = false)}>
								{#if s.sci_name}
									<BirdArt sci={s.sci_name} size={44} radius={11} />
								{:else}
									<span class="icon-tile" aria-hidden="true"><Icon name="sparkle" size={20} /></span>
								{/if}
								<span class="text">
									<span class="title">{s.title}</span>
									<span class="body">{s.body}</span>
									{#if happenedToday(s)}<span class="when">{time(s.utc_ms, station.tz)}</span>{/if}
								</span>
								<!-- Not looked at before: the same gold dot the bell wears. -->
								{#if fresh.has(storyKey(s))}<span class="unread"><span class="visually-hidden">Not seen before</span></span>{/if}
							</a>
						</li>
					{/each}
				</ul>
			{:else}
				<p class="none">Nothing unusual yet today. Birds that are new here, back after a long time or rare for the area will show up here.</p>
			{/if}
			<!-- Earlier days are told in Insights; what reaches a phone is chosen in Settings. -->
			<p class="foot">
				<a href="/insights" onclick={() => (open = false)}>This week’s findings<Icon name="arrowRight" size={14} /></a>
				{#if auth.can('admin')}<a class="quiet" href="/station/settings/notifications" onclick={() => (open = false)}>Set up alerts</a>{/if}
			</p>
		</div>
	{/if}
</div>

<style>
	.bell {
		position: relative;
	}
	.trigger {
		position: relative;
		display: grid;
		place-items: center;
		width: 44px;
		height: 44px;
		padding: 0;
		border: 1px solid var(--line);
		border-radius: 50%;
		background: var(--surface);
		color: var(--ink-2);
	}
	.trigger:hover,
	.trigger[aria-expanded='true'] {
		border-color: var(--line-2);
		color: var(--ink);
	}
	.pip {
		position: absolute;
		top: 9px;
		right: 10px;
		width: 10px;
		height: 10px;
		border: 2px solid var(--surface);
		border-radius: 50%;
		background: var(--gold);
	}
	.panel {
		position: absolute;
		top: calc(100% + 10px);
		right: 0;
		z-index: 40;
		display: flex;
		flex-direction: column;
		width: min(400px, calc(100vw - 24px));
		max-height: min(560px, calc(100dvh - 120px));
		padding: 8px;
		border: 1px solid var(--line);
		border-radius: 20px;
		background: var(--surface);
		box-shadow: var(--shadow-lg);
		overflow-y: auto;
	}
	.head {
		padding: 10px 12px 8px;
		font-size: 15px;
		font-weight: 700;
		letter-spacing: -0.01em;
	}
	ul {
		list-style: none;
		margin: 0;
		padding: 0;
	}
	li a {
		display: flex;
		align-items: flex-start;
		gap: 12px;
		padding: 10px 12px;
		border-radius: 14px;
		color: var(--ink);
	}
	li a:hover {
		background: var(--sunken);
	}
	.text {
		display: flex;
		flex-direction: column;
		gap: 2px;
		min-width: 0;
	}
	.text {
		flex: 1;
	}
	.unread {
		flex: none;
		width: 9px;
		height: 9px;
		margin-top: 6px;
		border-radius: 50%;
		background: var(--gold);
	}
	.title {
		font-size: 14.5px;
		font-weight: 650;
		line-height: 1.3;
	}
	.body {
		font-size: 13.5px;
		line-height: 1.4;
		color: var(--ink-2);
	}
	.when {
		font-size: 12.5px;
		color: var(--ink-3);
	}
	.none {
		padding: 6px 12px 14px;
		font-size: 14px;
		color: var(--ink-2);
	}
	.foot {
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: 12px;
		margin-top: 4px;
		padding: 12px;
		border-top: 1px solid var(--line);
		font-size: 13.5px;
		font-weight: 600;
	}
	.foot a {
		display: inline-flex;
		align-items: center;
		gap: 6px;
	}
	.foot .quiet {
		color: var(--ink-2);
		font-weight: 550;
	}
	@media (max-width: 1023px) {
		.trigger {
			width: 40px;
			height: 40px;
		}
		.panel {
			position: fixed;
			top: calc(60px + env(safe-area-inset-top));
			right: 12px;
			left: 12px;
			width: auto;
		}
	}
</style>
