<script lang="ts">
	import ErrorPanel from '$lib/components/ErrorPanel.svelte';
	import FactionIcon from '$lib/components/FactionIcon.svelte';
	import PendingIndicator from '$lib/components/PendingIndicator.svelte';
	import EvidenceBadge from '$lib/components/build/recommender/EvidenceBadge.svelte';
	import NeuralMetaBadge from '$lib/components/build/recommender/NeuralMetaBadge.svelte';
	import FilterMultiPicker from '$lib/components/build/recommender/FilterMultiPicker.svelte';
	import type { PickerOption } from '$lib/components/build/recommender/FilterMultiPicker.svelte';
	import {
		completeSquad,
		fetchLoadoutProposals,
		fetchReadyLists,
		isAbortError,
	} from '$lib/api/recommender';
	import { normalizeSquad, toXws } from '$lib/build/codec';
	import { recommenderSession } from '$lib/build/recommender.svelte';
	import { validateSquad } from '$lib/build/rules';
	import { slotFontClass } from '$lib/build/slots';
	import { suggestPilotLoadout } from '$lib/build/suggest';
	import type {
		BuildCatalog,
		CompleteResponse,
		CompletionProposal,
		ListProposal,
		ListsResponse,
		LoadoutProposal,
		LoadoutResponse,
		SquadDocument,
	} from '$lib/build/types';
	import { buildYasbUrl } from '$lib/build/yasb';

	export type RecommenderTab = 'loadouts' | 'lists' | 'complete';

	let {
		catalog,
		squad,
		selectedPilotIndex,
		activeTab,
		onTabChange,
		onSelectPilot,
		onApplyLoadout,
		onUseList,
		onApplyCompletion,
		onClose,
	}: {
		catalog: BuildCatalog;
		squad: SquadDocument;
		selectedPilotIndex: number;
		activeTab: RecommenderTab;
		onTabChange: (tab: RecommenderTab) => void;
		onSelectPilot: (index: number) => void;
		onApplyLoadout: (
			pilotIndex: number,
			upgrades: Record<string, string[]>,
			successMessage?: string,
		) => { ok: boolean; message: string };
		onUseList: (doc: SquadDocument) => { ok: boolean; message: string };
		onApplyCompletion: (doc: SquadDocument) => { ok: boolean; message: string };
		onClose: () => void;
	} = $props();

	const tabs: Array<{ id: RecommenderTab; label: string }> = [
		{ id: 'loadouts', label: 'Loadouts' },
		{ id: 'lists', label: 'Ready lists' },
		{ id: 'complete', label: 'Complete' },
	];

	const currentPilot = $derived(squad.pilots[selectedPilotIndex] ?? null);
	const currentPilotCard = $derived(
		currentPilot && catalog ? catalog.pilots?.[currentPilot.id] ?? null : null,
	);
	const squadXwsJson = $derived(catalog ? JSON.stringify(toXws(squad, catalog)) : '');
	const inputClass =
		'w-full bg-black border border-border-dark rounded-md px-2.5 py-2 text-xs text-primary placeholder:text-secondary/50 focus:outline-none focus:border-white/50';
	const selectClass =
		'w-full bg-black border border-border-dark rounded-md px-2 py-1.5 text-xs font-sans text-primary focus:outline-none focus:border-white/50';

	/* ------------------------------ Loadouts ------------------------------ */
	let loadoutLoading = $state(false);
	let loadoutError = $state('');
	let loadoutResponse = $state<LoadoutResponse | null>(null);
	let loadoutResponseKey = $state('');
	let loadoutApplyError = $state('');
	let loadoutAbort: AbortController | null = null;
	let lastLoadoutKey = $state('');

	const loadoutKey = $derived(`${currentPilot?.id ?? ''}|${squadXwsJson}`);

	async function loadLoadout(pilotId: string, pilotIndex: number) {
		loadoutAbort?.abort();
		const controller = new AbortController();
		loadoutAbort = controller;
		const requestKey = loadoutKey;
		loadoutLoading = true;
		loadoutError = '';
		loadoutApplyError = '';
		const card = catalog.pilots?.[pilotId];
		const pilot = squad.pilots[pilotIndex];
		if (!pilot || !card) {
			loadoutLoading = false;
			return;
		}
		try {
			const response = await fetchLoadoutProposals(
				{
					pilot_xws: pilotId,
					faction: card.faction || squad.faction || null,
					current_squad_xws: toXws(squad, catalog),
					exclude_cards: [],
					exclude_signatures: recommenderSession.excludesFor(pilotId),
					count: 3,
					seed: recommenderSession.seedFor(pilotId),
					include_experimental: false,
				},
				controller.signal,
			);
			if (controller.signal.aborted) return;
			loadoutResponse = response;
			loadoutResponseKey = requestKey;
		} catch (error) {
			if (isAbortError(error) || controller.signal.aborted) return;
			// Local greedy fallback when the recommender API is unreachable/errors.
			const result = suggestPilotLoadout(squad, catalog, pilotIndex);
			const updated = result.squad.pilots[pilotIndex];
			if (updated && result.added > 0) {
				const outcome = onApplyLoadout(
					pilotIndex,
					updated.upgrades,
					`Recommender unavailable; used local suggestion. ${result.message}`,
				);
				if (outcome.ok) {
					onClose();
					return;
				}
				loadoutError = outcome.message;
			} else {
				loadoutError = result.message || 'Could not load suggestions.';
			}
		} finally {
			if (loadoutAbort === controller) loadoutLoading = false;
		}
	}

	async function regenerateLoadout() {
		if (!currentPilot) return;
		const signatures =
			loadoutResponseKey === loadoutKey
				? (loadoutResponse?.proposals ?? []).map((proposal) => proposal.signature)
				: [];
		recommenderSession.addExcludes(currentPilot.id, signatures);
		recommenderSession.bumpSeed(currentPilot.id);
		loadoutResponse = null;
		await loadLoadout(currentPilot.id, selectedPilotIndex);
	}

	function retryLoadout() {
		if (!currentPilot) return;
		void loadLoadout(currentPilot.id, selectedPilotIndex);
	}

	function applyLoadoutProposal(proposal: LoadoutProposal) {
		if (!currentPilot) return;
		if (loadoutResponseKey !== loadoutKey) return;
		loadoutApplyError = '';
		const outcome = onApplyLoadout(selectedPilotIndex, proposal.upgrades);
		if (outcome.ok) onClose();
		else loadoutApplyError = outcome.message;
	}

	$effect(() => {
		if (activeTab !== 'loadouts') return;
		const pilot = currentPilot;
		const card = currentPilotCard;
		if (!pilot || !card || card.is_standard_loadout) {
			loadoutAbort?.abort();
			loadoutResponse = null;
			loadoutResponseKey = '';
			loadoutError = '';
			loadoutApplyError = '';
			lastLoadoutKey = '';
			return;
		}
		const key = loadoutKey;
		if (!key || key === lastLoadoutKey) return;
		lastLoadoutKey = key;
		loadoutResponse = null;
		loadoutResponseKey = '';
		void loadLoadout(pilot.id, selectedPilotIndex);
	});

	/* ------------------------------- Lists -------------------------------- */
	let listFaction = $state('');
	let listIncludeCards = $state<string[]>([]);
	let listIncludeMode = $state<'all' | 'any'>('all');
	let listExcludeCards = $state<string[]>([]);
	let listExcludeMode = $state<'any' | 'all'>('any');
	let listIncludeShips = $state<string[]>([]);
	let listMinPoints = $state(47);
	let listMaxPoints = $state(50);
	let listItems = $state<ListProposal[]>([]);
	let listResponseKey = $state('');
	let listTotal = $state<number | null>(null);
	let listOffset = $state(0);
	let listHasMore = $state(false);
	let listLoading = $state(false);
	let listError = $state('');
	let listActionError = $state('');
	let listAbort: AbortController | null = null;
	let lastListKey = $state('');

	const cardOptions = $derived.by((): PickerOption[] => {
		const byId = new Map<string, PickerOption>();
		for (const pilot of Object.values(catalog.pilots ?? {})) {
			if (pilot.standard === false) continue;
			byId.set(pilot.id, {
				id: pilot.id,
				name: pilot.name || pilot.id,
				meta: `${pilot.ship_name || pilot.ship || 'Ship'} · ${pilot.cost} pts`,
				kind: 'pilot',
				faction: pilot.faction,
			});
		}
		for (const upgrade of Object.values(catalog.upgrades ?? {})) {
			if (upgrade.standard === false || byId.has(upgrade.id)) continue;
			byId.set(upgrade.id, {
				id: upgrade.id,
				name: upgrade.name || upgrade.id,
				meta: `${upgrade.type || upgrade.slot_options?.[0]?.[0] || 'Upgrade'} · ${upgrade.cost} LV`,
				kind: 'upgrade',
				type: upgrade.type || upgrade.slot_options?.[0]?.[0] || '',
			});
		}
		return [...byId.values()].sort((a, b) => a.name.localeCompare(b.name));
	});

	const shipOptions = $derived.by((): PickerOption[] =>
		Object.values(catalog.ships ?? {})
			.map((ship) => ({
				id: ship.xws,
				name: ship.name || ship.xws,
				meta: ship.size || 'Ship',
				kind: 'ship' as const,
			}))
			.sort((a, b) => a.name.localeCompare(b.name)),
	);

	const listFilterError = $derived.by(() => {
		const min = Number(listMinPoints);
		const max = Number(listMaxPoints);
		if (!Number.isFinite(min) || !Number.isFinite(max)) return 'Points bounds must be numbers.';
		if (min < 0 || max > 50) return 'Points bounds must be between 0 and 50.';
		if (min > max) return 'Minimum points cannot exceed maximum points.';
		return '';
	});

	const listFilterKey = $derived(
		JSON.stringify({
			faction: listFaction,
			min: listMinPoints,
			max: listMaxPoints,
			includeMode: listIncludeMode,
			excludeMode: listExcludeMode,
			includeCards: [...listIncludeCards].sort(),
			excludeCards: [...listExcludeCards].sort(),
			includeShips: [...listIncludeShips].sort(),
		}),
	);
	const visibleListItems = $derived(listResponseKey === listFilterKey ? listItems : []);

	async function fetchListsPage(offset: number, append: boolean) {
		if (listFilterError) return;
		listAbort?.abort();
		const controller = new AbortController();
		listAbort = controller;
		const requestKey = listFilterKey;
		listLoading = true;
		listError = '';
		listActionError = '';
		try {
			const response: ListsResponse = await fetchReadyLists(
				{
					faction: listFaction || null,
					include_ships: listIncludeShips,
					include_cards: listIncludeCards,
					include_mode: listIncludeMode,
					exclude_cards: listExcludeCards,
					exclude_mode: listExcludeMode,
					min_points: Number(listMinPoints),
					max_points: Number(listMaxPoints),
					limit: 6,
					offset,
					include_experimental: false,
				},
				controller.signal,
			);
			if (controller.signal.aborted) return;
			const incoming = response.lists ?? [];
			if (append) {
				const seen = new Set(listItems.map((item) => item.signature));
				const next = [...listItems];
				for (const item of incoming) {
					if (!seen.has(item.signature)) {
						seen.add(item.signature);
						next.push(item);
					}
				}
				listItems = next;
			} else {
				listItems = incoming;
			}
			listResponseKey = requestKey;
			const total = response.total ?? null;
			listTotal = total;
			const newOffset = offset + incoming.length;
			listOffset = newOffset;
			listHasMore = incoming.length >= 6 && (total === null || newOffset < total);
		} catch (error) {
			if (isAbortError(error) || controller.signal.aborted) return;
			listError = error instanceof Error ? error.message : 'Could not load ready lists.';
		} finally {
			if (listAbort === controller) listLoading = false;
		}
	}

	function loadMoreLists() {
		if (listLoading || !listHasMore) return;
		void fetchListsPage(listOffset, true);
	}

	function retryLists() {
		void fetchListsPage(0, false);
	}

	function toggleListCard(kind: 'include' | 'exclude' | 'ship', id: string) {
		const current =
			kind === 'include' ? listIncludeCards : kind === 'exclude' ? listExcludeCards : listIncludeShips;
		const next = current.includes(id) ? current.filter((value) => value !== id) : [...current, id];
		if (kind === 'include') listIncludeCards = next;
		else if (kind === 'exclude') listExcludeCards = next;
		else listIncludeShips = next;
	}

	function useReadyList(proposal: ListProposal) {
		listActionError = '';
		let normalized: SquadDocument;
		try {
			normalized = normalizeSquad(proposal.xws, catalog);
		} catch (error) {
			listActionError = error instanceof Error ? error.message : 'Could not import this list.';
			return;
		}
		const validation = validateSquad(normalized, catalog);
		if (!validation.legal) {
			listActionError = `This list is not legal under current points: ${validation.errors[0]?.message ?? 'validation failed'}`;
			return;
		}
		if (squad.pilots.length > 0) {
			const confirmed =
				typeof window !== 'undefined'
					? window.confirm('Replace the current squad with this ready list?')
					: false;
			if (!confirmed) return;
		}
		const result = onUseList(normalized);
		if (result.ok) onClose();
		else listActionError = result.message;
	}

	$effect(() => {
		if (activeTab !== 'lists') return;
		if (listFilterError) {
			listAbort?.abort();
			listLoading = false;
			listError = '';
			listItems = [];
			listTotal = null;
			listOffset = 0;
			listHasMore = false;
			lastListKey = listFilterKey;
			return;
		}
		const key = listFilterKey;
		if (key === lastListKey) return;
		lastListKey = key;
		listItems = [];
		listResponseKey = '';
		listTotal = null;
		listOffset = 0;
		listHasMore = false;
		listError = '';
		void fetchListsPage(0, false);
	});

	/* ------------------------------ Complete ------------------------------- */
	let completeExcludeCards = $state<string[]>([]);
	let completeLoading = $state(false);
	let completeError = $state('');
	let completeResponse = $state<CompleteResponse | null>(null);
	let completeResponseKey = $state('');
	let completeApplyError = $state('');
	let completeAbort: AbortController | null = null;
	let lastCompleteKey = $state('');

	const completeKey = $derived(
		JSON.stringify({
			squad: squadXwsJson,
			exclude: [...completeExcludeCards].sort(),
		}),
	);

	async function loadComplete() {
		completeAbort?.abort();
		const controller = new AbortController();
		completeAbort = controller;
		const requestKey = completeKey;
		completeLoading = true;
		completeError = '';
		completeApplyError = '';
		try {
			const response = await completeSquad(
				{
					partial_squad_xws: toXws(squad, catalog),
					exclude_cards: completeExcludeCards,
					max_points: 50,
					count: 3,
					include_experimental: false,
				},
				controller.signal,
			);
			if (controller.signal.aborted) return;
			completeResponse = response;
			completeResponseKey = requestKey;
		} catch (error) {
			if (isAbortError(error) || controller.signal.aborted) return;
			completeError = error instanceof Error ? error.message : 'Could not complete this squad.';
		} finally {
			if (completeAbort === controller) completeLoading = false;
		}
	}

	function toggleCompleteExclude(id: string) {
		completeExcludeCards = completeExcludeCards.includes(id)
			? completeExcludeCards.filter((value) => value !== id)
			: [...completeExcludeCards, id];
	}

	function applyCompletion(proposal: CompletionProposal) {
		if (completeResponseKey !== completeKey) return;
		completeApplyError = '';
		let normalized: SquadDocument;
		try {
			normalized = normalizeSquad(proposal.xws, catalog);
		} catch (error) {
			completeApplyError = error instanceof Error ? error.message : 'Could not import completion.';
			return;
		}
		const validation = validateSquad(normalized, catalog);
		if (!validation.legal) {
			completeApplyError = `Completion is not legal under current points: ${validation.errors[0]?.message ?? 'validation failed'}`;
			return;
		}
		const result = onApplyCompletion(normalized);
		if (result.ok) onClose();
		else completeApplyError = result.message;
	}

	$effect(() => {
		if (activeTab !== 'complete') return;
		if (squad.pilots.length === 0) {
			completeAbort?.abort();
			completeLoading = false;
			completeResponse = null;
			completeResponseKey = '';
			completeError = '';
			completeApplyError = '';
			lastCompleteKey = '';
			return;
		}
		const key = completeKey;
		if (key === lastCompleteKey) return;
		lastCompleteKey = key;
		completeResponse = null;
		completeResponseKey = '';
		void loadComplete();
	});

	$effect(() => {
		return () => {
			loadoutAbort?.abort();
			listAbort?.abort();
			completeAbort?.abort();
		};
	});

	/* ------------------------------- Helpers ------------------------------- */
	function pilotName(id: string): string {
		return catalog.pilots?.[id]?.name || id;
	}

	function shipName(ship: string, pilotId?: string): string {
		return (
			catalog.ships?.[ship]?.name ||
			(pilotId ? catalog.pilots?.[pilotId]?.ship_name : '') ||
			ship ||
			'Ship'
		);
	}

	function upgradeName(uid: string): string {
		return catalog.upgrades?.[uid]?.name || uid;
	}

	function factionName(xws: string): string {
		return catalog.factions.find((faction) => faction.xws === xws)?.name || xws;
	}

	function upgradeType(uid: string): string {
		const card = catalog.upgrades?.[uid];
		return card?.type || card?.slot_options?.[0]?.[0] || '';
	}

	function diversityClass(tag: string): string {
		if (tag === 'primary') return 'border-white/35 bg-white/[0.06] text-primary';
		if (tag === 'variant') return 'border-violet-500/35 bg-violet-500/10 text-violet-300';
		return 'border-white/20 bg-white/[0.03] text-secondary';
	}

	function upgradeRows(upgrades: Record<string, string[]> | undefined): Array<{
		key: string;
		uid: string;
		name: string;
		type: string;
		cost: number;
	}> {
		const rows: Array<{ key: string; uid: string; name: string; type: string; cost: number }> = [];
		for (const [slot, uids] of Object.entries(upgrades ?? {})) {
			(uids ?? []).forEach((uid, index) => {
				const card = catalog.upgrades?.[uid];
				rows.push({
					key: `${slot}:${index}:${uid}`,
					uid,
					name: card?.name || uid,
					type: card?.type || card?.slot_options?.[0]?.[0] || slot,
					cost: Number(card?.cost ?? 0),
				});
			});
		}
		return rows;
	}

	function proposalUpgrades(proposal: LoadoutProposal) {
		return upgradeRows(proposal.upgrades);
	}

	interface DisplayPilot {
		key: string;
		id: string;
		name: string;
		ship: string;
		shipName: string;
		upgrades: Array<{ key: string; uid: string; name: string; type: string; cost: number }>;
	}

	function displayPilots(xws: Record<string, unknown>): DisplayPilot[] {
		const raw = Array.isArray(xws?.pilots) ? (xws.pilots as unknown[]) : [];
		return raw.map((entry, index) => {
			const rec = (entry && typeof entry === 'object' ? entry : {}) as Record<string, unknown>;
			const id = String(rec.id ?? '');
			const ship = String(rec.ship ?? catalog.pilots?.[id]?.ship ?? '');
			const upgrades =
				rec.upgrades && typeof rec.upgrades === 'object' && !Array.isArray(rec.upgrades)
					? (rec.upgrades as Record<string, string[]>)
					: {};
			return {
				key: `${id}:${index}`,
				id,
				name: pilotName(id),
				ship,
				shipName: shipName(ship, id),
				upgrades: upgradeRows(upgrades),
			};
		});
	}

	function listPilots(proposal: ListProposal): DisplayPilot[] {
		return displayPilots(proposal.xws);
	}

	function proposalFaction(proposal: ListProposal): string {
		const raw = proposal.faction ?? (proposal.xws?.faction as string | undefined) ?? '';
		return String(raw || '');
	}

	function yasbLinkForXws(xws: Record<string, unknown>): { url: string; error: string } {
		try {
			const normalized = normalizeSquad(xws, catalog);
			return { url: buildYasbUrl(normalized, catalog), error: '' };
		} catch (error) {
			return { url: '', error: error instanceof Error ? error.message : String(error) };
		}
	}

	function addedPilotLabel(entry: { id: string; ship: string }): string {
		return `${pilotName(entry.id)} (${shipName(entry.ship, entry.id)})`;
	}

	function addedUpgradeLabel(entry: { pilot_id: string; slot: string; upgrade_xws: string }): string {
		return `${pilotName(entry.pilot_id)} — ${upgradeName(entry.upgrade_xws)}`;
	}
</script>

<div class="flex h-full min-h-0 flex-col bg-terminal-panel">
	<div class="shrink-0 border-b border-border-dark p-3 space-y-2">
		<div class="flex items-start justify-between gap-2">
			<div class="min-w-0">
				<p class="text-[10px] font-mono uppercase tracking-[0.16em] text-secondary/70">
					Recommender
				</p>
				<p class="text-sm font-sans font-bold text-primary">Suggestions</p>
			</div>
			<button
				type="button"
				onclick={onClose}
				class="shrink-0 inline-flex items-center justify-center w-8 h-8 rounded-md border border-border-dark text-secondary hover:text-primary hover:border-white/40"
				aria-label="Close recommender"
			>
				×
			</button>
		</div>
		<div class="flex items-center gap-1 rounded-md border border-border-dark bg-black/30 p-1">
			{#each tabs as tab (tab.id)}
				<button
					type="button"
					onclick={() => onTabChange(tab.id)}
					aria-pressed={activeTab === tab.id}
					class="flex-1 min-w-0 px-2 py-2 rounded text-[10px] font-mono transition-colors {activeTab === tab.id
						? 'bg-white text-black font-bold'
						: 'text-secondary hover:text-primary hover:bg-white/[0.05]'}"
				>
					{tab.label}
				</button>
			{/each}
		</div>
	</div>

	<div class="flex-1 min-h-0 overflow-y-auto custom-scrollbar p-3 space-y-3">
		{#if activeTab === 'loadouts'}
			{#if squad.pilots.length === 0}
				<div class="rounded-lg border border-dashed border-white/15 bg-black/20 px-3 py-8 text-center">
					<p class="text-sm font-sans font-bold text-primary">Add a pilot to get loadout suggestions</p>
					<p class="mt-1 text-[11px] font-mono text-secondary/70">
						Loadout suggestions are generated for the selected ship.
					</p>
				</div>
			{:else}
				{#if squad.pilots.length > 1}
					<label class="flex flex-col gap-1 text-[10px] font-mono uppercase tracking-wider text-secondary">
						Pilot
						<select
							value={selectedPilotIndex}
							onchange={(event) => onSelectPilot(Number((event.target as HTMLSelectElement).value))}
							class={selectClass}
						>
							{#each squad.pilots as pilot, index (pilot.id + ':' + index)}
								<option value={index}>{pilotName(pilot.id)}</option>
							{/each}
						</select>
					</label>
				{/if}
				{#if currentPilotCard?.is_standard_loadout}
					<div class="rounded-lg border border-border-dark bg-black/25 p-3 text-[11px] font-mono text-secondary">
						Standard Loadout pilots use fixed upgrades.
					</div>
				{:else if currentPilotCard}
					<div class="flex flex-wrap items-center justify-between gap-2">
						<div class="min-w-0">
							<p class="text-xs font-sans font-bold text-primary break-words">{currentPilotCard.name}</p>
							<p class="text-[10px] font-mono text-violet-300/85">
								{currentPilotCard.loadout ?? 0} LV budget
							</p>
						</div>
						<button
							type="button"
							onclick={regenerateLoadout}
							disabled={loadoutLoading}
							class="shrink-0 px-2.5 py-2 rounded-md border border-border-dark bg-white/[0.03] text-[11px] font-mono text-primary hover:bg-white/[0.08] hover:border-white/35 disabled:opacity-50 disabled:cursor-not-allowed"
						>
							Regenerate
						</button>
					</div>

					<PendingIndicator active={loadoutLoading} mode="tag" label="Loading suggestions…" />

					{#if loadoutError}
						<ErrorPanel
							title="Suggestions unavailable"
							message={loadoutError}
							onRetry={retryLoadout}
						/>
					{/if}
					{#if loadoutApplyError}
						<div class="rounded-md border border-red-500/30 bg-red-950/20 px-2.5 py-2 text-[11px] font-mono text-red-200" role="alert">
							{loadoutApplyError}
						</div>
					{/if}

					{#if !loadoutLoading && !loadoutError && loadoutResponse && loadoutResponseKey === loadoutKey && loadoutResponse.proposals.length === 0}
						<div class="rounded-lg border border-dashed border-white/15 bg-black/20 px-3 py-6 text-center text-[11px] font-mono text-secondary">
							No loadouts match the current restrictions.
						</div>
					{/if}

					{#if loadoutResponse && loadoutResponseKey === loadoutKey}
						{#each loadoutResponse.proposals as proposal (proposal.signature)}
							{@const upgrades = proposalUpgrades(proposal)}
							<div class="rounded-lg border border-border-dark bg-black/25 p-2.5 space-y-2">
								<div class="flex flex-wrap items-center gap-1.5">
									<span class="rounded border border-violet-500/35 bg-violet-500/10 px-1.5 py-0.5 text-[10px] font-mono text-violet-300">
										{proposal.loadout_spent}/{loadoutResponse.loadout_budget} LV
									</span>
									<span class="rounded border px-1.5 py-0.5 text-[10px] font-mono uppercase tracking-wider {diversityClass(proposal.diversity_tag)}">
										{proposal.diversity_tag}
									</span>
									{#if proposal.adapted_for_points}
										<span class="rounded border border-white/25 bg-white/[0.05] px-1.5 py-0.5 text-[10px] font-mono text-secondary">
											Adapted
										</span>
									{/if}
									<EvidenceBadge evidence={proposal.evidence} />
									<NeuralMetaBadge source={proposal.source} neuralMeta={proposal.neural_meta} />
								</div>

								{#if upgrades.length}
									<div class="space-y-1">
										{#each upgrades as upgrade (upgrade.key)}
											<div class="flex items-center gap-1.5 min-w-0 text-[11px] font-sans text-primary/90">
												<i
													class="xwing-miniatures-font xwing-miniatures-font-{slotFontClass(upgrade.type)} shrink-0 text-xs leading-none text-secondary/80"
													aria-hidden="true"
												></i>
												<span class="min-w-0 truncate">{upgrade.name}</span>
												<span class="ml-auto shrink-0 text-[10px] font-mono text-violet-300">{upgrade.cost} LV</span>
											</div>
										{/each}
									</div>
								{:else}
									<p class="text-[11px] font-mono text-secondary/60">No upgrades equipped.</p>
								{/if}

								<button
									type="button"
									onclick={() => applyLoadoutProposal(proposal)}
									class="w-full px-2.5 py-2 rounded-md border border-white bg-white text-black text-xs font-mono font-bold hover:bg-white/90"
								>
									Apply
								</button>
							</div>
						{/each}
					{/if}
				{/if}
			{/if}
		{:else if activeTab === 'lists'}
			<div class="space-y-2">
				<div class="grid grid-cols-2 gap-2">
					<label class="col-span-2 flex flex-col gap-1 text-[10px] font-mono uppercase tracking-wider text-secondary">
						Faction
						<select bind:value={listFaction} class={selectClass} aria-label="Ready lists faction">
							<option value="">Any faction</option>
							{#each catalog.factions as faction (faction.xws)}
								<option value={faction.xws}>{faction.name}</option>
							{/each}
						</select>
					</label>
					<label class="flex flex-col gap-1 text-[10px] font-mono uppercase tracking-wider text-secondary">
						Min points
						<input
							type="number"
							min="0"
							max="50"
							bind:value={listMinPoints}
							class={inputClass}
							aria-label="Ready lists minimum points"
						/>
					</label>
					<label class="flex flex-col gap-1 text-[10px] font-mono uppercase tracking-wider text-secondary">
						Max points
						<input
							type="number"
							min="0"
							max="50"
							bind:value={listMaxPoints}
							class={inputClass}
							aria-label="Ready lists maximum points"
						/>
					</label>
				</div>

				<div class="space-y-1">
					<FilterMultiPicker
						label="Include cards"
						selected={listIncludeCards}
						options={cardOptions}
						onToggle={(id) => toggleListCard('include', id)}
						onClear={() => (listIncludeCards = [])}
						placeholder="Search pilots or upgrades..."
					/>
					<div class="flex flex-wrap items-center gap-1">
						<span class="text-[10px] font-mono text-secondary/70">Match</span>
						<button
							type="button"
							onclick={() => (listIncludeMode = 'all')}
							aria-pressed={listIncludeMode === 'all'}
							class="px-2 py-1 rounded border text-[10px] font-mono {listIncludeMode === 'all'
								? 'border-white/50 bg-white/10 text-primary'
								: 'border-border-dark text-secondary hover:text-primary hover:border-white/35'}"
						>
							All
						</button>
						<button
							type="button"
							onclick={() => (listIncludeMode = 'any')}
							aria-pressed={listIncludeMode === 'any'}
							class="px-2 py-1 rounded border text-[10px] font-mono {listIncludeMode === 'any'
								? 'border-white/50 bg-white/10 text-primary'
								: 'border-border-dark text-secondary hover:text-primary hover:border-white/35'}"
						>
							Any
						</button>
					</div>
				</div>

				<div class="space-y-1">
					<FilterMultiPicker
						label="Exclude cards"
						selected={listExcludeCards}
						options={cardOptions}
						onToggle={(id) => toggleListCard('exclude', id)}
						onClear={() => (listExcludeCards = [])}
						placeholder="Search pilots or upgrades..."
					/>
					<div class="flex flex-wrap items-center gap-1">
						<span class="text-[10px] font-mono text-secondary/70">Exclude if</span>
						<button
							type="button"
							onclick={() => (listExcludeMode = 'any')}
							aria-pressed={listExcludeMode === 'any'}
							class="px-2 py-1 rounded border text-[10px] font-mono {listExcludeMode === 'any'
								? 'border-white/50 bg-white/10 text-primary'
								: 'border-border-dark text-secondary hover:text-primary hover:border-white/35'}"
						>
							Any
						</button>
						<button
							type="button"
							onclick={() => (listExcludeMode = 'all')}
							aria-pressed={listExcludeMode === 'all'}
							class="px-2 py-1 rounded border text-[10px] font-mono {listExcludeMode === 'all'
								? 'border-white/50 bg-white/10 text-primary'
								: 'border-border-dark text-secondary hover:text-primary hover:border-white/35'}"
						>
							All
						</button>
					</div>
				</div>

				<FilterMultiPicker
					label="Include ships"
					selected={listIncludeShips}
					options={shipOptions}
					onToggle={(id) => toggleListCard('ship', id)}
					onClear={() => (listIncludeShips = [])}
					placeholder="Search ships..."
				/>

				{#if listFilterError}
					<p class="text-[11px] font-mono text-red-300" role="alert">{listFilterError}</p>
				{/if}
			</div>

			<PendingIndicator active={listLoading} mode="tag" label="Loading ready lists…" />

			{#if listError}
				<ErrorPanel title="Ready lists unavailable" message={listError} onRetry={retryLists} />
			{/if}
			{#if listActionError}
				<div class="rounded-md border border-red-500/30 bg-red-950/20 px-2.5 py-2 text-[11px] font-mono text-red-200" role="alert">
					{listActionError}
				</div>
			{/if}

			{#if !listLoading && !listError && !listFilterError && visibleListItems.length === 0}
				<div class="rounded-lg border border-dashed border-white/15 bg-black/20 px-3 py-6 text-center text-[11px] font-mono text-secondary">
					No ready lists match these filters.
				</div>
			{/if}

			{#each visibleListItems as item (item.signature)}
				{@const pilots = listPilots(item)}
				{@const yasb = yasbLinkForXws(item.xws)}
				{@const faction = proposalFaction(item)}
				<div class="rounded-lg border border-border-dark bg-black/25 p-2.5 space-y-2">
					<div class="flex flex-wrap items-center gap-1.5">
						<FactionIcon faction={faction || 'unknown'} size="sm" className="shrink-0" />
						<span class="min-w-0 text-[11px] font-mono text-secondary truncate">{factionName(faction)}</span>
						<span class="ml-auto shrink-0 rounded border border-emerald-500/35 bg-emerald-500/15 px-1.5 py-0.5 text-[10px] font-mono font-bold text-emerald-300">
							{item.points} pts
						</span>
					</div>
					<div class="flex flex-wrap items-center gap-1.5">
						<EvidenceBadge evidence={item.evidence} />
						<NeuralMetaBadge source={item.source} neuralMeta={item.neural_meta} />
					</div>
					<div class="space-y-1">
						{#each pilots as pilot (pilot.key)}
							<div class="rounded border border-border-dark bg-terminal-panel px-2 py-1.5 min-w-0">
								<div class="flex items-baseline justify-between gap-2 min-w-0">
									<span class="min-w-0 text-[11px] font-sans font-semibold text-primary break-words">{pilot.name}</span>
									<span class="shrink-0 max-w-[45%] text-[9px] font-mono text-secondary/65 truncate">{pilot.shipName}</span>
								</div>
								{#if pilot.upgrades.length}
									<div class="mt-1 flex flex-wrap gap-1">
										{#each pilot.upgrades as upgrade (upgrade.key)}
											<span
												class="inline-flex max-w-full items-center gap-1 rounded-full border border-border-dark bg-white/[0.03] px-1.5 py-0.5 text-[9px] font-sans text-secondary"
												title={`${upgrade.name} · ${upgrade.cost} LV`}
											>
												<i
													class="xwing-miniatures-font xwing-miniatures-font-{slotFontClass(upgrade.type)} shrink-0 text-[10px] leading-none text-secondary/80"
													aria-hidden="true"
												></i>
												<span class="truncate">{upgrade.name}</span>
											</span>
										{/each}
									</div>
								{/if}
							</div>
						{/each}
					</div>
					<div class="flex flex-wrap gap-1.5">
						<button
							type="button"
							onclick={() => useReadyList(item)}
							class="flex-1 min-w-[96px] px-2.5 py-2 rounded-md border border-white bg-white text-black text-xs font-mono font-bold hover:bg-white/90"
						>
							Use list
						</button>
						{#if yasb.url}
							<a
								href={yasb.url}
								target="_blank"
								rel="noopener noreferrer"
								class="px-2.5 py-2 rounded-md border border-border-dark bg-white/[0.03] text-xs font-mono text-primary hover:bg-white/[0.08] hover:border-white/35"
							>
								Open in YASB ↗
							</a>
						{:else}
							<button
								type="button"
								disabled
								title={yasb.error}
								class="px-2.5 py-2 rounded-md border border-border-dark text-xs font-mono text-secondary/40 cursor-not-allowed"
							>
								Open in YASB ↗
							</button>
						{/if}
					</div>
				</div>
			{/each}

			{#if visibleListItems.length > 0}
				<div class="flex items-center justify-between gap-2 pt-1">
					<span class="text-[10px] font-mono text-secondary/70">
						Showing {visibleListItems.length}{#if listTotal !== null} of {listTotal}{/if}
					</span>
					{#if listHasMore}
						<button
							type="button"
							onclick={loadMoreLists}
							disabled={listLoading}
							class="px-2.5 py-2 rounded-md border border-border-dark bg-white/[0.03] text-[11px] font-mono text-primary hover:bg-white/[0.08] hover:border-white/35 disabled:opacity-50 disabled:cursor-not-allowed"
						>
							{listLoading ? 'Loading…' : 'Load more'}
						</button>
					{/if}
				</div>
			{/if}
		{:else}
			{#if squad.pilots.length === 0}
				<div class="rounded-lg border border-dashed border-white/15 bg-black/20 px-3 py-8 text-center">
					<p class="text-sm font-sans font-bold text-primary">Add a pilot to complete your list</p>
					<p class="mt-1 text-[11px] font-mono text-secondary/70">
						Completions fill the remaining points around your current ships.
					</p>
				</div>
			{:else}
				<FilterMultiPicker
					label="Exclude cards"
					selected={completeExcludeCards}
					options={cardOptions}
					onToggle={toggleCompleteExclude}
					onClear={() => (completeExcludeCards = [])}
					placeholder="Search pilots or upgrades..."
				/>

				<div class="flex flex-wrap items-center justify-between gap-2">
					<p class="text-[10px] font-mono text-secondary/70">
						{squad.pilots.length} {squad.pilots.length === 1 ? 'ship' : 'ships'} · targets 46–50 pts
					</p>
					<button
						type="button"
						onclick={loadComplete}
						disabled={completeLoading}
						class="shrink-0 px-2.5 py-2 rounded-md border border-border-dark bg-white/[0.03] text-[11px] font-mono text-primary hover:bg-white/[0.08] hover:border-white/35 disabled:opacity-50 disabled:cursor-not-allowed"
					>
						Refresh
					</button>
				</div>

				<PendingIndicator active={completeLoading} mode="tag" label="Loading completions…" />

				{#if completeError}
					<ErrorPanel title="Completions unavailable" message={completeError} onRetry={loadComplete} />
				{/if}
				{#if completeApplyError}
					<div class="rounded-md border border-red-500/30 bg-red-950/20 px-2.5 py-2 text-[11px] font-mono text-red-200" role="alert">
						{completeApplyError}
					</div>
				{/if}

				{#if !completeLoading && !completeError && completeResponse && completeResponseKey === completeKey && completeResponse.proposals.length === 0}
					<div class="rounded-lg border border-dashed border-white/15 bg-black/20 px-3 py-6 text-center text-[11px] font-mono text-secondary">
						No completions available for this partial squad.
					</div>
				{/if}

				{#if completeResponse && completeResponseKey === completeKey}
					{#each completeResponse.proposals as proposal (proposal.signature)}
						{@const pilots = displayPilots(proposal.xws)}
						{@const yasb = yasbLinkForXws(proposal.xws)}
						<div class="rounded-lg border border-border-dark bg-black/25 p-2.5 space-y-2">
							<div class="flex flex-wrap items-center gap-1.5">
								<span class="rounded border border-emerald-500/35 bg-emerald-500/15 px-1.5 py-0.5 text-[10px] font-mono font-bold text-emerald-300">
									{proposal.points} pts
								</span>
								{#if proposal.adapted_for_points}
									<span class="rounded border border-white/25 bg-white/[0.05] px-1.5 py-0.5 text-[10px] font-mono text-secondary">
										Adapted
									</span>
								{/if}
								<EvidenceBadge evidence={proposal.evidence} />
								<NeuralMetaBadge source={proposal.source} neuralMeta={proposal.neural_meta} />
							</div>

							<div class="space-y-1">
								{#each pilots as pilot (pilot.key)}
									<div class="flex items-baseline justify-between gap-2 min-w-0 rounded border border-border-dark bg-terminal-panel px-2 py-1.5">
										<span class="min-w-0 text-[11px] font-sans font-semibold text-primary break-words">{pilot.name}</span>
										<span class="shrink-0 max-w-[45%] text-[9px] font-mono text-secondary/65 truncate">{pilot.shipName}</span>
									</div>
								{/each}
							</div>

							{#if proposal.added.pilots.length || proposal.added.upgrades.length || proposal.added.obstacles_defaulted}
								<div class="rounded border border-border-dark bg-black/20 p-2 space-y-1 text-[10px] font-mono text-secondary">
									<p class="uppercase tracking-wider text-secondary/70">Added</p>
									{#if proposal.added.pilots.length}
										<p class="break-words">Pilots: {proposal.added.pilots.map(addedPilotLabel).join(', ')}</p>
									{/if}
									{#if proposal.added.upgrades.length}
										<p class="break-words">Upgrades: {proposal.added.upgrades.map(addedUpgradeLabel).join(', ')}</p>
									{/if}
									{#if proposal.added.obstacles_defaulted}
										<p>Default obstacles applied.</p>
									{/if}
								</div>
							{/if}

							<div class="flex flex-wrap gap-1.5">
								<button
									type="button"
									onclick={() => applyCompletion(proposal)}
									class="flex-1 min-w-[120px] px-2.5 py-2 rounded-md border border-white bg-white text-black text-xs font-mono font-bold hover:bg-white/90"
								>
									Apply completion
								</button>
								{#if yasb.url}
									<a
										href={yasb.url}
										target="_blank"
										rel="noopener noreferrer"
										class="px-2.5 py-2 rounded-md border border-border-dark bg-white/[0.03] text-xs font-mono text-primary hover:bg-white/[0.08] hover:border-white/35"
									>
										Open in YASB ↗
									</a>
								{:else}
									<button
										type="button"
										disabled
										title={yasb.error}
										class="px-2.5 py-2 rounded-md border border-border-dark text-xs font-mono text-secondary/40 cursor-not-allowed"
									>
										Open in YASB ↗
									</button>
								{/if}
							</div>
						</div>
					{/each}
				{/if}
			{/if}
		{/if}
	</div>
</div>
