<script lang="ts">
	/**
	 * Today's card for a station with no alerts set up: what one looks like on a phone, and the way to
	 * its steps. The alert is an example, in the words a real one has.
	 */
	import { clockTime } from '$lib/format';
	import { station } from '$lib/station.svelte';

	let { onlater }: { /** "Not now": the card is closed for good. */ onlater: () => void } = $props();
</script>

<section class="card invite" aria-labelledby="invite-title">
	<div class="alert" role="img" aria-label="An example of an alert: Fox Sparrow is new here">
		<img src="/icons/icon-192.png" alt="" width="38" height="38" />
		<div class="says">
			<span class="top"><b>Fox Sparrow is new here</b><span>now</span></span>
			<span class="where">Heard at {station.info?.name ?? 'your station'} at {clockTime(7 * 60 + 42)}</span>
		</div>
	</div>
	<div class="words">
		<h2 id="invite-title">Get an alert on your phone when a new bird visits</h2>
		<p>It takes about a minute, and there’s no app to install.</p>
	</div>
	<div class="actions">
		<a class="btn btn-ink sm" href="/station/settings/notifications?add=phone">Set it up</a>
		<button class="btn btn-quiet sm" type="button" onclick={onlater}>Not now</button>
	</div>
</section>

<style>
	.invite {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: 14px 22px;
		margin-bottom: 22px;
		padding: 14px 18px;
	}
	/* Dark in both themes, as the picture of an alert in Settings is. */
	.alert {
		flex: 0 1 318px;
		display: flex;
		align-items: center;
		gap: 11px;
		min-width: 0;
		padding: 12px 14px;
		border-radius: 18px;
		background: var(--deep);
		color: var(--on-deep);
	}
	img {
		flex: none;
		border: 1px solid var(--deep-line);
		border-radius: 10px;
	}
	.says {
		flex: 1;
		display: flex;
		flex-direction: column;
		gap: 1px;
		min-width: 0;
		font-size: 12.5px;
		line-height: 1.4;
		color: var(--on-deep-2);
	}
	.top {
		display: flex;
		align-items: baseline;
		justify-content: space-between;
		gap: 8px;
	}
	b {
		font-size: 14px;
		font-weight: 650;
		color: var(--on-deep);
	}
	/* (A station can have a long name. A phone cuts a long line short too.) */
	.where {
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}
	.words {
		flex: 1 1 260px;
		min-width: 0;
	}
	h2 {
		font-size: 16.5px;
		font-weight: 650;
		line-height: 1.35;
		letter-spacing: -0.005em;
	}
	p {
		margin-top: 2px;
		font-size: 14px;
		color: var(--ink-3);
	}
	.actions {
		display: flex;
		gap: 8px;
	}
	@media (max-width: 560px) {
		.alert {
			flex-basis: 100%;
		}
	}
</style>
