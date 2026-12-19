<script lang="ts">
	import type {
		BuildCatalog,
		CatalogObstacle,
		SquadDocument,
		ValidationResult,
	} from '$lib/build/types';

	let {
		catalog,
		squad,
		validation,
		onToggleObstacle,
		onResetObstacles,
	}: {
		catalog: BuildCatalog;
		squad: SquadDocument;
		validation?: ValidationResult | null;
		onToggleObstacle: (obstacleId: string) => void;
		onResetObstacles: () => void;
	} = $props();

	type ObstacleCategory = 'asteroid' | 'debris' | 'gas';

	const TYPE_META: Record<ObstacleCategory, { label: string; shortLabel: string; color: string }> = {
		asteroid: { label: 'Asteroids', shortLabel: 'Asteroid', color: '#f59e0b' },
		debris: { label: 'Debris Clouds', shortLabel: 'Debris', color: '#38bdf8' },
		gas: { label: 'Gas Clouds', shortLabel: 'Gas Cloud', color: '#a78bfa' },
	};
	const TYPE_ORDER: ObstacleCategory[] = ['asteroid', 'debris', 'gas'];

	let activeType = $state<ObstacleCategory>('asteroid');

	const required = $derived(catalog.rules?.obstacles_required ?? 3);
	const obstacles = $derived(catalog.obstacles ?? []);
	const selectedIds = $derived(squad.obstacles ?? []);
	const obstacleById = $derived(
		new Map<string, CatalogObstacle>(obstacles.map((obstacle) => [obstacle.id, obstacle])),
	);
	const selectedObstacles = $derived(
		selectedIds.map(
			(id) =>
				obstacleById.get(id) ?? {
					id,
					xws: id,
					name: id,
					category: 'asteroid',
					type: 'Obstacle',
				},
		),
	);
	const countOk = $derived(selectedIds.length === required);
	const maxReached = $derived(selectedIds.length >= required);
	const visibleObstacles = $derived(
		obstacles.filter((obstacle) => (obstacle.category || 'asteroid') === activeType),
	);
	const obstaclesErrors = $derived(
		(validation?.errors ?? []).filter(
			(issue) => issue.path?.startsWith('obstacles') || issue.code.includes('obstacle'),
		),
	);

	function categoryFor(obstacle: CatalogObstacle): ObstacleCategory {
		const value = String(obstacle.category || '').toLowerCase();
		if (value === 'debris' || value === 'gas' || value === 'asteroid') return value;
		return 'asteroid';
	}

	function metaFor(obstacle: CatalogObstacle) {
		return TYPE_META[categoryFor(obstacle)];
	}

	function countFor(category: ObstacleCategory): number {
		return obstacles.filter((obstacle) => categoryFor(obstacle) === category).length;
	}

	function isSelected(obstacleId: string): boolean {
		return selectedIds.includes(obstacleId);
	}

	function optionTitle(obstacle: CatalogObstacle): string {
		const sources = (obstacle.sources ?? []).join(' · ');
		return sources ? `${obstacle.name} — ${sources}` : obstacle.name;
	}
</script>

<section
	class="rounded-lg border border-border-dark bg-terminal-panel overflow-hidden"
	aria-labelledby="build-obstacles-heading"
>
	<div class="p-3 sm:p-4 space-y-3">
		<div class="flex flex-wrap items-start justify-between gap-2">
			<div class="min-w-0 flex-1">
				<div class="flex flex-wrap items-center gap-2">
					<h2
						id="build-obstacles-heading"
						class="text-sm font-mono font-bold uppercase tracking-widest text-primary"
					>
						Obstacles
					</h2>
					<span
						class="px-1.5 py-0.5 rounded border text-[10px] font-mono font-bold {countOk
							? 'border-emerald-500/35 bg-emerald-500/10 text-emerald-300'
							: 'border-amber-500/40 bg-amber-500/10 text-amber-300'}"
					>
						{selectedIds.length}/{required}
					</span>
				</div>
				<p class="mt-1 text-[11px] font-mono text-secondary/70 leading-relaxed">
					Choose exactly {required} unique Standard obstacles from official non-Epic products.
				</p>
			</div>
			<button
				type="button"
				onclick={onResetObstacles}
				class="shrink-0 px-2 py-1 rounded-md border border-border-dark text-[10px] font-mono text-secondary hover:text-primary hover:border-primary/40 transition-colors"
				title="Restore the default Standard obstacle set"
			>
				Reset defaults
			</button>
		</div>

		<!-- Selected obstacles -->
		<div class="space-y-1.5">
			<p class="text-[10px] font-mono uppercase tracking-widest text-secondary/60">Selected</p>
			{#if selectedObstacles.length > 0}
				<div class="flex flex-wrap gap-1.5">
					{#each selectedObstacles as obstacle, index (obstacle.id + ':' + index)}
						{@const meta = metaFor(obstacle)}
						<button
							type="button"
							onclick={() => onToggleObstacle(obstacle.id)}
							class="inline-flex items-center gap-1.5 max-w-full rounded-md border border-primary/40 bg-white/5 px-2 py-1 text-[11px] font-mono text-primary hover:bg-white/10 transition-colors"
							aria-label={`Remove ${obstacle.name}`}
							title={`Remove ${obstacle.name}`}
						>
							<span
								class="w-1.5 h-1.5 rounded-full shrink-0"
								style="background: {meta.color}"
							></span>
							<span class="min-w-0 break-words leading-snug">{obstacle.name}</span>
							<span class="text-secondary/60 shrink-0" aria-hidden="true">×</span>
						</button>
					{/each}
				</div>
			{:else}
				<p class="text-[11px] font-mono text-amber-300/90">
					No obstacles selected. Pick {required} to complete the squad.
				</p>
			{/if}
		</div>

		<!-- Type tabs + option pool -->
		<div class="space-y-2">
			<div class="flex flex-wrap gap-1" role="tablist" aria-label="Obstacle types">
				{#each TYPE_ORDER as type (type)}
					<button
						type="button"
						role="tab"
						aria-selected={activeType === type}
						onclick={() => (activeType = type)}
						class="px-2.5 py-1 rounded-md border text-[10px] font-mono transition-colors {activeType === type
							? 'border-primary/60 bg-white/5 text-primary'
							: 'border-border-dark text-secondary hover:text-primary hover:border-primary/40'}"
					>
						{TYPE_META[type].label}
						<span class="text-secondary/50"> ({countFor(type)})</span>
					</button>
				{/each}
			</div>

			<div class="grid grid-cols-2 xl:grid-cols-3 2xl:grid-cols-4 gap-1.5">
				{#each visibleObstacles as obstacle (obstacle.id)}
					{@const selected = isSelected(obstacle.id)}
					{@const meta = metaFor(obstacle)}
					<button
						type="button"
						onclick={() => onToggleObstacle(obstacle.id)}
						aria-pressed={selected}
						disabled={!selected && maxReached}
						title={!selected && maxReached
							? `${required} obstacles selected — remove one to swap`
							: optionTitle(obstacle)}
						class="min-w-0 flex items-center gap-1.5 rounded-md border px-2 py-2 text-left transition-colors {selected
							? 'border-primary/70 bg-white/10 text-primary'
							: maxReached
								? 'border-border-dark/60 bg-black/20 text-secondary/40 cursor-not-allowed'
								: 'border-border-dark bg-black/30 text-secondary hover:text-primary hover:border-primary/40'}"
					>
						<span
							class="w-2 h-2 rounded-full shrink-0 {selected ? '' : maxReached ? 'opacity-30' : 'opacity-80'}"
							style="background: {meta.color}"
						></span>
						<span class="min-w-0 flex-1 break-words text-[11px] font-mono leading-snug">{obstacle.name}</span>
					</button>
				{/each}
			</div>
			{#if maxReached}
				<p class="text-[10px] font-mono text-secondary/50">
					{required} selected — remove one to swap it.
				</p>
			{/if}
		</div>

		{#if obstaclesErrors.length > 0}
			<div class="rounded-md border border-red-500/30 bg-red-950/20 px-2.5 py-2" role="alert">
				<ul class="space-y-1">
					{#each obstaclesErrors as issue, index (issue.code + ':' + issue.path + ':' + index)}
						<li class="text-[11px] font-mono text-red-200 leading-snug">• {issue.message}</li>
					{/each}
				</ul>
			</div>
		{/if}
	</div>
</section>
