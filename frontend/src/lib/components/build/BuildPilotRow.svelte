<script lang="ts">
	import type {
		BuildCatalog,
		CatalogPilot,
		CatalogUpgrade,
		PickerRequest,
		PilotValidationResult,
		SquadPilot,
	} from '$lib/build/types';
	import { FACTION_LABELS, getFactionColor } from '$lib/data/factions';
	import FactionIcon from '$lib/components/FactionIcon.svelte';
	import StatIcon from '$lib/components/StatIcon.svelte';
	import { canonicalSlot, slotIconType, sortSlots } from '$lib/build/slots';
	import { pilotEffectiveSlots } from '$lib/build/rules';

	let {
		catalog,
		pilot,
		pilotCard,
		validation,
		index,
		onRemovePilot,
		onOpenPicker,
		onRemoveUpgrade,
	}: {
		catalog: BuildCatalog;
		pilot: SquadPilot;
		pilotCard: CatalogPilot;
		validation?: PilotValidationResult;
		index: number;
		onRemovePilot: (index: number) => void;
		onOpenPicker: (request: PickerRequest) => void;
		onRemoveUpgrade: (pilotIndex: number, slotKey: string, itemIndex: number) => void;
	} = $props();

	interface SelectedEntry {
		slotKey: string;
		uid: string;
		itemIndex: number;
	}

	const selectedEntries = $derived.by(() => {
		const entries: SelectedEntry[] = [];
		for (const [slotKey, items] of Object.entries(pilot.upgrades ?? {})) {
			(items ?? []).forEach((uid, itemIndex) => entries.push({ slotKey, uid, itemIndex }));
		}
		return entries;
	});

	const selectedCards = $derived(
		selectedEntries
			.map((entry) => catalog.upgrades?.[entry.uid])
			.filter((card): card is CatalogUpgrade => Boolean(card)),
	);

	const fixedIds = $derived(
		pilotCard.is_standard_loadout ? pilotCard.standard_loadout ?? [] : [],
	);

	const availableSlotCounts = $derived.by(() => {
		const map = pilotEffectiveSlots(pilotCard, selectedCards);
		return sortSlots([...map.keys()]).map((slot) => ({ slot, count: map.get(slot) ?? 0 }));
	});

	const loadoutCap = $derived(validation?.loadout_cap ?? pilotCard.loadout ?? 0);
	const loadoutSpent = $derived(validation?.loadout_spent ?? 0);
	const loadoutPct = $derived(
		loadoutCap > 0 ? Math.min(100, Math.max(0, (loadoutSpent / loadoutCap) * 100)) : loadoutSpent > 0 ? 100 : 0,
	);
	const overLoadout = $derived(loadoutSpent > loadoutCap);
	const errors = $derived(validation?.errors ?? []);
	const factionColor = $derived(getFactionColor(pilotCard.faction));

	function slotTypeFor(entry: SelectedEntry, card: CatalogUpgrade | undefined): string {
		const option = card?.slot_options?.[0]?.[0] || card?.type || entry.slotKey;
		return canonicalSlot(option);
	}
</script>

<article
	class="rounded-lg border border-border-dark bg-terminal-panel overflow-hidden"
	style="border-left: 3px solid {factionColor}"
>
	<div class="p-3 sm:p-4 space-y-3">
		<!-- Pilot header -->
		<div class="flex items-start gap-3">
			<div class="w-12 h-12 sm:w-14 sm:h-14 rounded-md bg-black border border-white/10 overflow-hidden shrink-0 flex items-center justify-center">
				{#if pilotCard.image}
					<img
						src={pilotCard.image}
						alt={pilotCard.name}
						class="w-full h-full object-contain"
						loading="lazy"
					/>
				{:else}
					<StatIcon type={pilotCard.ship} size="1.75rem" color="rgba(255,255,255,0.35)" isShip={true} />
				{/if}
			</div>
			<div class="min-w-0 flex-1">
				<div class="flex items-start gap-2 min-w-0">
					<h3 class="text-base sm:text-lg font-sans font-bold text-primary break-words leading-tight min-w-0" title={pilotCard.name}>
						{pilotCard.name}
					</h3>
					<FactionIcon faction={pilotCard.faction} size="sm" className="shrink-0 mt-0.5" />
				</div>
				<p class="text-[11px] sm:text-xs font-mono text-secondary break-words leading-snug">
					{pilotCard.ship_name || pilotCard.ship}
					<span class="text-secondary/50"> · I{pilotCard.initiative ?? 0} · {FACTION_LABELS[pilotCard.faction] ?? pilotCard.faction}</span>
				</p>
				<div class="mt-1.5 flex flex-wrap items-center gap-1.5">
					<span class="px-1.5 py-0.5 rounded bg-emerald-500/15 text-emerald-400 border border-emerald-500/25 text-[10px] font-mono font-bold">
						{pilotCard.cost} PTS
					</span>
					<span class="px-1.5 py-0.5 rounded bg-violet-500/15 text-violet-300 border border-violet-500/25 text-[10px] font-mono font-bold">
						LV {loadoutSpent}/{loadoutCap}
					</span>
					{#if pilotCard.is_standard_loadout}
						<span class="px-1.5 py-0.5 rounded bg-sky-500/10 text-sky-300 border border-sky-500/25 text-[10px] font-mono">
							STANDARD LOADOUT
						</span>
					{/if}
					{#if (pilotCard.limited ?? 0) > 0}
						<span class="px-1.5 py-0.5 rounded bg-white/5 text-secondary border border-border-dark text-[10px] font-mono">
							LIM {pilotCard.limited}
						</span>
					{/if}
					{#if (pilotCard.restricted ?? 0) > 0}
						<span class="px-1.5 py-0.5 rounded bg-amber-500/10 text-amber-300 border border-amber-500/25 text-[10px] font-mono">
							REST {pilotCard.restricted}
						</span>
					{/if}
				</div>
			</div>
			<button
				type="button"
				onclick={() => onRemovePilot(index)}
				class="shrink-0 px-2 py-1 rounded-md border border-border-dark text-[11px] font-mono text-secondary hover:text-red-300 hover:border-red-500/40 transition-colors"
				aria-label={`Remove ${pilotCard.name}`}
				title="Remove pilot"
			>
				Remove
			</button>
		</div>

		<!-- Loadout bar -->
		<div>
			<div class="h-1.5 w-full rounded-full bg-white/5 overflow-hidden">
				<div
					class="h-full rounded-full transition-all duration-200 {overLoadout ? 'bg-red-500' : 'bg-violet-400/80'}"
					style="width: {loadoutPct}%"
				></div>
			</div>
		</div>

		{#if pilotCard.is_standard_loadout}
			<div class="space-y-1.5">
				<p class="text-[10px] font-mono uppercase tracking-widest text-secondary/70">Fixed upgrades</p>
				<div class="grid gap-1.5">
					{#each fixedIds as uid (uid)}
						{@const card = catalog.upgrades?.[uid]}
						<div class="flex items-center gap-2 rounded-md border border-border-dark bg-black/40 px-2 py-1.5">
							<div class="w-7 h-7 rounded bg-black border border-white/10 overflow-hidden flex items-center justify-center shrink-0">
								{#if card?.image}
									<img src={card.image} alt={card.name} class="w-full h-full object-contain" loading="lazy" />
								{:else}
									<StatIcon type={slotIconType(card?.type)} size="0.9rem" color="rgba(255,255,255,0.55)" />
								{/if}
							</div>
							<div class="min-w-0 flex-1">
								<p class="text-xs font-sans text-primary truncate">{card?.name || uid}</p>
								<p class="text-[10px] font-mono uppercase tracking-wider text-secondary/70">
									{card?.type || 'Upgrade'} · fixed
								</p>
							</div>
						</div>
					{/each}
				</div>
			</div>
		{:else}
			<!-- Slots + add upgrade -->
			<div class="space-y-1.5">
				<div class="flex items-center justify-between gap-2">
					<p class="text-[10px] font-mono uppercase tracking-widest text-secondary/70">Slots</p>
					<button
						type="button"
						onclick={() => onOpenPicker({ pilotIndex: index })}
						class="px-2 py-1 rounded-md border border-primary/40 bg-white/5 text-[11px] font-mono text-primary hover:bg-white/10 transition-colors"
					>
						+ Add upgrade
					</button>
				</div>
				<div class="flex flex-wrap gap-1.5">
					{#each availableSlotCounts as { slot, count } (slot)}
						<button
							type="button"
							onclick={() => onOpenPicker({ pilotIndex: index, slotFilter: slot })}
							class="inline-flex items-center gap-1 px-2 py-1 rounded-md border transition-colors {count <= 0
								? 'border-red-500/40 text-red-300'
								: 'border-border-dark bg-black/40 text-secondary hover:text-primary hover:border-primary/40'}"
							title={`Add ${slot} upgrade`}
						>
							<StatIcon type={slotIconType(slot)} size="0.8rem" color="currentColor" />
							<span class="text-[10px] font-mono uppercase tracking-wider">{slot}</span>
							<span class="text-[10px] font-mono text-secondary/70">×{count}</span>
						</button>
					{/each}
					{#if availableSlotCounts.length === 0}
						<span class="text-[11px] font-mono text-secondary/60">No upgrade slots</span>
					{/if}
				</div>
			</div>

			<!-- Equipped upgrades -->
			{#if selectedEntries.length > 0}
				<div class="space-y-1.5">
					<p class="text-[10px] font-mono uppercase tracking-widest text-secondary/70">Upgrades</p>
					<div class="grid gap-1.5">
						{#each selectedEntries as entry (entry.slotKey + ':' + entry.itemIndex)}
							{@const card = catalog.upgrades?.[entry.uid]}
							<div class="flex items-center gap-2 rounded-md border border-border-dark bg-black/40 px-2 py-1.5">
								<div class="w-7 h-7 rounded bg-black border border-white/10 overflow-hidden flex items-center justify-center shrink-0">
									{#if card?.image}
										<img src={card.image} alt={card?.name || entry.uid} class="w-full h-full object-contain" loading="lazy" />
									{:else}
										<StatIcon
											type={slotIconType(slotTypeFor(entry, card))}
											size="0.9rem"
											color="rgba(255,255,255,0.55)"
										/>
									{/if}
								</div>
								<div class="min-w-0 flex-1">
									<p class="text-xs font-sans text-primary truncate">{card?.name || entry.uid}</p>
									<p class="text-[10px] font-mono uppercase tracking-wider text-secondary/70 truncate">
										{slotTypeFor(entry, card)}
										{#if card}· LV {card.cost}{/if}
										{#if (card?.limited ?? 0) > 0}· LIM {card?.limited}{/if}
										{#if (card?.restricted ?? 0) > 0}· REST {card?.restricted}{/if}
									</p>
								</div>
								<div class="flex items-center gap-1 shrink-0">
									<button
										type="button"
										onclick={() =>
											onOpenPicker({
												pilotIndex: index,
												replace: { slotKey: entry.slotKey, uid: entry.uid, itemIndex: entry.itemIndex },
											})}
										class="px-1.5 py-1 rounded border border-border-dark text-[10px] font-mono text-secondary hover:text-primary hover:border-primary/40 transition-colors"
										title="Replace upgrade"
									>
										Swap
									</button>
									<button
										type="button"
										onclick={() => onRemoveUpgrade(index, entry.slotKey, entry.itemIndex)}
										class="px-1.5 py-1 rounded border border-border-dark text-[10px] font-mono text-secondary hover:text-red-300 hover:border-red-500/40 transition-colors"
										aria-label={`Remove ${card?.name || entry.uid}`}
										title="Remove upgrade"
									>
										×
									</button>
								</div>
							</div>
						{/each}
					</div>
				</div>
			{:else}
				<p class="text-[11px] font-mono text-secondary/60">No upgrades equipped.</p>
			{/if}
		{/if}

		{#if errors.length > 0}
			<ul class="space-y-1 rounded-md border border-red-500/25 bg-red-950/20 px-2.5 py-2" role="alert">
				{#each errors as error, errorIndex (error.code + ':' + error.path + ':' + errorIndex)}
					<li class="text-[11px] font-mono text-red-300 leading-snug">• {error.message}</li>
				{/each}
			</ul>
		{/if}
	</div>
</article>
