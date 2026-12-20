<script lang="ts">
	import type { RecommenderNeuralMeta, RecommenderSource } from '$lib/build/types';

	let {
		source,
		neuralMeta,
	}: {
		source: RecommenderSource;
		neuralMeta: RecommenderNeuralMeta | null;
	} = $props();

	function pct(value: number | null | undefined): string {
		if (value === null || value === undefined || !Number.isFinite(Number(value))) return '—';
		return `${(Number(value) * 100).toFixed(1).replace(/\.0$/, '')}%`;
	}
</script>

{#if source === 'neural_v2' && neuralMeta}
	<span
		class="inline-flex flex-wrap items-center gap-x-1 gap-y-0.5 rounded-full border border-white/25 bg-white/[0.06] px-2 py-0.5 text-[10px] font-mono text-secondary"
		title="Experimental neural_v2 proposal"
	>
		<span class="text-primary">Neural {neuralMeta.model_version}</span>
		{#if neuralMeta.predicted_wr_vs_meta !== null && neuralMeta.predicted_wr_vs_meta !== undefined}
			<span class="text-secondary/40" aria-hidden="true">·</span>
			<span>Pred {pct(neuralMeta.predicted_wr_vs_meta)}</span>
		{/if}
		{#if neuralMeta.sim_wr_vs_meta !== null && neuralMeta.sim_wr_vs_meta !== undefined}
			<span class="text-secondary/40" aria-hidden="true">·</span>
			<span>Sim {pct(neuralMeta.sim_wr_vs_meta)}</span>
		{/if}
		{#if neuralMeta.sim_games}
			<span class="text-secondary/40" aria-hidden="true">·</span>
			<span>{neuralMeta.sim_games} games</span>
		{/if}
		{#if neuralMeta.novelty_score !== null && neuralMeta.novelty_score !== undefined}
			<span class="text-secondary/40" aria-hidden="true">·</span>
			<span>Novelty {Number(neuralMeta.novelty_score).toFixed(2)}</span>
		{/if}
	</span>
{/if}
