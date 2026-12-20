<script lang="ts">
	import type { BuildCatalog, CatalogPilot, SquadDocument } from '$lib/build/types';
	import { FACTION_LABELS } from '$lib/data/factions';
	import FactionIcon from '$lib/components/FactionIcon.svelte';
	import StatIcon from '$lib/components/StatIcon.svelte';
	import Toggle from '$lib/components/Toggle.svelte';
	import BuildGameText from '$lib/components/build/BuildGameText.svelte';
	import { collection } from '$lib/build/collection.svelte';
	import { squadNameCounts } from '$lib/build/rules';
	import { pilotArtwork } from '$lib/build/cards';

	let {
		catalog,
		squad,
		mode = 'add',
		replaceIndex = null,
		onSelect,
		onClose,
	}: {
		catalog: BuildCatalog;
		squad: SquadDocument;
		mode?: 'add' | 'replace';
		replaceIndex?: number | null;
		onSelect: (pilotId: string) => void;
		onClose: () => void;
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
	let previewId = $state<string | null>(null);

	const effectiveFaction = $derived(squad.faction || browseFaction);
	const counts = $derived.by(() => {
		if (replaceIndex !== null && replaceIndex !== undefined) {
			const trimmed = {
				...squad,
				pilots: squad.pilots.filter((_, index) => index !== replaceIndex),
			};
			return squadNameCounts(catalog, trimmed);
		}
		return squadNameCounts(catalog, squad);
	});

	function normalizeName(name: string): string {
		return String(name || '')
			.trim()
			.toLowerCase()
			.replace(/\s+/g, ' ');
	}

	function limitStatus(pilot: CatalogPilot): { blocked: boolean; reason: string } {
		if (
			mode === 'add' &&
			squad.pilots.length >= Number(catalog.rules?.max_ships ?? 8)
		) {
			return { blocked: true, reason: 'Max ships' };
		}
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
			(ship) => effectiveFaction === 'all' || (ship.factions ?? []).includes(effectiveFaction),
		);
		return list.sort((a, b) => a.name.localeCompare(b.name));
	});

	const candidateRows = $derived.by(() => {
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
					pilot.ship,
					pilot.caption,
					pilot.ability,
					pilot.ship_ability?.name,
					pilot.ship_ability?.text,
					pilot.text,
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
		return list.map((pilot) => {
			const limit = limitStatus(pilot);
			return { pilot, blocked: limit.blocked, reason: limit.reason };
		});
	});

	const previewRow = $derived(
		candidateRows.find((row) => row.pilot.id === previewId) ??
			candidateRows.find((row) => !row.blocked) ??
			candidateRows[0] ??
			null,
	);
	const previewPilot = $derived(previewRow?.pilot ?? null);

	function selectPilot(pilot: CatalogPilot) {
		if (limitStatus(pilot).blocked) return;
		onSelect(pilot.id);
	}

	const inputClass =
		'w-full bg-black border border-border-dark rounded-md px-2.5 py-2 text-xs text-primary placeholder:text-secondary/50 focus:outline-none focus:border-white/50';
</script>

<div class="flex h-full min-h-0 max-h-full flex-col bg-terminal-panel">
	<div class="shrink-0 border-b border-border-dark p-3 space-y-2.5">
		<div class="flex items-start justify-between gap-2">
			<div class="min-w-0">
				<p class="text-[10px] font-mono uppercase tracking-[0.16em] text-secondary/70">
					{mode === 'replace' ? 'Swap pilot' : 'Add ship'}
				</p>
				<div class="mt-0.5 flex items-baseline gap-2">
					<span class="text-sm font-sans font-bold text-primary">Pilot catalog</span>
					<span class="text-[10px] font-mono text-secondary/60">
						{candidateRows.length} pilots · Standard XWA
					</span>
				</div>
			</div>
			<button
				type="button"
				onclick={onClose}
				class="shrink-0 inline-flex items-center justify-center w-7 h-7 rounded-md border border-border-dark text-secondary hover:text-primary hover:border-white/40"
				aria-label="Close pilot picker"
			>
				×
			</button>
		</div>

		<input
			type="search"
			bind:value={search}
			placeholder="Search pilot, ship, ability..."
			class={inputClass}
			aria-label="Search pilots"
		/>

		<div class="flex flex-wrap items-center gap-1.5">
			<button
				type="button"
				onclick={() => collection.setOwnedOnly(!collection.ownedOnly)}
				aria-pressed={collection.ownedOnly}
				class="inline-flex items-center gap-1.5 rounded border px-2 py-1 text-[10px] font-mono transition-colors {collection.ownedOnly
					? 'border-white/50 bg-white/10 text-primary'
					: 'border-border-dark text-secondary hover:text-primary hover:border-white/35'}"
			>
				Owned only ({collection.ownedCount('pilot')})
			</button>
			<select
				bind:value={sortBy}
				class="bg-black border border-border-dark rounded px-2 py-1 text-[10px] font-mono text-secondary focus:outline-none focus:border-white/50"
				aria-label="Sort pilots"
			>
				<option value="name">A–Z</option>
				<option value="cost-desc">Points ↓</option>
				<option value="cost-asc">Points ↑</option>
				<option value="initiative-desc">Initiative ↓</option>
				<option value="loadout-desc">Loadout ↓</option>
			</select>
			<button
				type="button"
				onclick={() => (showFilters = !showFilters)}
				class="inline-flex items-center rounded border px-2 py-1 text-[10px] font-mono transition-colors {showFilters
					? 'border-white/50 bg-white/10 text-primary'
					: 'border-border-dark text-secondary hover:text-primary hover:border-white/35'}"
			>
				Filters
			</button>
		</div>

		{#if !squad.faction}
			<div class="flex flex-wrap gap-1.5">
				<button
					type="button"
					onclick={() => (browseFaction = 'all')}
					class="px-2 py-1 rounded-md text-[10px] font-mono border transition-colors {browseFaction === 'all'
						? 'border-white/50 text-primary bg-white/10'
						: 'border-border-dark text-secondary hover:text-primary hover:border-white/30'}"
				>
					ALL
				</button>
				{#each catalog.factions as faction (faction.xws)}
					<button
						type="button"
						onclick={() => (browseFaction = faction.xws)}
						class="inline-flex items-center gap-1 px-2 py-1 rounded-md text-[10px] font-mono border transition-colors {browseFaction === faction.xws
							? 'border-white/50 text-primary bg-white/10'
							: 'border-border-dark text-secondary hover:text-primary hover:border-white/30'}"
						title={faction.name}
					>
						<FactionIcon faction={faction.xws} size="xs" />
						<span>{faction.name.split(' ')[0].toUpperCase()}</span>
					</button>
				{/each}
			</div>
		{:else}
			<div class="flex items-center gap-2 px-2 py-1.5 rounded-md border border-border-dark bg-black/40">
				<FactionIcon faction={squad.faction} size="sm" />
				<span class="text-[11px] font-mono text-secondary">
					{FACTION_LABELS[squad.faction] ?? squad.faction}
				</span>
				<span class="ml-auto text-[10px] font-mono text-secondary/50 uppercase">Locked</span>
			</div>
		{/if}

		{#if showFilters}
			<div class="grid grid-cols-2 gap-2 pt-1">
				<label class="col-span-2 flex flex-col gap-1 text-[10px] font-mono uppercase tracking-wider text-secondary">
					Ship
					<select
						bind:value={shipFilter}
						class="bg-black border border-border-dark rounded-md px-2 py-1.5 text-xs font-sans text-primary focus:outline-none focus:border-white/50"
					>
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
	</div>

	<div class="shrink-0 max-h-[52%] overflow-y-auto custom-scrollbar p-3 pb-2">
		{#if previewPilot}
			<div class="rounded-lg border border-border-dark bg-terminal-panel overflow-hidden" aria-live="polite">
				{#if pilotArtwork(previewPilot)}
					<img
						src={pilotArtwork(previewPilot)}
						alt="{previewPilot.name} artwork"
						class="w-full aspect-[738/310] object-cover object-center display-block border-b border-white/10"
						loading="lazy"
					/>
				{:else}
					<div class="w-full h-24 bg-white/[0.03] flex items-center justify-center border-b border-white/10">
						<StatIcon type={previewPilot.ship} size="2.25rem" color="rgba(255,255,255,0.5)" isShip={true} />
					</div>
				{/if}
				<div class="p-2.5 space-y-2">
					<div class="flex items-start justify-between gap-2">
						<div class="min-w-0">
							<h3 class="flex items-start gap-1.5 text-sm font-sans font-bold text-primary leading-tight break-words">
								<FactionIcon faction={previewPilot.faction} size="xs" className="shrink-0 mt-0.5" />
								<span class="min-w-0 break-words">{previewPilot.name}</span>
							</h3>
							<p class="mt-0.5 text-[10px] font-mono text-secondary/70 break-words">
								{previewPilot.ship_name || previewPilot.ship} · I{previewPilot.initiative ?? 0}
								· <span class="text-violet-300/85">LV {previewPilot.loadout ?? 0}</span>
								{#if (previewPilot.limited ?? 0) > 0}· LIM {previewPilot.limited}{/if}
								{#if (previewPilot.restricted ?? 0) > 0}· REST {previewPilot.restricted}{/if}
							</p>
						</div>
						<div class="shrink-0 flex flex-col items-end gap-1">
							<span class="rounded border border-emerald-500/35 bg-emerald-500/15 px-1.5 py-0.5 text-[10px] font-mono font-bold text-emerald-300">
								{previewPilot.cost} pts
							</span>
							{#if previewPilot.is_standard_loadout}
								<span class="rounded border border-white/20 px-1 py-0.5 text-[9px] font-mono text-secondary">
									STD LOADOUT
								</span>
							{/if}
						</div>
					</div>

					{#if previewPilot.ability}
						<BuildGameText
							text={previewPilot.ability}
							className="block text-xs leading-relaxed text-primary/90"
						/>
					{/if}
					{#if previewPilot.ship_ability?.text}
						<div class="rounded border border-border-dark bg-white/[0.02] px-2 py-1.5">
							<p class="text-[10px] font-mono uppercase tracking-wider text-secondary/60">
								{previewPilot.ship_ability.name || 'Ship ability'}
							</p>
							<BuildGameText
								text={previewPilot.ship_ability.text}
								className="mt-0.5 block text-[11px] leading-relaxed text-secondary"
							/>
						</div>
					{/if}

					<div class="flex items-center justify-between gap-2">
						<label class="flex items-center gap-1.5 text-[10px] font-mono text-secondary select-none cursor-pointer">
							<Toggle
								checked={collection.isOwned('pilot', previewPilot.id)}
								onchange={(e) => collection.toggleOwned('pilot', previewPilot.id, e)}
								ariaLabel={`Owned: ${previewPilot.name}`}
								size="xs"
							/>
							<span>Owned</span>
						</label>
						{#if previewRow}
							<span class="text-[10px] font-mono truncate {previewRow.blocked ? 'text-red-300/80' : 'text-emerald-400/75'}">
								{previewRow.blocked ? previewRow.reason : `I${previewPilot.initiative ?? 0} · ${previewPilot.faction}`}
							</span>
						{/if}
					</div>

					<button
						type="button"
						disabled={Boolean(previewRow?.blocked)}
						onclick={() => selectPilot(previewPilot)}
						class="w-full px-2.5 py-2 rounded-md text-xs font-mono font-bold border transition-colors {previewRow?.blocked
							? 'border-border-dark text-secondary/40 bg-black cursor-not-allowed'
							: 'border-white bg-white text-black hover:bg-white/90'}"
						title={previewRow?.reason || (mode === 'replace' ? 'Swap pilot' : 'Add ship to squad')}
					>
						{mode === 'replace' ? 'Swap pilot' : 'Add to squad'}
					</button>
				</div>
			</div>
		{/if}
	</div>

	<div class="flex-1 min-h-0 overflow-y-auto custom-scrollbar px-3 pb-3 space-y-1.5">
		<div class="space-y-1.5" role="list" aria-label="Available pilots">
			{#if candidateRows.length === 0}
				<div class="text-center py-8 px-4">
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
			{#each candidateRows as row (row.pilot.id)}
				{@const active = previewRow?.pilot.id === row.pilot.id}
				<div onmouseenter={() => (previewId = row.pilot.id)} role="listitem">
					<button
						type="button"
						disabled={row.blocked}
						onfocus={() => (previewId = row.pilot.id)}
						onclick={() => (previewId = row.pilot.id)}
						aria-label={`${row.pilot.name}, ${row.pilot.cost} points${row.blocked ? `, unavailable: ${row.reason}` : ''}`}
						title={row.reason || row.pilot.name}
						class="w-full flex items-start gap-2 rounded-md border px-2.5 py-2 text-left transition-colors {row.blocked
							? 'border-border-dark/60 bg-black/20 grayscale cursor-not-allowed'
							: active
								? 'border-primary/45 bg-white/[0.07]'
								: 'border-border-dark bg-terminal-panel hover:border-primary/30 hover:bg-white/[0.03]'}"
					>
						<FactionIcon
							faction={row.pilot.faction}
							size="sm"
							className="shrink-0 mt-0.5 {row.blocked ? 'opacity-40' : ''}"
						/>
						<span class="min-w-0 flex-1">
							<span class="flex items-center justify-between gap-2 {row.blocked ? 'opacity-40' : ''}">
								<span class="min-w-0 text-xs font-sans font-semibold text-primary leading-tight break-words">
									{row.pilot.name}
								</span>
								<span class="shrink-0 flex items-center gap-1">
									<span class="rounded border border-emerald-500/30 bg-emerald-500/15 px-1 py-0.5 text-[9px] font-mono text-emerald-300">
										{row.pilot.cost} pts
									</span>
									<span class="text-[9px] font-mono text-violet-300/85">
										LV {row.pilot.loadout ?? 0}
									</span>
								</span>
							</span>
							{#if row.blocked && row.reason}
								<span class="mt-0.5 block text-[10px] font-mono leading-snug text-secondary/80">
									{row.reason}
								</span>
							{/if}
						</span>
					</button>
				</div>
			{/each}
		</div>

		<div class="flex items-center justify-between gap-2 pt-1 text-[10px] font-mono text-secondary/50">
			<span>{candidateRows.filter((row) => !row.blocked).length} legal · click a row for details</span>
			<span class="truncate">{previewPilot ? previewPilot.name : ''}</span>
		</div>
	</div>
</div>
