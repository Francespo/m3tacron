<script lang="ts">
	import FactionIcon from '$lib/components/FactionIcon.svelte';
	import StatIcon from '$lib/components/StatIcon.svelte';
	import { slotFontClass } from '$lib/build/slots';

	export interface PickerOption {
		id: string;
		name: string;
		meta?: string;
		kind?: 'pilot' | 'upgrade' | 'ship';
		faction?: string;
		type?: string;
	}

	let {
		label,
		selected,
		options,
		onToggle,
		onClear,
		placeholder = 'Search cards...',
	}: {
		label: string;
		selected: string[];
		options: PickerOption[];
		onToggle: (id: string) => void;
		onClear?: () => void;
		placeholder?: string;
	} = $props();

	let open = $state(false);
	let search = $state('');

	const selectedSet = $derived(new Set(selected));
	const selectedOptions = $derived(
		selected.map((id) => options.find((option) => option.id === id) ?? { id, name: id }),
	);
	const filtered = $derived.by(() => {
		const q = search.trim().toLowerCase();
		const list = q
			? options.filter((option) =>
					[option.name, option.id, option.meta ?? '', option.type ?? '']
						.join(' ')
						.toLowerCase()
						.includes(q),
				)
			: options;
		return list.slice(0, 80);
	});
	const inputClass =
		'w-full bg-black border border-border-dark rounded-md px-2.5 py-2 text-xs text-primary placeholder:text-secondary/50 focus:outline-none focus:border-white/50';
</script>

<div class="rounded-md border border-border-dark bg-black/25 p-2 space-y-1.5 min-w-0">
	<div class="flex items-center justify-between gap-2 min-w-0">
		<button
			type="button"
			onclick={() => (open = !open)}
			aria-expanded={open}
			class="min-w-0 flex-1 flex items-center justify-between gap-2 text-left px-1 py-1 rounded hover:bg-white/[0.04]"
		>
			<span class="min-w-0 text-[10px] font-mono uppercase tracking-wider text-secondary break-words">
				{label} ({selected.length})
			</span>
			<span class="shrink-0 text-[10px] font-mono text-secondary/70" aria-hidden="true">
				{open ? '▴' : '▾'}
			</span>
		</button>
		{#if selected.length && onClear}
			<button
				type="button"
				onclick={onClear}
				class="shrink-0 px-1.5 py-1 rounded border border-border-dark text-[10px] font-mono text-secondary hover:text-primary hover:border-white/35"
			>
				Clear
			</button>
		{/if}
	</div>

	{#if selectedOptions.length}
		<div class="flex flex-wrap gap-1">
			{#each selectedOptions as option (`${option.kind ?? ''}:${option.id}`)}
				<span class="inline-flex max-w-full items-center gap-1 rounded-full border border-white/25 bg-white/[0.06] px-1.5 py-0.5 text-[10px] font-mono text-primary">
					<span class="truncate max-w-[180px]">{option.name}</span>
					<button
						type="button"
						onclick={() => onToggle(option.id)}
						class="shrink-0 w-4 h-4 inline-flex items-center justify-center rounded-full text-secondary hover:text-primary"
						aria-label={`Remove ${option.name}`}
					>
						×
					</button>
				</span>
			{/each}
		</div>
	{/if}

	{#if open}
		<div class="space-y-1.5 pt-0.5">
			<input
				type="search"
				bind:value={search}
				{placeholder}
				class={inputClass}
				aria-label={`Search ${label}`}
			/>
			<div class="max-h-48 overflow-y-auto custom-scrollbar space-y-1 pr-0.5" role="list" aria-label={label}>
				{#if filtered.length === 0}
					<p class="text-[11px] font-mono text-secondary/70 px-1 py-2">No matches.</p>
				{/if}
				{#each filtered as option (`${option.kind ?? ''}:${option.id}`)}
					{@const active = selectedSet.has(option.id)}
					<button
						type="button"
						onclick={() => onToggle(option.id)}
						aria-pressed={active}
						class="w-full min-w-0 flex items-center gap-2 rounded-md border px-2 py-1.5 text-left transition-colors {active
							? 'border-white/50 bg-white/[0.08] text-primary'
							: 'border-border-dark bg-terminal-panel text-secondary hover:text-primary hover:border-white/30'}"
					>
						{#if option.kind === 'pilot' && option.faction}
							<FactionIcon faction={option.faction} size="xs" className="shrink-0" />
						{:else if option.kind === 'upgrade'}
							<i
								class="xwing-miniatures-font xwing-miniatures-font-{slotFontClass(option.type)} shrink-0 text-xs leading-none text-secondary"
								aria-hidden="true"
							></i>
						{:else if option.kind === 'ship'}
							<StatIcon type={option.id} size="0.9rem" isShip={true} className="shrink-0" />
						{/if}
						<span class="min-w-0 flex-1">
							<span class="block text-[11px] font-sans font-semibold truncate">{option.name}</span>
							{#if option.meta}
								<span class="block text-[9px] font-mono text-secondary/65 truncate">{option.meta}</span>
							{/if}
						</span>
						{#if active}
							<span class="shrink-0 text-[10px] font-mono text-primary" aria-hidden="true">✓</span>
						{/if}
					</button>
				{/each}
			</div>
		</div>
	{/if}
</div>
