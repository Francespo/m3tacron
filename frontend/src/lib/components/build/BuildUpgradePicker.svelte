<script lang="ts">
	import type {
		BuildCatalog,
		CatalogPilot,
		CatalogUpgrade,
		SquadDocument,
		SquadPilot,
	} from '$lib/build/types';
	import BuildGameText from '$lib/components/build/BuildGameText.svelte';
	import Toggle from '$lib/components/Toggle.svelte';
	import { collection } from '$lib/build/collection.svelte';
	import {
		canonicalSlot,
		isWildcardSlot,
		slotDisplayLabel,
		slotFontClass,
		slotXwsKey,
	} from '$lib/build/slots';
	import {
		pilotSlotTiles,
		slotOptionsFit,
		slotXwsKeyForUpgrade,
		squadNameCounts,
		upgradeRequirementFailures,
		upgradeRequirements,
		upgradeSlotOptionsForPilot,
	} from '$lib/build/rules';
	import { upgradeArtwork, upgradeEffectText, upgradeSides } from '$lib/build/cards';
	import type { PilotSlotEntry } from '$lib/build/rules';

	let {
		catalog,
		squad,
		pilot,
		pilotCard,
		slotFilter = '',
		replace = null,
		onSelect,
		onRemove,
		onClose,
	}: {
		catalog: BuildCatalog;
		squad: SquadDocument;
		pilot: SquadPilot;
		pilotCard: CatalogPilot;
		slotFilter?: string;
		replace?: { slotKey: string; uid: string; itemIndex: number } | null;
		onSelect: (card: CatalogUpgrade, slotKey: string) => void;
		onRemove?: () => void;
		onClose: () => void;
	} = $props();

	let search = $state('');
	let overrideSlotFilter = $state<string | null>(null);
	let previewId = $state<string | null>(null);

	const localSlotFilter = $derived(overrideSlotFilter ?? slotFilter);
	const filterSlotCanonical = $derived(localSlotFilter ? canonicalSlot(localSlotFilter) : '');
	const filterIsWildcard = $derived(isWildcardSlot(localSlotFilter));
	const oldCard = $derived(replace ? catalog.upgrades?.[replace.uid] ?? null : null);

	const otherEntries = $derived.by(() => {
		const entries: PilotSlotEntry[] = [];
		for (const [slotKey, items] of Object.entries(pilot.upgrades ?? {})) {
			(items ?? []).forEach((uid, itemIndex) => {
				if (replace && replace.slotKey === slotKey && replace.itemIndex === itemIndex) return;
				const card = catalog.upgrades?.[uid];
				if (card) entries.push({ uid, slotKey, itemIndex, card });
			});
		}
		return entries;
	});
	const otherCards = $derived(otherEntries.map((entry) => entry.card));
	const remainingSlots = $derived.by(() => {
		const map = new Map<string, number>();
		for (const tile of pilotSlotTiles(pilotCard, otherEntries)) {
			if (tile.card) continue;
			map.set(tile.slot, (map.get(tile.slot) ?? 0) + 1);
		}
		return map;
	});
	const loadoutCap = $derived(Number(pilotCard.loadout ?? 0));
	const baseSpent = $derived(
		otherEntries.reduce((sum, entry) => sum + Number(entry.card.cost ?? 0), 0),
	);
	const remainingLoadout = $derived(Math.max(0, loadoutCap - baseSpent));
	const counts = $derived(squadNameCounts(catalog, squad));
	const isStandardLoadout = $derived(Boolean(pilotCard.is_standard_loadout));

	function normalizeName(name: string): string {
		return String(name || '')
			.trim()
			.toLowerCase()
			.replace(/\s+/g, ' ');
	}

	function blockStatus(card: CatalogUpgrade): {
		reasons: string[];
		requirementFailures: string[];
	} {
		const requirementFailures = upgradeRequirementFailures(
			card,
			pilotCard,
			otherCards,
			catalog,
		);
		const otherReasons: string[] = [];

		const options = upgradeSlotOptionsForPilot(card, pilotCard);
		if (!options.length) otherReasons.push('No slots');
		else if (!options.some((option) => slotOptionsFit(option, remainingSlots))) {
			otherReasons.push('No free slot');
		}
		const cardKey = normalizeName(card.name || card.id);
		if (
			otherCards.some(
				(existing) => existing.id === card.id || normalizeName(existing.name) === cardKey,
			)
		) {
			otherReasons.push('Already equipped');
		}
		const entry = counts.get(cardKey);
		let existingCount = entry?.count ?? 0;
		if (replace && oldCard && normalizeName(oldCard.name) === cardKey) {
			existingCount = Math.max(0, existingCount - 1);
		}
		const newCount = existingCount + 1;
		const limitedCaps = [card.limited ?? 0, entry?.limitedCap ?? 0].filter((n) => n > 0);
		if (limitedCaps.length && newCount > Math.min(...limitedCaps)) {
			otherReasons.push(`Limited ${Math.min(...limitedCaps)} reached`);
		}
		const restrictedCaps = [card.restricted ?? 0, entry?.restrictedCap ?? 0].filter((n) => n > 0);
		if (restrictedCaps.length && newCount > Math.min(...restrictedCaps)) {
			otherReasons.push(`Restricted ${Math.min(...restrictedCaps)} reached`);
		}
		if (baseSpent + Number(card.cost ?? 0) > loadoutCap) {
			otherReasons.push('Over budget');
		}
		const requirements = [...new Set(requirementFailures)];
		const other = [...new Set(otherReasons)];
		return {
			requirementFailures: requirements,
			reasons: [...new Set([...requirements, ...other])],
		};
	}

	const candidateRows = $derived.by(() => {
		const q = search.trim().toLowerCase();
		const rows = Object.values(catalog.upgrades ?? {})
			.filter((card) => {
				if (!card.standard || card.standard_loadout_only) return false;
				if (replace && oldCard && card.id === oldCard.id) return false;
				const options = upgradeSlotOptionsForPilot(card, pilotCard);
				if (!options.length) return false;
				if (collection.ownedOnly && !collection.isOwned('upgrade', card.id)) return false;
				if (filterSlotCanonical) {
					const matchesSlot = options.some((option) =>
						option.some((slot) => canonicalSlot(slot) === filterSlotCanonical),
					);
					if (!matchesSlot) return false;
				}
				if (q) {
					const cardRequirements = upgradeRequirements(card, catalog);
					const hay = [
						card.name,
						card.type,
						card.xws,
						card.id,
						...(card.sides ?? []).map((side) => `${side.title ?? ''} ${side.ability ?? ''}`),
						...cardRequirements,
					]
						.join(' ')
						.toLowerCase();
					if (!hay.includes(q)) return false;
				}
				return true;
			})
			.map((card) => {
				const status = blockStatus(card);
				const rowReason = status.requirementFailures.length
					? status.requirementFailures.join(' · ')
					: status.reasons.join(' · ');
				return {
					card,
					reasons: status.reasons,
					requirementFailures: status.requirementFailures,
					reason: rowReason,
					fullReason: status.reasons.join(' · '),
					blocked: status.reasons.length > 0,
				};
			});

		// Owner v2: always sort by cost ascending, then title.
		return rows.sort(
			(a, b) =>
				Number(a.card.cost ?? 0) - Number(b.card.cost ?? 0) ||
				a.card.name.localeCompare(b.card.name),
		);
	});

	const previewRow = $derived(
		candidateRows.find((row) => row.card.id === previewId) ??
			candidateRows.find((row) => !row.blocked) ??
			candidateRows[0] ??
			null,
	);
	const detailCard = $derived(previewRow?.card ?? (replace ? oldCard : null));
	const detailBlocked = $derived(previewRow ? previewRow.blocked : true);
	const detailBlockedReason = $derived(previewRow?.fullReason ?? '');
	const detailSides = $derived(
		upgradeSides(detailCard).filter((side) => String(side.ability ?? '').trim()),
	);
	const detailEffect = $derived(upgradeEffectText(detailCard));
	const detailRequirements = $derived(detailCard ? upgradeRequirements(detailCard, catalog) : []);
	const detailSlotLabel = $derived(
		detailCard
			? slotDisplayLabel(
					localSlotFilter ||
						detailCard.slot_options?.[0]?.[0] ||
						detailCard.type ||
						'',
				) || 'Upgrade'
			: 'Upgrade',
	);
	const detailIconSlot = $derived(
		detailCard?.slot_options?.[0]?.[0] || detailCard?.type || localSlotFilter || 'Modification',
	);

	function targetSlotKey(card: CatalogUpgrade): string {
		const options = upgradeSlotOptionsForPilot(card, pilotCard);
		if (filterSlotCanonical && !filterIsWildcard) {
			const match = options.find((option) =>
				option.some((slot) => canonicalSlot(slot) === filterSlotCanonical),
			);
			if (match) return slotXwsKey(filterSlotCanonical);
		}
		if (replace?.slotKey) {
			const replaceCanonical = canonicalSlot(replace.slotKey);
			const match = options.find((option) =>
				option.some((slot) => canonicalSlot(slot) === replaceCanonical),
			);
			if (match) return replace.slotKey;
		}
		return slotXwsKeyForUpgrade(card);
	}

	function handleSelect(card: CatalogUpgrade) {
		if (blockStatus(card).reasons.length) return;
		onSelect(card, targetSlotKey(card));
	}

	const inputClass =
		'w-full bg-black border border-border-dark rounded-md px-2.5 py-2 text-xs text-primary placeholder:text-secondary/50 focus:outline-none focus:border-white/50';
	const legalCount = $derived(candidateRows.filter((row) => !row.blocked).length);
</script>

<div class="flex h-full min-h-0 max-h-full flex-col bg-terminal-panel">
	<!-- Picker header -->
	<div class="shrink-0 border-b border-border-dark p-3 space-y-2.5">
		<div class="flex items-start justify-between gap-2">
			<div class="min-w-0">
				<p class="text-[10px] font-mono uppercase tracking-[0.16em] text-secondary/70">
					Choose upgrade
				</p>
				<div class="mt-0.5 flex items-center gap-1.5 min-w-0">
					<i
						class="xwing-miniatures-font xwing-miniatures-font-{slotFontClass(localSlotFilter)} text-base leading-none text-primary shrink-0"
						aria-hidden="true"
					></i>
					<span class="min-w-0 text-sm font-sans font-bold text-primary break-words">
						{localSlotFilter ? slotDisplayLabel(localSlotFilter) : 'All slots'}
					</span>
					<span class="min-w-0 text-[11px] font-mono text-secondary/60 break-words">
						for {pilotCard.name}
					</span>
				</div>
			</div>
			<button
				type="button"
				onclick={onClose}
				class="shrink-0 inline-flex items-center justify-center w-7 h-7 rounded-md border border-border-dark text-secondary hover:text-primary hover:border-white/40"
				aria-label="Close upgrade picker"
			>
				×
			</button>
		</div>

		<div class="flex items-center justify-between gap-2">
			<span class="inline-flex items-center rounded border border-violet-500/35 bg-violet-500/10 px-1.5 py-0.5 text-[10px] font-mono text-violet-300">
				{remainingLoadout} LV available
			</span>
			<span class="text-[10px] font-mono text-violet-300/75 truncate">
				{baseSpent} / {loadoutCap} LV used
				{#if replace && oldCard}
					· replacing {oldCard.name}
				{/if}
			</span>
		</div>

		<input
			type="search"
			bind:value={search}
			placeholder="Search name, effect, text or requirement..."
			class={inputClass}
			aria-label="Search upgrades"
		/>

		<div class="flex flex-wrap items-center gap-1.5">
			{#if localSlotFilter}
				<button
					type="button"
					onclick={() => (overrideSlotFilter = '')}
					class="inline-flex items-center gap-1 rounded border border-white/35 bg-white/10 px-2 py-1 text-[10px] font-mono text-primary hover:bg-white/15"
					title="Show all slots"
				>
					{slotDisplayLabel(localSlotFilter)}
					<span class="text-secondary/60" aria-hidden="true">×</span>
				</button>
			{/if}
			<span class="inline-flex items-center rounded border border-violet-500/30 bg-violet-500/10 px-2 py-1 text-[10px] font-mono text-violet-300">
				LV ≤ {remainingLoadout}
			</span>
			<span class="inline-flex items-center rounded border border-border-dark px-2 py-1 text-[10px] font-mono text-secondary">
				Standard
			</span>
			<span class="inline-flex items-center rounded border border-border-dark px-2 py-1 text-[10px] font-mono text-secondary">
				Sort: cost ↑
			</span>
			<button
				type="button"
				onclick={() => collection.setOwnedOnly(!collection.ownedOnly)}
				aria-pressed={collection.ownedOnly}
				class="inline-flex items-center rounded border px-2 py-1 text-[10px] font-mono transition-colors {collection.ownedOnly
					? 'border-white/50 bg-white/10 text-primary'
					: 'border-border-dark text-secondary hover:text-primary hover:border-white/35'}"
			>
				Owned only ({collection.ownedCount('upgrade')})
			</button>
		</div>
	</div>

	<div class="shrink-0 p-3 pb-2">
		<!-- Selected / hovered card detail: Infinite Arenas artwork only + full rules text -->
		{#if detailCard}
			<div
				class="rounded-lg border border-border-dark bg-terminal-panel overflow-hidden flex flex-col"
				style="height: min(350px, 42vh)"
				aria-live="polite"
			>
				{#if upgradeArtwork(detailCard)}
					<img
						src={upgradeArtwork(detailCard)}
						alt="{detailCard.name} artwork"
						class="w-full h-24 sm:h-28 shrink-0 object-cover display-block border-b border-white/10"
						loading="lazy"
					/>
				{:else}
					<div class="w-full h-24 sm:h-28 shrink-0 bg-white/[0.03] flex items-center justify-center border-b border-white/10">
						<i
							class="xwing-miniatures-font xwing-miniatures-font-{slotFontClass(detailIconSlot)} text-3xl leading-none text-secondary/60"
							aria-hidden="true"
						></i>
					</div>
				{/if}
				<div class="flex min-h-0 flex-1 flex-col gap-1.5 p-2.5">
					<div class="flex shrink-0 items-start justify-between gap-2">
						<div class="min-w-0">
							<h3 class="flex items-start gap-1.5 text-sm font-sans font-bold text-primary leading-tight break-words">
								<i
									class="xwing-miniatures-font xwing-miniatures-font-{slotFontClass(detailIconSlot)} mt-0.5 shrink-0 text-sm leading-none text-secondary"
									aria-hidden="true"
								></i>
								<span class="min-w-0 break-words">{detailCard.name}</span>
							</h3>
							<p class="mt-0.5 text-[10px] font-mono uppercase tracking-wider text-secondary/60 break-words">
								{detailCard.type || detailSlotLabel}
								{#if (detailCard.limited ?? 0) > 0}· LIM {detailCard.limited}{/if}
								{#if (detailCard.restricted ?? 0) > 0}· REST {detailCard.restricted}{/if}
							</p>
						</div>
						<span class="shrink-0 rounded border border-violet-500/35 bg-violet-500/15 px-1.5 py-0.5 text-[10px] font-mono font-bold text-violet-300">
							{detailCard.cost} LV
						</span>
					</div>

					<div class="min-h-0 flex-1 overflow-y-auto custom-scrollbar pr-0.5">
						{#if detailSides.length > 1}
							<div class="space-y-1.5">
								{#each detailSides as side, index (index)}
									<div>
										{#if side.title}
											<p class="text-[10px] font-mono uppercase tracking-wider text-secondary/70">
												{side.title}
											</p>
										{/if}
										<BuildGameText
											text={side.ability}
											className="block text-[11px] leading-relaxed text-primary/90"
										/>
									</div>
								{/each}
							</div>
						{:else if detailEffect || detailSides[0]?.ability}
							<BuildGameText
								text={detailSides[0]?.ability || detailEffect}
								className="block text-[11px] leading-relaxed text-primary/90"
							/>
						{:else}
							<p class="text-xs text-secondary/60">No card effect text.</p>
						{/if}
					</div>

					{#if detailRequirements.length}
						<p class="shrink-0 border-t border-border-dark pt-1.5 text-[10px] font-mono text-secondary/70 leading-snug">
							<span class="text-secondary/90">Requirements:</span>
							{detailRequirements.join(' · ')}
						</p>
					{/if}

					{#if previewRow?.blocked}
						<p class="shrink-0 text-[10px] font-mono text-red-300/80 leading-snug">
							Unavailable: {detailBlockedReason}
						</p>
					{/if}

					<div class="flex shrink-0 items-center justify-between gap-2">
						<label class="flex items-center gap-1.5 text-[10px] font-mono text-secondary select-none cursor-pointer">
							<Toggle
								checked={collection.isOwned('upgrade', detailCard.id)}
								onchange={(e) => collection.toggleOwned('upgrade', detailCard.id, e)}
								ariaLabel={`Owned: ${detailCard.name}`}
								size="xs"
							/>
							<span>Owned</span>
						</label>
						{#if previewRow && !previewRow.blocked}
							<span class="text-[10px] font-mono text-emerald-400/75">
								Legal for this pilot
							</span>
						{/if}
					</div>

					<div class="flex shrink-0 items-stretch gap-1.5">
						{#if previewRow}
							<button
								type="button"
								disabled={detailBlocked}
								onclick={() => handleSelect(previewRow.card)}
								class="flex-1 min-w-0 px-2.5 py-2 rounded-md text-xs font-mono font-bold border transition-colors {detailBlocked
									? 'border-border-dark text-secondary/40 bg-black cursor-not-allowed'
									: 'border-white bg-white text-black hover:bg-white/90'}"
								title={replace ? 'Replace with this upgrade' : 'Add this upgrade'}
							>
								<span class="block truncate">
									{replace ? `Replace with ${previewRow.card.name}` : `Add to ${pilotCard.name}`}
								</span>
							</button>
						{/if}
						{#if replace && onRemove}
							<button
								type="button"
								onclick={onRemove}
								class="shrink-0 px-2.5 py-2 rounded-md text-xs font-mono border border-border-dark text-secondary hover:text-red-300 hover:border-red-500/40 transition-colors"
							>
								Remove
							</button>
						{/if}
					</div>
				</div>
			</div>
		{:else if isStandardLoadout}
			<div class="rounded-lg border border-border-dark bg-black/30 p-3 text-xs font-mono text-secondary">
				Standard Loadout pilots use fixed upgrades only.
			</div>
		{/if}
	</div>

	<!-- Title-first rows: type icon + title + LV cost only; blocked rows greyed with compact reason -->
	<div class="flex-1 min-h-0 overflow-y-auto custom-scrollbar px-3 pb-3 space-y-1.5">
		<div class="space-y-1.5" role="list" aria-label="Available upgrades">
			{#if candidateRows.length === 0}
				<div class="text-center py-8 px-4">
					<p class="text-sm font-mono text-secondary">No upgrades match these filters.</p>
					{#if collection.ownedOnly}
						<button
							type="button"
							onclick={() => collection.setOwnedOnly(false)}
							class="mt-3 px-3 py-1.5 text-xs font-mono border border-border-dark rounded-md text-secondary hover:text-primary"
						>
							Show all upgrades
						</button>
					{/if}
				</div>
			{/if}
			{#each candidateRows as row (row.card.id)}
				{@const active = previewRow?.card.id === row.card.id}
				{@const slotClass = slotFontClass(
					row.card.slot_options?.[0]?.[0] || row.card.type || localSlotFilter,
				)}
				<div onmouseenter={() => (previewId = row.card.id)} role="listitem">
					<button
						type="button"
						disabled={row.blocked}
						onfocus={() => (previewId = row.card.id)}
						onclick={() => (previewId = row.card.id)}
						aria-label={`${row.card.name}, ${row.card.cost} LV${row.blocked ? `, unavailable: ${row.reason}` : ''}`}
						title={row.reason || row.card.name}
						class="w-full flex items-start gap-2 rounded-md border px-2.5 py-2 text-left transition-colors {row.blocked
							? 'border-border-dark/60 bg-black/20 grayscale cursor-not-allowed'
							: active
								? 'border-primary/45 bg-white/[0.07]'
								: 'border-border-dark bg-terminal-panel hover:border-primary/30 hover:bg-white/[0.03]'}"
					>
						<i
							class="xwing-miniatures-font xwing-miniatures-font-{slotClass} mt-0.5 shrink-0 text-base leading-none {row.blocked ? 'text-secondary/50 opacity-40' : 'text-secondary'}"
							aria-hidden="true"
						></i>
						<span class="min-w-0 flex-1">
							<span class="flex items-center justify-between gap-2 {row.blocked ? 'opacity-40' : ''}">
								<span class="min-w-0 text-xs font-sans font-semibold text-primary leading-tight break-words">
									{row.card.name}
								</span>
								<span class="shrink-0 rounded border border-violet-500/30 bg-violet-500/15 px-1 py-0.5 text-[9px] font-mono text-violet-300">
									{row.card.cost} LV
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
			<span>{legalCount} legal · sorted by cost ↑</span>
			<span>Click a row for full text</span>
		</div>
	</div>
</div>
