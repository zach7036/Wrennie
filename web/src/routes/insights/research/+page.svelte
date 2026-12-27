<script lang="ts">
	/**
	 * Research: the way in to the numbers behind the birds. Each card is a page of its own; the
	 * last is a file to take away.
	 */
	import Icon, { type IconName } from '$components/Icon.svelte';
	import TopicHeader from '$components/insights/TopicHeader.svelte';
	import { insights, RESEARCH_PAGES } from '$lib/insights';
</script>

<svelte:head><title>Research · Insights · Wrennie</title></svelte:head>

<TopicHeader title="Research" description="Detailed charts and data, for anyone who wants to dig deeper." />

<ul class="cards">
	{#each RESEARCH_PAGES as p (p.href)}
		<li>
			<a class="card research-card" href={p.href}>
				<span class="icon-tile"><Icon name={p.icon as IconName} size={20} /></span>
				<span class="text"><span class="name">{p.title}</span><span class="about">{p.about}</span></span>
			</a>
		</li>
	{/each}
	<li>
		<a class="card research-card" href={insights.detectionsCsvUrl({})} download>
			<span class="icon-tile"><Icon name="download" size={20} /></span>
			<span class="text"><span class="name">Download everything</span><span class="about">A spreadsheet of every detection with its score, including the ones that weren’t counted.</span></span>
		</a>
	</li>
</ul>

<style>
	.cards {
		display: grid;
		grid-template-columns: repeat(2, minmax(0, 1fr));
		gap: 14px;
		margin: 0;
		padding: 0;
		list-style: none;
	}
	.research-card {
		display: flex;
		align-items: flex-start;
		gap: 16px;
		height: 100%;
		padding: 20px 22px;
		color: var(--ink);
	}
	.research-card:hover {
		border-color: var(--line-2);
	}
	.research-card:hover .name {
		color: var(--moss-ink);
	}
	.text {
		display: flex;
		flex-direction: column;
		gap: 3px;
		min-width: 0;
	}
	.name {
		font-size: 16.5px;
		font-weight: 650;
	}
	.about {
		font-size: 14px;
		line-height: 1.45;
		color: var(--ink-2);
	}
	@media (max-width: 760px) {
		.cards {
			grid-template-columns: minmax(0, 1fr);
		}
	}
</style>
