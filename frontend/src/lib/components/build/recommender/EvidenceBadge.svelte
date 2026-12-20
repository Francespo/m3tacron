<script lang="ts">
	import type { RecommenderEvidence } from '$lib/build/types';

	let { evidence }: { evidence: RecommenderEvidence } = $props();

	const winPercent = $derived.by(() => {
		const rate = Number(evidence?.win_rate ?? 0);
		if (!Number.isFinite(rate)) return '0';
		return (rate * 100).toFixed(1).replace(/\.0$/, '');
	});
</script>

{#if evidence?.show_badge === true}
	<span
		class="inline-flex flex-wrap items-center gap-x-1 gap-y-0.5 rounded-full border border-emerald-500/30 bg-emerald-500/10 px-2 py-0.5 text-[10px] font-mono text-emerald-200"
		title={`${evidence.games} games, ${evidence.wins} wins, ${evidence.lists} lists`}
	>
		<span>{evidence.games} games</span>
		<span class="text-emerald-300/40" aria-hidden="true">·</span>
		<span>{winPercent}% WR</span>
		<span class="text-emerald-300/40" aria-hidden="true">·</span>
		<span>{evidence.lists} lists</span>
	</span>
{/if}
