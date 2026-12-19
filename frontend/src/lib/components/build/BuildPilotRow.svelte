<script lang="ts">
	import type {
		BuildCatalog,
		CatalogPilot,
		PickerRequest,
		PilotValidationResult,
		SquadPilot,
	} from '$lib/build/types';
	import type { PilotSlotEntry } from '$lib/build/rules';
	import FactionIcon from '$lib/components/FactionIcon.svelte';
	import StatIcon from '$lib/components/StatIcon.svelte';
	import { canonicalSlot, slotFontClass } from '$lib/build/slots';
	import { pilotSlotTiles } from '$lib/build/rules';
	import { pilotImage, upgradeImage } from '$lib/build/cards';

	let {
		catalog,
		pilot,
		pilotCard,
		validation,
		index,
		expanded = false,
		activeSlotFilter = '',
		onSelectPilot,
		onRemovePilot,
		onSwapPilot,
		onOpenPicker,
		onSuggestLoadout,
	}: {
		catalog: BuildCatalog;
		pilot: SquadPilot;
		pilotCard: CatalogPilot;
		validation?: PilotValidationResult;
		index: number;
		expanded?: boolean;
		activeSlotFilter?: string;
		onSelectPilot: (index: number) => void;
		onRemovePilot: (index: number) => void;
		onSwapPilot: (index: number) => void;
		onOpenPicker: (request: PickerRequest) => void;
		onSuggestLoadout: (index: number) => void;
	} = $props();

	const entries = $derived.by(() => {
		const list: PilotSlotEntry[] = [];
		for (const [slotKey, items] of Object.entries(pilot.upgrades ?? {})) {
			(items ?? []).forEach((uid, itemIndex) => {
				const card = catalog.upgrades?.[uid];
				if (card) list.push({ uid, slotKey, itemIndex, card });
			});
		}
		return list;
	});

	const fixedCards = $derived.by(() => {
		if (!pilotCard.is_standard_loadout) return [];
		return (pilotCard.standard_loadout ?? []).map((uid, index) => ({
			uid,
			index,
			card: catalog.upgrades?.[uid] ?? null,
		}));
	});

	const tiles = $derived(pilotSlotTiles(pilotCard, entries));

	const loadoutCap = $derived(Number(validation?.loadout_cap ?? pilotCard.loadout ?? 0));
	const loadoutSpent = $derived(
		validation?.loadout_spent ??
			entries.reduce((sum, entry) => sum + Number(entry.card.cost ?? 0), 0),
	);
	const loadoutRemaining = $derived(loadoutCap - loadoutSpent);
	const loadoutPct = $derived(
		loadoutCap > 0
			? Math.min(100, Math.max(0, (loadoutSpent / loadoutCap) * 100))
			: loadoutSpent > 0
				? 100
				: 0,
	);
	const overLoadout = $derived(loadoutSpent > loadoutCap);
	const errors = $derived(validation?.errors ?? []);
	const shipLabel = $derived(pilotCard.ship_name || pilotCard.ship);

	function slotsFilterForEntry(entry: PilotSlotEntry, fallbackSlot: string): string {
		return canonicalSlot(entry.slotKey) || canonicalSlot(entry.card.type || fallbackSlot);
	}

	function slotIsActive(slot: string): boolean {
		return Boolean(expanded && activeSlotFilter && canonicalSlot(activeSlotFilter) === canonicalSlot(slot));
	}
</script>

{#if expanded}
	<section
		class="rounded-lg border border-white/25 bg-gradient-to-b from-[#0f0f0f] to-[#080808] overflow-hidden"
		aria-label={`${pilotCard.name} loadout`}
	>
		<div class="p-2.5 sm:p-3 space-y-2.5">
			<div class="flex flex-wrap items-start justify-between gap-2">
				<div class="min-w-[200px] flex-1">
					<div class="flex items-start gap-1.5 min-w-0">
						<h3 class="text-sm sm:text-base font-sans font-bold text-primary leading-tight break-words min-w-0">
							{pilotCard.name}
						</h3>
						<FactionIcon faction={pilotCard.faction} size="sm" className="shrink-0 mt-0.5" />
					</div>
					<p class="mt-0.5 text-[10px] sm:text-[11px] font-mono text-secondary/70 break-words">
						{shipLabel} · I{pilotCard.initiative ?? 0} · {pilotCard.cost} pts
						{#if pilotCard.is_standard_loadout}
							· STD LOADOUT
						{/if}
						{#if (pilotCard.limited ?? 0) > 0}
							· LIM {pilotCard.limited}
						{/if}
						{#if (pilotCard.restricted ?? 0) > 0}
							· REST {pilotCard.restricted}
						{/if}
					</p>
				</div>
				<div class="flex flex-wrap items-center gap-1.5 shrink-0">
					{#if !pilotCard.is_standard_loadout}
						<button
							type="button"
							onclick={() => onSuggestLoadout(index)}
							class="px-2 py-1 rounded border border-white/35 bg-white/5 text-[10px] font-mono text-primary hover:bg-white/10 transition-colors"
							title="Suggest a legal loadout for this pilot"
						>
							✦ Suggest loadout
						</button>
					{/if}
					<button
						type="button"
						onclick={() => onSwapPilot(index)}
						class="px-2 py-1 rounded border border-border-dark text-[10px] font-mono text-secondary hover:text-primary hover:border-white/35 transition-colors"
					>
						Swap pilot
					</button>
					<button
						type="button"
						onclick={() => onRemovePilot(index)}
						class="px-2 py-1 rounded border border-border-dark text-[10px] font-mono text-secondary hover:text-red-300 hover:border-red-500/40 transition-colors"
						aria-label={`Remove ${pilotCard.name}`}
					>
						Remove
					</button>
				</div>
			</div>

			<div class="flex items-start gap-2 sm:gap-3">
				<!-- Large pilot card -->
				<div class="relative w-[106px] sm:w-[136px] lg:w-[112px] xl:w-[144px] shrink-0">
					{#if pilotImage(pilotCard)}
						<img
							src={pilotImage(pilotCard)}
							alt={`${pilotCard.name} pilot card`}
							class="w-full aspect-[503/700] object-cover rounded-md border border-white/15 bg-black shadow-[0_8px_22px_rgba(0,0,0,0.55)] display-block"
							loading="eager"
						/>
					{:else}
						<div class="w-full aspect-[503/700] rounded-md border border-white/15 bg-black flex items-center justify-center">
							<StatIcon type={pilotCard.ship} size="2.25rem" color="rgba(255,255,255,0.4)" isShip={true} />
						</div>
					{/if}
					<span class="absolute left-1.5 top-1.5 rounded border border-white/45 bg-black/85 px-1.5 py-0.5 text-[10px] font-mono font-bold text-white leading-none">
						{pilotCard.cost} pts
					</span>
				</div>

				<div class="min-w-0 flex-1 space-y-2">
					{#if pilotCard.is_standard_loadout}
						<div class="flex items-center justify-between gap-2 text-[10px] font-mono text-secondary/70">
							<span class="uppercase tracking-wider">Fixed upgrades</span>
							<span>{fixedCards.length} cards</span>
						</div>
						<div class="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-2 xl:grid-cols-3 gap-1.5 sm:gap-2 items-start">
							{#each fixedCards as fixed (fixed.uid + ':' + fixed.index)}
								{@const card = fixed.card}
								<div
									class="relative aspect-[523/374] w-full rounded-md border border-white/15 bg-black overflow-hidden"
									title={`${card?.name || fixed.uid} — fixed by Standard Loadout`}
								>
									{#if card && upgradeImage(card)}
										<img
											src={upgradeImage(card)}
											alt={card.name}
											class="w-full h-full object-cover display-block"
											loading="lazy"
										/>
									{:else}
										<div class="w-full h-full flex flex-col items-center justify-center gap-1 p-1.5 text-secondary">
											<i
												class="xwing-miniatures-font xwing-miniatures-font-{slotFontClass(card?.type)} text-xl leading-none"
												aria-hidden="true"
											></i>
											<span class="text-[9px] font-mono text-center break-words leading-tight">
												{card?.name || fixed.uid}
											</span>
										</div>
									{/if}
									<span class="absolute left-1.5 top-1.5 rounded border border-white/40 bg-black/85 px-1 py-0.5 text-[9px] font-mono text-white leading-none">
										Fixed
									</span>
								</div>
							{/each}
						</div>
					{:else}
						<div class="flex items-center gap-2 text-[10px] font-mono text-secondary/70">
							<span class="shrink-0">{loadoutSpent}/{loadoutCap} LV</span>
							<div class="h-1 min-w-0 flex-1 rounded-full bg-white/10 overflow-hidden">
								<div
									class="h-full rounded-full transition-all duration-200 {overLoadout ? 'bg-red-400' : 'bg-white/85'}"
									style="width: {loadoutPct}%"
								></div>
							</div>
							<span class="shrink-0 {overLoadout ? 'text-red-300' : ''}">
								{loadoutRemaining >= 0 ? `${loadoutRemaining} left` : `${Math.abs(loadoutRemaining)} over`}
							</span>
						</div>

						<div class="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-2 xl:grid-cols-3 gap-1.5 sm:gap-2 items-start">
							{#each tiles as tile (tile.key)}
								{#if tile.card && tile.entry}
									{@const card = tile.card}
									{@const entry = tile.entry}
									<button
										type="button"
										onclick={() =>
											onOpenPicker({
												pilotIndex: index,
												slotFilter: slotsFilterForEntry(entry, tile.slot),
												replace: { slotKey: entry.slotKey, uid: entry.uid, itemIndex: entry.itemIndex },
											})}
										class="group relative aspect-[523/374] w-full rounded-md border border-white/15 bg-black overflow-hidden text-left hover:border-white/60 focus-visible:outline-2 focus-visible:outline-white transition-colors"
										aria-label={`Replace or remove ${card.name}`}
										title={`${card.name} · ${card.cost} LV · click to swap or remove`}
									>
										{#if upgradeImage(card)}
											<img
												src={upgradeImage(card)}
												alt={card.name}
												class="w-full h-full object-cover display-block"
												loading="eager"
											/>
										{:else}
											<span class="w-full h-full flex flex-col items-center justify-center gap-1 p-1.5 text-secondary">
												<i
													class="xwing-miniatures-font xwing-miniatures-font-{slotFontClass(card.type)} text-xl leading-none"
													aria-hidden="true"
												></i>
												<span class="text-[9px] font-mono text-center break-words leading-tight">
													{card.name}
												</span>
											</span>
										{/if}
										<span class="absolute left-1.5 top-1.5 rounded border border-white/45 bg-black/85 px-1.5 py-0.5 text-[10px] font-mono font-bold text-white leading-none">
											{card.cost} LV
										</span>
									</button>
								{:else}
									<button
										type="button"
										onclick={() => onOpenPicker({ pilotIndex: index, slotFilter: canonicalSlot(tile.slot) })}
										class="relative aspect-[523/374] w-full rounded-md border border-dashed flex flex-col items-center justify-center gap-1 p-1.5 transition-colors {slotIsActive(tile.slot)
											? 'border-white bg-white/[0.08] text-primary shadow-[0_0_0_1px_rgba(255,255,255,0.16)]'
											: 'border-white/20 bg-white/[0.02] text-secondary hover:text-primary hover:border-white/50 hover:bg-white/[0.04]'}"
										aria-label={`Add ${tile.slot} upgrade`}
										title={`Add ${tile.slot} upgrade`}
									>
										<span class="absolute right-1.5 top-1 text-[11px] leading-none text-secondary/50" aria-hidden="true">+</span>
										<span class="inline-flex items-center justify-center w-8 h-8 sm:w-9 sm:h-9 rounded-full border border-white/15 bg-black/50">
											<i
												class="xwing-miniatures-font xwing-miniatures-font-{slotFontClass(tile.slot)} text-[22px] leading-none"
												aria-hidden="true"
											></i>
										</span>
										<span class="max-w-full text-[9px] sm:text-[10px] font-mono uppercase tracking-wider text-center leading-tight break-words">
											{tile.slot}
										</span>
									</button>
								{/if}
							{/each}
						</div>
						<p class="text-[10px] text-secondary/50 leading-snug">
							Click a filled card to replace or remove it. Click an empty slot to browse upgrades.
						</p>
					{/if}

					{#if errors.length > 0}
						<ul class="space-y-1 rounded-md border border-red-500/25 bg-red-950/20 px-2.5 py-2" role="alert">
							{#each errors as error, errorIndex (error.code + ':' + error.path + ':' + errorIndex)}
								<li class="text-[11px] font-mono text-red-200 leading-snug">• {error.message}</li>
							{/each}
						</ul>
					{/if}
				</div>
			</div>
		</div>
	</section>
{:else}
	<button
		type="button"
		onclick={() => onSelectPilot(index)}
		class="w-full text-left rounded-lg border border-[#1e1e1e] bg-gradient-to-b from-[#0d0d0d] to-[#080808] hover:border-white/30 transition-colors px-2.5 py-2 flex items-start gap-2.5"
		aria-label={`Select ${pilotCard.name} to edit loadout`}
	>
		<div class="relative w-8 sm:w-9 shrink-0">
			{#if pilotImage(pilotCard)}
				<img
					src={pilotImage(pilotCard)}
					alt=""
					class="w-full aspect-[503/700] object-cover rounded border border-white/15 display-block"
					loading="lazy"
				/>
			{:else}
				<div class="w-full aspect-[503/700] rounded border border-white/15 bg-black flex items-center justify-center">
					<StatIcon type={pilotCard.ship} size="1rem" color="rgba(255,255,255,0.4)" isShip={true} />
				</div>
			{/if}
		</div>
		<div class="min-w-0 flex-1 space-y-1.5">
			<div class="flex flex-wrap items-baseline gap-x-1.5 gap-y-0.5 min-w-0">
				<span class="text-xs font-sans font-semibold text-primary leading-tight break-words min-w-0">
					{pilotCard.name}
				</span>
				<FactionIcon faction={pilotCard.faction} size="xs" className="shrink-0" />
				<span class="text-[10px] font-mono text-secondary/60 break-words">
					{shipLabel} · {pilotCard.cost} pts
				</span>
				<span class="ml-auto shrink-0 text-[10px] font-mono text-secondary/70">
					{loadoutSpent}/{loadoutCap} LV
				</span>
			</div>
			<div class="h-1 rounded-full bg-white/10 overflow-hidden">
				<div
					class="h-full rounded-full {overLoadout ? 'bg-red-400' : 'bg-white/85'}"
					style="width: {loadoutPct}%"
				></div>
			</div>
			<div class="flex flex-wrap items-center gap-1">
				{#each entries as entry (entry.slotKey + ':' + entry.itemIndex)}
					<span class="inline-flex max-w-full items-center gap-1 rounded-full border border-white/15 bg-white/[0.03] px-1.5 py-0.5 text-[9px] font-mono text-secondary">
						<span class="break-words">{entry.card.name}</span>
						<b class="shrink-0 font-semibold text-primary">{entry.card.cost}</b>
					</span>
				{/each}
				{#each fixedCards as fixed (fixed.uid + ':' + fixed.index)}
					<span class="inline-flex max-w-full items-center gap-1 rounded-full border border-white/15 bg-white/[0.03] px-1.5 py-0.5 text-[9px] font-mono text-secondary">
						<span class="break-words">{fixed.card?.name || fixed.uid}</span>
						<b class="shrink-0 font-semibold text-primary">fixed</b>
					</span>
				{/each}
				{#if !pilotCard.is_standard_loadout}
					{#each tiles.filter((tile) => !tile.card) as tile (tile.key)}
						<span class="inline-flex max-w-full items-center gap-1 rounded-full border border-dashed border-white/20 px-1.5 py-0.5 text-[9px] font-mono text-secondary/60">
							+ {tile.slot}
						</span>
					{/each}
				{/if}
			</div>
		</div>
		<span class="shrink-0 self-center text-secondary/50 text-base leading-none" aria-hidden="true">›</span>
		{#if errors.length > 0}
			<span
				class="shrink-0 self-center rounded border border-red-500/35 bg-red-950/30 px-1 py-0.5 text-[9px] font-mono text-red-300"
				title={errors[0].message}
			>
				{errors.length}
			</span>
		{/if}
	</button>
{/if}
