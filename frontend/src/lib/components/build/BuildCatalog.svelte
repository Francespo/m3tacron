<script lang="ts">
	import type { BuildCatalog, CatalogPilot, SquadDocument } from '$lib/build/types';
	import { FACTION_LABELS, getFactionColor } from '$lib/data/factions';
	import FactionIcon from '$lib/components/FactionIcon.svelte';
	import StatIcon from '$lib/components/StatIcon.svelte';
	import Toggle from '$lib/components/Toggle.svelte';
	import { collection } from '$lib/build/collection.svelte';
	import { squadNameCounts } from '$lib/build/rules';

	let {
		catalog,
		squad,
		onAddPilot,
	}: {
		catalog: BuildCatalog;
		squad: SquadDocument;
		onAddPilot: (pilotId: string) => void;
	} = $props();

	let search = $state('');
	let browseFaction = $state('all');
	let shipFilter = $state('all');
	let initMin = $state('');
	let initMax = $state('');
	let costMin = $state('');
	let costMax = $state('');
	let loadoutMin = $state('');
	let sortBy = $state<'name' | 'cost-desc' | 'cost-asc' | 'initiative-desc' | 'loadout-desc'>('name');
	let showFilters = $state(false);

	const effectiveFaction = $derived(squad.faction || browseFaction);
	const counts = $derived(squadNameCounts(catalog, squad));

	function normalizeName(name: string): string {
		return String(name || '')
			.trim()
			.toLowerCase()
			.replace(/\s+/g, ' ');
	}

	function limitStatus(pilot: CatalogPilot): { blocked: boolean; reason: string } {
		const entry = counts.get(normalizeName(pilot.name || pilot.id));
		const newCount = (entry?.count ?? 0) + 1;
		const limitedCaps = [pilot.limited ?? 0, entry?.limitedCap ?? 0].filter((n) => n > 0);
		if (limitedCaps.length && newCount > Math.min(...limitedCaps)) {
			const cap = Math.min(...limitedCaps);
			return { blocked: true, reason: `Limited ${cap}` };
		}
		const restrictedCaps = [pilot.restricted ?? 0, entry?.restrictedCap ?? 0].filter((n) => n > 0);
		if (restrictedCaps.length && newCount > Math.min(...restrictedCaps)) {
			const cap = Math.min(...restrictedCaps);
			return { blocked: true, reason: `Restricted ${cap}` };
		}
		return { blocked: false, reason: '' };
	}

	const shipOptions = $derived.by(() => {
		const ships = Object.values(catalog.ships ?? {});
		const list = ships.filter(
			(s) => effectiveFaction === 'all' || (s.factions ?? []).includes(effectiveFaction),
		);
		return list.sort((a, b) => a.name.localeCompare(b.name));
	});

	const filteredPilots = $derived.by(() => {
		const q = search.trim().toLowerCase();
		const minI = initMin === '' ? null : Number(initMin);
		const maxI = initMax === '' ? null : Number(initMax);
		const minC = costMin === '' ? null : Number(costMin);
		const maxC = costMax === '' ? null : Number(costMax);
		const minL = loadoutMin === '' ? null : Number(loadoutMin);

		let list = Object.values(catalog.pilots ?? {}).filter((pilot) => {
			if (effectiveFaction !== 'all' && pilot.faction !== effectiveFaction) return false;
			if (collection.ownedOnly && !collection.isOwned('pilot', pilot.id)) return false;
			if (shipFilter !== 'all' && pilot.ship !== shipFilter) return false;
			if (minI !== null && Number.isFinite(minI) && (pilot.initiative ?? 0) < minI) return false;
			if (maxI !== null && Number.isFinite(maxI) && (pilot.initiative ?? 0) > maxI) return false;
			if (minC !== null && Number.isFinite(minC) && pilot.cost < minC) return false;
			if (maxC !== null && Number.isFinite(maxC) && pilot.cost > maxC) return false;
			if (minL !== null && Number.isFinite(minL) && (pilot.loadout ?? 0) < minL) return false;
			if (q) {
				const hay = [
					pilot.name,
					pilot.ship_name,
					pilot.caption,
					pilot.ability,
					(pilot.keywords ?? []).join(' '),
				]
					.join(' ')
					.toLowerCase();
				if (!hay.includes(q)) return false;
			}
			return true;
		});

		switch (sortBy) {
			case 'cost-desc':
				list = [...list].sort((a, b) => b.cost - a.cost || a.name.localeCompare(b.name));
				break;
			case 'cost-asc':
				list = [...list].sort((a, b) => a.cost - b.cost || a.name.localeCompare(b.name));
				break;
			case 'initiative-desc':
				list = [...list].sort(
					(a, b) => (b.initiative ?? 0) - (a.initiative ?? 0) || a.name.localeCompare(b.name),
				);
				break;
			case 'loadout-desc':
				list = [...list].sort(
					(a, b) => (b.loadout ?? 0) - (a.loadout ?? 0) || a.name.localeCompare(b.name),
				);
				break;
			default:
				list = [...list].sort((a, b) => a.name.localeCompare(b.name));
		}
		return list;
	});

	const inputClass =
		'w-full bg-black border border-border-dark rounded-md px-2.5 py-2 text-sm text-primary placeholder:text-secondary/50 focus:outline-none focus:border-primary/60';
</script>

<div class="flex flex-col min-h-0 h-full">
	<div class="shrink-0 p-3 border-b border-border-dark space-y-3">
		<div class="flex items-center justify-between gap-2">
			<div>
				<h2 class="text-sm font-mono font-bold tracking-widest uppercase text-primary">Catalog</h2>
				<p class="text-[10px] font-mono text-secondary/70">
					{filteredPilots.length} pilots · Standard XWA
				</p>
			</div>
			<button
				type="button"
				onclick={() => (showFilters = !showFilters)}
				class="px-2.5 py-1.5 text-[11px] font-mono rounded-md border transition-colors {showFilters
					? 'border-primary/50 text-primary bg-white/5'
					: 'border-border-dark text-secondary hover:text-primary hover:border-primary/40'}"
			>
				Filters
			</button>
		</div>

		<input
			type="search"
			bind:value={search}
			placeholder="Search pilot, ship, ability..."
			class={inputClass}
			aria-label="Search pilots"
		/>

		<div class="flex items-center justify-between gap-2">
			<label class="flex items-center gap-2 text-[11px] font-mono text-secondary select-none">
				<Toggle
					checked={collection.ownedOnly}
					onchange={(e) => collection.setOwnedOnly((e.target as HTMLInputElement).checked)}
					ariaLabel="Owned only"
					size="xs"
				/>
				<span>Owned only</span>
				<span class="text-secondary/50">({collection.ownedCount('pilot')})</span>
			</label>
			<select
				bind:value={sortBy}
				class="bg-black border border-border-dark rounded-md px-2 py-1 text-[11px] font-mono text-secondary focus:outline-none focus:border-primary/60"
				aria-label="Sort pilots"
			>
				<option value="name">A–Z</option>
				<option value="cost-desc">Points ↓</option>
				<option value="cost-asc">Points ↑</option>
				<option value="initiative-desc">Initiative ↓</option>
				<option value="loadout-desc">Loadout ↓</option>
			</select>
		</div>

		{#if showFilters}
			<div class="grid grid-cols-2 gap-2 pt-1">
				<label class="col-span-2 flex flex-col gap-1 text-[10px] font-mono uppercase tracking-wider text-secondary">
					Ship
					<select bind:value={shipFilter} class="bg-black border border-border-dark rounded-md px-2 py-1.5 text-xs font-sans text-primary focus:outline-none focus:border-primary/60">
						<option value="all">All ships</option>
						{#each shipOptions as ship (ship.xws)}
							<option value={ship.xws}>{ship.name}</option>
						{/each}
					</select>
				</label>
				<label class="flex flex-col gap-1 text-[10px] font-mono uppercase tracking-wider text-secondary">
					Init min
					<input type="number" min="0" max="6" bind:value={initMin} class={inputClass} />
				</label>
				<label class="flex flex-col gap-1 text-[10px] font-mono uppercase tracking-wider text-secondary">
					Init max
					<input type="number" min="0" max="6" bind:value={initMax} class={inputClass} />
				</label>
				<label class="flex flex-col gap-1 text-[10px] font-mono uppercase tracking-wider text-secondary">
					Points min
					<input type="number" min="0" bind:value={costMin} class={inputClass} />
				</label>
				<label class="flex flex-col gap-1 text-[10px] font-mono uppercase tracking-wider text-secondary">
					Points max
					<input type="number" min="0" bind:value={costMax} class={inputClass} />
				</label>
				<label class="flex flex-col gap-1 text-[10px] font-mono uppercase tracking-wider text-secondary">
					Loadout min
					<input type="number" min="0" bind:value={loadoutMin} class={inputClass} />
				</label>
				<button
					type="button"
					onclick={() => {
						shipFilter = 'all';
						initMin = '';
						initMax = '';
						costMin = '';
						costMax = '';
						loadoutMin = '';
					}}
					class="self-end px-2 py-1.5 text-[11px] font-mono text-secondary hover:text-primary border border-border-dark rounded-md transition-colors"
				>
					Clear filters
				</button>
			</div>
		{/if}

		{#if !squad.faction}
			<div class="flex flex-wrap gap-1.5">
				<button
					type="button"
					onclick={() => (browseFaction = 'all')}
					class="px-2 py-1 rounded-md text-[10px] font-mono border transition-colors {browseFaction === 'all'
						? 'border-primary/60 text-primary bg-white/5'
						: 'border-border-dark text-secondary hover:text-primary'}"
				>
					ALL
				</button>
				{#each catalog.factions as faction (faction.xws)}
					<button
						type="button"
						onclick={() => (browseFaction = faction.xws)}
						class="inline-flex items-center gap-1 px-2 py-1 rounded-md text-[10px] font-mono border transition-colors {browseFaction === faction.xws
							? 'border-primary/60 text-primary bg-white/5'
							: 'border-border-dark text-secondary hover:text-primary'}"
						title={faction.name}
					>
						<FactionIcon faction={faction.xws} size="xs" />
						<span class="hidden xl:inline">{faction.name.split(' ')[0].toUpperCase()}</span>
					</button>
				{/each}
			</div>
		{:else}
			<div class="flex items-center gap-2 px-2 py-1.5 rounded-md border border-border-dark bg-black/40">
				<FactionIcon faction={squad.faction} size="sm" />
				<span class="text-[11px] font-mono text-secondary">
					{FACTION_LABELS[squad.faction] ?? squad.faction}
				</span>
				<span class="ml-auto text-[10px] font-mono text-secondary/60 uppercase">Locked</span>
			</div>
		{/if}
	</div>

	<div class="flex-1 min-h-0 overflow-y-auto custom-scrollbar p-3 space-y-2">
		{#if filteredPilots.length === 0}
			<div class="text-center py-10 px-4">
				<p class="text-sm text-secondary font-mono">No pilots match these filters.</p>
				{#if collection.ownedOnly}
					<button
						type="button"
						onclick={() => collection.setOwnedOnly(false)}
						class="mt-3 px-3 py-1.5 text-xs font-mono border border-border-dark rounded-md text-secondary hover:text-primary"
					>
						Show all pilots
					</button>
				{/if}
			</div>
		{/if}
		{#each filteredPilots as pilot (pilot.id)}
			{@const limit = limitStatus(pilot)}
			{@const owned = collection.isOwned('pilot', pilot.id)}
			<div
				class="flex items-center gap-2.5 p-2.5 rounded-lg border border-border-dark bg-terminal-panel hover:border-primary/30 transition-colors"
				style="border-left: 3px solid {getFactionColor(pilot.faction)}"
			>
				<div class="w-12 h-12 rounded-md bg-black border border-white/10 overflow-hidden flex items-center justify-center shrink-0">
					{#if pilot.image}
						<img
							src={pilot.image}
							alt={pilot.name}
							class="w-full h-full object-contain"
							loading="lazy"
						/>
					{:else}
						<StatIcon type={pilot.ship} size="1.5rem" color="rgba(255,255,255,0.35)" isShip={true} />
					{/if}
				</div>
				<div class="min-w-0 flex-1">
					<div class="flex items-center gap-1.5 min-w-0">
						<span class="text-sm font-sans font-semibold text-primary truncate" title={pilot.name}>
							{pilot.name}
						</span>
						<FactionIcon faction={pilot.faction} size="xs" className="shrink-0" />
					</div>
					<p class="text-[11px] font-mono text-secondary truncate" title={pilot.ship_name}>
						{pilot.ship_name || pilot.ship}
						<span class="text-secondary/50"> · I{pilot.initiative ?? 0}</span>
					</p>
					<div class="mt-1 flex flex-wrap items-center gap-1">
						<span class="px-1.5 py-0.5 rounded bg-emerald-500/15 text-emerald-400 border border-emerald-500/25 text-[10px] font-mono font-bold">
							{pilot.cost} PTS
						</span>
						<span class="px-1.5 py-0.5 rounded bg-violet-500/15 text-violet-300 border border-violet-500/25 text-[10px] font-mono font-bold">
							LV {pilot.loadout ?? 0}
						</span>
						{#if pilot.is_standard_loadout}
							<span class="px-1.5 py-0.5 rounded bg-sky-500/10 text-sky-300 border border-sky-500/25 text-[10px] font-mono">
								STD LOADOUT
							</span>
						{/if}
						{#if (pilot.limited ?? 0) > 0}
							<span class="px-1.5 py-0.5 rounded bg-white/5 text-secondary border border-border-dark text-[10px] font-mono">
								LIM {pilot.limited}
							</span>
						{/if}
						{#if (pilot.restricted ?? 0) > 0}
							<span class="px-1.5 py-0.5 rounded bg-amber-500/10 text-amber-300 border border-amber-500/25 text-[10px] font-mono">
								REST {pilot.restricted}
							</span>
						{/if}
					</div>
				</div>
				<div class="flex flex-col items-end gap-1.5 shrink-0">
					<label
						class="flex items-center gap-1 text-[9px] font-mono uppercase tracking-wider text-secondary cursor-pointer"
						title="Mark as owned in your collection"
					>
						<Toggle
							checked={owned}
							onchange={(e) => collection.toggleOwned('pilot', pilot.id, e)}
							ariaLabel={`Owned: ${pilot.name}`}
							size="xs"
						/>
						<span>Own</span>
					</label>
					<button
						type="button"
						onclick={() => onAddPilot(pilot.id)}
						disabled={limit.blocked || (squad.faction !== '' && squad.faction !== pilot.faction)}
						class="px-2.5 py-1 rounded-md text-[11px] font-mono font-bold border transition-colors {limit.blocked
							? 'border-border-dark text-secondary/50 bg-black cursor-not-allowed'
							: 'border-primary/50 text-primary bg-white/5 hover:bg-white/10 active:bg-white/15'}"
						title={limit.blocked ? limit.reason : `Add ${pilot.name}`}
					>
						{limit.blocked ? limit.reason : '+ Add'}
					</button>
				</div>
			</div>
		{/each}
	</div>
</div>
