<script lang="ts">
	import type {
		BuildCatalog,
		CatalogPilot,
		CatalogUpgrade,
		SquadDocument,
		SquadPilot,
	} from '$lib/build/types';
	import StatIcon from '$lib/components/StatIcon.svelte';
	import Toggle from '$lib/components/Toggle.svelte';
	import { collection } from '$lib/build/collection.svelte';
	import {
		canonicalSlot,
		slotIconType,
		SLOT_ORDER,
		slotXwsKey,
	} from '$lib/build/slots';
	import {
		pilotEffectiveSlots,
		slotOptionsFit,
		slotXwsKeyForUpgrade,
		squadNameCounts,
		upgradeSlotOptions,
	} from '$lib/build/rules';

	let {
		catalog,
		squad,
		pilot,
		pilotCard,
		slotFilter = '',
		replace = null,
		onSelect,
		onClose,
	}: {
		catalog: BuildCatalog;
		squad: SquadDocument;
		pilot: SquadPilot;
		pilotCard: CatalogPilot;
		slotFilter?: string;
		replace?: { slotKey: string; uid: string; itemIndex: number } | null;
		onSelect: (card: CatalogUpgrade, slotKey: string) => void;
		onClose: () => void;
	} = $props();

	let search = $state('');
	let overrideSlotFilter = $state<string | null>(null);
	const localSlotFilter = $derived(overrideSlotFilter ?? slotFilter);
	let onlyCompatible = $state(true);

	const oldCard = $derived(replace ? catalog.upgrades?.[replace.uid] ?? null : null);

	const otherCards = $derived.by(() => {
		const cards: CatalogUpgrade[] = [];
		for (const [slotKey, items] of Object.entries(pilot.upgrades ?? {})) {
			(items ?? []).forEach((uid, itemIndex) => {
				const isReplaced =
					replace && replace.slotKey === slotKey && replace.itemIndex === itemIndex;
				if (isReplaced) return;
				const card = catalog.upgrades?.[uid];
				if (card) cards.push(card);
			});
		}
		return cards;
	});

	const availableSlots = $derived(pilotEffectiveSlots(pilotCard, otherCards));
	const baseSpent = $derived(otherCards.reduce((sum, card) => sum + Number(card.cost ?? 0), 0));
	const counts = $derived(squadNameCounts(catalog, squad));

	function normalizeName(name: string): string {
		return String(name || '')
			.trim()
			.toLowerCase()
			.replace(/\s+/g, ' ');
	}

	const filterSlotCanonical = $derived(localSlotFilter ? canonicalSlot(localSlotFilter) : '');

	const candidates = $derived.by(() => {
		const q = search.trim().toLowerCase();
		const list = Object.values(catalog.upgrades ?? {}).filter((card) => {
			if (!card.standard || card.standard_loadout_only) return false;
			const options = upgradeSlotOptions(card);
			if (!options.length) return false;
			if (collection.ownedOnly && !collection.isOwned('upgrade', card.id)) return false;
			if (filterSlotCanonical) {
				const matchesSlot = options.some((option) =>
					option.some((slot) => canonicalSlot(slot) === filterSlotCanonical),
				);
				if (!matchesSlot) return false;
			}
			if (onlyCompatible) {
				const fits = options.some((option) => slotOptionsFit(option, availableSlots));
				if (!fits) return false;
			}
			if (q) {
				const hay = [
					card.name,
					card.type,
					card.xws,
					...(card.sides ?? []).map((side) => `${side.title ?? ''} ${side.ability ?? ''}`),
				]
					.join(' ')
					.toLowerCase();
				if (!hay.includes(q)) return false;
			}
			return true;
		});
		const order = (slot: string) => {
			const idx = SLOT_ORDER.indexOf(canonicalSlot(slot));
			return idx === -1 ? 999 : idx;
		};
		return list.sort(
			(a, b) =>
				order(a.type || a.slot_options?.[0]?.[0] || '') -
					order(b.type || b.slot_options?.[0]?.[0] || '') ||
				a.name.localeCompare(b.name),
		);
	});

	function blockReason(card: CatalogUpgrade): string {
		const options = upgradeSlotOptions(card);
		if (!options.length) return 'No slots';
		if (!options.some((option) => slotOptionsFit(option, availableSlots))) {
			return 'No free slot';
		}
		const cardKey = normalizeName(card.name || card.id);
		if (
			otherCards.some((existing) => existing.id === card.id || normalizeName(existing.name) === cardKey)
		) {
			return 'Already equipped';
		}
		const entry = counts.get(cardKey);
		let existingCount = entry?.count ?? 0;
		if (replace && oldCard && normalizeName(oldCard.name) === cardKey) {
			existingCount = Math.max(0, existingCount - 1);
		}
		const newCount = existingCount + 1;
		const limitedCaps = [card.limited ?? 0, entry?.limitedCap ?? 0].filter((n) => n > 0);
		if (limitedCaps.length && newCount > Math.min(...limitedCaps)) {
			return `Limited ${Math.min(...limitedCaps)} reached`;
		}
		const restrictedCaps = [card.restricted ?? 0, entry?.restrictedCap ?? 0].filter((n) => n > 0);
		if (restrictedCaps.length && newCount > Math.min(...restrictedCaps)) {
			return `Restricted ${Math.min(...restrictedCaps)} reached`;
		}
		if (baseSpent + Number(card.cost ?? 0) > Number(pilotCard.loadout ?? 0)) {
			return 'Over loadout';
		}
		return '';
	}

	function targetSlotKey(card: CatalogUpgrade): string {
		const options = upgradeSlotOptions(card);
		if (filterSlotCanonical) {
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
		if (blockReason(card)) return;
		onSelect(card, targetSlotKey(card));
	}

	function restrictionSummary(card: CatalogUpgrade): string {
		const parts: string[] = [];
		for (const restriction of card.restrictions ?? []) {
			for (const [key, value] of Object.entries(restriction ?? {})) {
				if (key === 'standardized' || key === 'solitary') continue;
				if (Array.isArray(value)) parts.push(`${key}: ${value.join('/')}`);
				else if (value && typeof value === 'object') {
					const rec = value as Record<string, unknown>;
					parts.push(`${key}: ${rec.type ?? ''}`);
				}
			}
		}
		return parts.join(' · ');
	}

	const inputClass =
		'w-full bg-black border border-border-dark rounded-md px-2.5 py-2 text-sm text-primary placeholder:text-secondary/50 focus:outline-none focus:border-primary/60';
</script>

<svelte:window onkeydown={(e) => { if (e.key === 'Escape') onClose(); }} />

<div class="fixed inset-0 z-[120] bg-black/75 backdrop-blur-sm flex items-end sm:items-center justify-center p-0 sm:p-4" role="dialog" aria-modal="true" aria-label="Choose upgrade">
	<button type="button" class="absolute inset-0 cursor-default" aria-label="Close upgrade picker" onclick={onClose}></button>
	<div class="relative z-10 w-full max-w-4xl max-h-[92vh] sm:max-h-[88vh] bg-terminal-panel border border-border-dark rounded-t-lg sm:rounded-lg flex flex-col overflow-hidden shadow-2xl">
		<div class="shrink-0 p-3 sm:p-4 border-b border-border-dark space-y-3">
			<div class="flex items-start justify-between gap-3">
				<div class="min-w-0">
					<h2 class="text-sm sm:text-base font-mono font-bold uppercase tracking-widest text-primary">
						{replace ? 'Replace upgrade' : 'Add upgrade'}
					</h2>
					<p class="text-[11px] font-mono text-secondary truncate">
						{pilotCard.name} · {pilotCard.ship_name || pilotCard.ship} · LV {baseSpent}/{pilotCard.loadout ?? 0}
						{#if replace && oldCard}
							<span class="text-violet-300"> · replacing {oldCard.name}</span>
						{/if}
					</p>
				</div>
				<button
					type="button"
					onclick={onClose}
					class="shrink-0 px-2.5 py-1.5 rounded-md border border-border-dark text-xs font-mono text-secondary hover:text-primary hover:border-primary/40"
				>
					Close
				</button>
			</div>
			<div class="flex flex-col sm:flex-row gap-2">
				<input
					type="search"
					bind:value={search}
					placeholder="Search upgrades..."
					class={inputClass}
					aria-label="Search upgrades"
				/>
				{#if localSlotFilter}
					<button
						type="button"
						onclick={() => (overrideSlotFilter = '')}
						class="shrink-0 px-3 py-2 rounded-md border border-primary/50 bg-white/5 text-xs font-mono text-primary hover:bg-white/10"
						title="Show all slots"
					>
						Slot: {canonicalSlot(localSlotFilter)} ×
					</button>
				{/if}
			</div>
			<div class="flex flex-wrap items-center gap-3 justify-between">
				<label class="flex items-center gap-2 text-[11px] font-mono text-secondary select-none">
					<Toggle
						checked={collection.ownedOnly}
						onchange={(e) => collection.setOwnedOnly((e.target as HTMLInputElement).checked)}
						ariaLabel="Owned only"
						size="xs"
					/>
					Owned only <span class="text-secondary/50">({collection.ownedCount('upgrade')})</span>
				</label>
				<label class="flex items-center gap-2 text-[11px] font-mono text-secondary select-none">
					<Toggle
						checked={onlyCompatible}
						onchange={(e) => (onlyCompatible = (e.target as HTMLInputElement).checked)}
						ariaLabel="Compatible only"
						size="xs"
					/>
					Only upgrades that fit open slots
				</label>
			</div>
		</div>

		<div class="flex-1 min-h-0 overflow-y-auto custom-scrollbar p-3 space-y-2">
			{#if candidates.length === 0}
				<div class="text-center py-10 px-4">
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
			{#each candidates as card (card.id)}
				{@const reason = blockReason(card)}
				{@const owned = collection.isOwned('upgrade', card.id)}
				<div
					class="flex items-center gap-2.5 p-2.5 rounded-lg border transition-colors {reason
						? 'border-border-dark/70 bg-black/30 opacity-70'
						: 'border-border-dark bg-terminal-panel hover:border-primary/30'}"
				>
					<div class="w-10 h-10 rounded-md bg-black border border-white/10 overflow-hidden flex items-center justify-center shrink-0">
						{#if card.image}
							<img src={card.image} alt={card.name} class="w-full h-full object-contain" loading="lazy" />
						{:else}
							<StatIcon type={slotIconType(card.type)} size="1.25rem" color="rgba(255,255,255,0.45)" />
						{/if}
					</div>
					<div class="min-w-0 flex-1">
						<div class="flex items-center gap-1.5">
							<span class="text-sm font-sans font-semibold text-primary truncate">{card.name}</span>
						</div>
						<p class="text-[11px] font-mono text-secondary truncate">
							{card.type || 'Upgrade'}
							{#if card.slot_options?.[0]?.length && (card.slot_options[0].length > 1 || card.slot_options.length > 1)}
								· {card.slot_options.map((o) => o.join('+')).join(' / ')}
							{/if}
						</p>
						{#if restrictionSummary(card)}
							<p class="text-[10px] font-mono text-secondary/60 truncate" title={restrictionSummary(card)}>
								{restrictionSummary(card)}
							</p>
						{/if}
						<div class="mt-1 flex flex-wrap gap-1">
							<span class="px-1.5 py-0.5 rounded bg-violet-500/15 text-violet-300 border border-violet-500/25 text-[10px] font-mono font-bold">
								LV {card.cost}
							</span>
							{#if (card.limited ?? 0) > 0}
								<span class="px-1.5 py-0.5 rounded bg-white/5 text-secondary border border-border-dark text-[10px] font-mono">
									LIM {card.limited}
								</span>
							{/if}
							{#if (card.restricted ?? 0) > 0}
								<span class="px-1.5 py-0.5 rounded bg-amber-500/10 text-amber-300 border border-amber-500/25 text-[10px] font-mono">
									REST {card.restricted}
								</span>
							{/if}
						</div>
					</div>
					<div class="flex flex-col items-end gap-1.5 shrink-0">
						<label class="flex items-center gap-1 text-[9px] font-mono uppercase tracking-wider text-secondary cursor-pointer">
							<Toggle
								checked={owned}
								onchange={(e) => collection.toggleOwned('upgrade', card.id, e)}
								ariaLabel={`Owned: ${card.name}`}
								size="xs"
							/>
							<span>Own</span>
						</label>
						<button
							type="button"
							disabled={Boolean(reason)}
							onclick={() => handleSelect(card)}
							class="px-2.5 py-1 rounded-md text-[11px] font-mono font-bold border transition-colors {reason
								? 'border-border-dark text-secondary/50 bg-black cursor-not-allowed'
								: 'border-primary/50 text-primary bg-white/5 hover:bg-white/10 active:bg-white/15'}"
							title={reason || (replace ? 'Replace with this upgrade' : 'Add this upgrade')}
						>
							{reason || (replace ? 'Replace' : '+ Add')}
						</button>
					</div>
				</div>
			{/each}
		</div>
	</div>
</div>
