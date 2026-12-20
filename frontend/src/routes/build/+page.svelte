<script lang="ts">
	import { invalidateAll } from '$app/navigation';
	import { untrack } from 'svelte';
	import ErrorPanel from '$lib/components/ErrorPanel.svelte';
	import ContentLoader from '$lib/components/ContentLoader.svelte';
	import FactionIcon from '$lib/components/FactionIcon.svelte';
	import Toggle from '$lib/components/Toggle.svelte';
	import BuildCatalogPanel from '$lib/components/build/BuildCatalog.svelte';
	import BuildPilotRow from '$lib/components/build/BuildPilotRow.svelte';
	import BuildUpgradePicker from '$lib/components/build/BuildUpgradePicker.svelte';
	import BuildExportModal from '$lib/components/build/BuildExportModal.svelte';
	import BuildObstacles from '$lib/components/build/BuildObstacles.svelte';
	import BuildGameText from '$lib/components/build/BuildGameText.svelte';
	import BuildRecommenderPanel from '$lib/components/build/recommender/BuildRecommenderPanel.svelte';
	import { collection } from '$lib/build/collection.svelte';
	import { validateSquad } from '$lib/build/rules';
	import { slotFontClass } from '$lib/build/slots';
	import { BUILD_FORMAT_STANDARD_XWA, SQUAD_SCHEMA } from '$lib/build/types';
	import type {
		BuildCatalog,
		BuildConfig,
		CatalogObstacle,
		PickerRequest,
		SquadDocument,
		SquadPilot,
	} from '$lib/build/types';
	import { formatSquadText, toXws } from '$lib/build/codec';
	import { buildYasbUrl, INFINITE_ARENAS_PRINTER_URL } from '$lib/build/yasb';
	import { writeClipboard } from '$lib/build/clipboard';
	import { pilotArtwork, pilotEffectText, pilotImage } from '$lib/build/cards';

	let { data }: { data: any } = $props();

	type InspectorState =
		| {
				kind: 'upgrade';
				pilotIndex: number;
				slotFilter?: string;
				replace?: { slotKey: string; uid: string; itemIndex: number };
		  }
		| { kind: 'pilot'; mode: 'add' | 'replace'; replaceIndex?: number };

	const catalog = $derived((data.catalog ?? null) as BuildCatalog | null);
	const config = $derived((data.config ?? null) as BuildConfig | null);

	function defaultObstacles(): string[] {
		return [...(data.catalog?.default_obstacles ?? [])];
	}

	function emptySquad(obstacles: string[] = defaultObstacles()): SquadDocument {
		return {
			schema: SQUAD_SCHEMA,
			format: BUILD_FORMAT_STANDARD_XWA,
			faction: '',
			name: '',
			pilots: [],
			obstacles: [...obstacles],
			vendor: { m3tacron: { version: 1 } },
		};
	}

	function cloneInitial(doc: SquadDocument | null): SquadDocument {
		if (!doc) return emptySquad();
		const obstacles = Array.isArray(doc.obstacles) ? [...doc.obstacles] : [];
		return {
			...emptySquad(obstacles),
			...doc,
			schema: SQUAD_SCHEMA,
			format: BUILD_FORMAT_STANDARD_XWA,
			obstacles,
			pilots: (doc.pilots ?? []).map((pilot) => ({
				id: pilot.id,
				ship: pilot.ship ?? '',
				upgrades: Object.fromEntries(
					Object.entries(pilot.upgrades ?? {}).map(([slot, items]) => [slot, [...items]]),
				),
			})),
		};
	}

	let squad = $state<SquadDocument>(untrack(() => cloneInitial(data.initialSquad ?? null)));
	let notice = $state(untrack(() => data.initialNotice || ''));
	let showExport = $state(false);
	let exportTab = $state<'share' | 'import'>('share');
	let showObstacles = $state(false);
	let inspector = $state<InspectorState | null>(null);
	let recommenderPanel = $state<'loadouts' | 'lists' | 'complete' | null>(null);
	let selectedPilotIndex = $state(0);
	let isDesktop = $state(true);
	let mainEl: HTMLElement | null = $state(null);

	$effect(() => {
		collection.ensureLoaded();
	});

	$effect(() => {
		if (typeof window === 'undefined') return;
		const query = window.matchMedia('(min-width: 1024px)');
		const update = () => (isDesktop = query.matches);
		update();
		query.addEventListener('change', update);
		return () => query.removeEventListener('change', update);
	});

	$effect(() => {
		const maxIndex = Math.max(0, squad.pilots.length - 1);
		if (selectedPilotIndex > maxIndex) selectedPilotIndex = maxIndex;
		if (selectedPilotIndex < 0) selectedPilotIndex = 0;
		if (inspector?.kind === 'upgrade' && inspector.pilotIndex >= squad.pilots.length) {
			inspector = null;
		}
		if (
			inspector?.kind === 'pilot' &&
			inspector.mode === 'replace' &&
			(inspector.replaceIndex ?? -1) >= squad.pilots.length
		) {
			inspector = null;
		}
	});

	const validation = $derived(catalog ? validateSquad(squad, catalog) : null);

	const budget = $derived(validation?.budget ?? catalog?.rules?.points_budget ?? 50);
	const points = $derived(validation?.points ?? 0);
	const remaining = $derived(validation?.remaining_points ?? budget - points);
	const shipCount = $derived(validation?.ship_count ?? squad.pilots.length);
	const maxShips = $derived(validation?.max_ships ?? catalog?.rules?.max_ships ?? 8);
	const requiredObstacles = $derived(catalog?.rules?.obstacles_required ?? 3);

	const selectedObstacles = $derived.by(() => {
		const map = new Map<string, CatalogObstacle>(
			(catalog?.obstacles ?? []).map((obstacle) => [obstacle.id, obstacle]),
		);
		const selected = squad.obstacles ?? [];
		return selected.map((id, index) => ({
			id,
			name: map.get(id)?.name || id,
			index,
		}));
	});
	const obstacleIssues = $derived(
		(validation?.errors ?? []).filter(
			(issue) => issue.path?.startsWith('obstacles') || issue.code.includes('obstacle'),
		),
	);
	const globalErrors = $derived(
		(validation?.errors ?? []).filter(
			(error) => error.pilot_index === null || error.pilot_index === undefined,
		),
	);
	const draftOnlyErrors = $derived.by(() => {
		if (!validation) return false;
		const hard = validation.errors.filter(
			(error) => error.code !== 'min_ships' && error.code !== 'min_points',
		);
		return !validation.legal && hard.length === 0;
	});

	const legalityLabel = $derived(
		validation?.legal ? 'LEGAL' : draftOnlyErrors ? 'INCOMPLETE' : 'INVALID',
	);
	const legalityClass = $derived(
		validation?.legal
			? 'bg-emerald-500/15 text-emerald-300 border-emerald-500/40'
			: draftOnlyErrors
				? 'bg-white/5 text-secondary border-white/25'
				: 'bg-red-500/10 text-red-300 border-red-500/35',
	);

	const selectedPilotCard = $derived.by(() => {
		const pilot = squad.pilots[selectedPilotIndex];
		return pilot && catalog ? catalog.pilots?.[pilot.id] ?? null : null;
	});
	const activeSlotFilter = $derived(
		inspector?.kind === 'upgrade' && inspector.pilotIndex === selectedPilotIndex
			? inspector.slotFilter ?? ''
			: '',
	);

	const yasb = $derived.by(() => {
		if (!catalog) return { url: '', error: '' };
		try {
			return { url: buildYasbUrl(squad, catalog), error: '' };
		} catch (error) {
			return { url: '', error: error instanceof Error ? error.message : String(error) };
		}
	});
	const xwsJson = $derived(catalog ? JSON.stringify(toXws(squad, catalog), null, 2) : '');
	const readableText = $derived(
		catalog && validation ? formatSquadText(squad, catalog, validation) : '',
	);

	function openExport(tab: 'share' | 'import') {
		exportTab = tab;
		showExport = true;
		recommenderPanel = null;
	}

	function scrollMainTop() {
		if (typeof requestAnimationFrame === 'undefined') return;
		requestAnimationFrame(() => mainEl?.scrollTo({ top: 0 }));
	}

	function scrollPilotIntoView(index: number) {
		if (typeof requestAnimationFrame === 'undefined') return;
		requestAnimationFrame(() => {
			const target = mainEl?.querySelector<HTMLElement>(`[data-pilot-index="${index}"]`);
			target?.scrollIntoView({ block: 'nearest' });
		});
	}

	function openAddPilot() {
		recommenderPanel = null;
		inspector = { kind: 'pilot', mode: 'add' };
	}

	function openSwapPilot(index: number) {
		recommenderPanel = null;
		selectedPilotIndex = index;
		inspector = { kind: 'pilot', mode: 'replace', replaceIndex: index };
	}

	function openUpgradePicker(request: PickerRequest) {
		recommenderPanel = null;
		selectedPilotIndex = request.pilotIndex;
		inspector = {
			kind: 'upgrade',
			pilotIndex: request.pilotIndex,
			slotFilter: request.slotFilter,
			replace: request.replace,
		};
	}

	function openRecommender(tab: 'loadouts' | 'lists' | 'complete', pilotIndex?: number) {
		if (pilotIndex !== undefined) selectedPilotIndex = pilotIndex;
		inspector = null;
		recommenderPanel = tab;
	}

	function selectPilot(index: number) {
		selectedPilotIndex = index;
		inspector = null;
	}

	function addPilot(pilotId: string) {
		if (!catalog) return;
		const card = catalog.pilots?.[pilotId];
		if (!card) return;
		if (squad.faction && card.faction !== squad.faction) return;
		const newIndex = squad.pilots.length;
		squad = {
			...squad,
			faction: squad.faction || card.faction,
			pilots: [...squad.pilots, { id: card.id, ship: card.ship, upgrades: {} }],
		};
		selectedPilotIndex = newIndex;
		inspector = null;
		scrollPilotIntoView(newIndex);
	}

	function handlePilotPickerSelect(pilotId: string) {
		if (!catalog || inspector?.kind !== 'pilot') return;
		const card = catalog.pilots?.[pilotId];
		if (!card) return;
		if (inspector.mode === 'replace' && inspector.replaceIndex !== undefined) {
			const index = inspector.replaceIndex;
			squad = {
				...squad,
				pilots: squad.pilots.map((pilot, idx) =>
					idx === index ? { id: card.id, ship: card.ship, upgrades: {} } : pilot,
				),
			};
			selectedPilotIndex = index;
		} else {
			if (squad.faction && card.faction !== squad.faction) return;
			const newIndex = squad.pilots.length;
			squad = {
				...squad,
				faction: squad.faction || card.faction,
				pilots: [...squad.pilots, { id: card.id, ship: card.ship, upgrades: {} }],
			};
			selectedPilotIndex = newIndex;
			scrollPilotIntoView(newIndex);
		}
		inspector = null;
		notice = '';
	}

	function removePilot(index: number) {
		const nextPilots = squad.pilots.filter((_, idx) => idx !== index);
		squad = { ...squad, pilots: nextPilots };
		if (
			inspector &&
			(inspector.kind === 'pilot'
				? inspector.replaceIndex === index
				: inspector.pilotIndex === index)
		) {
			inspector = null;
		} else if (inspector?.kind === 'upgrade' && inspector.pilotIndex > index) {
			inspector = { ...inspector, pilotIndex: inspector.pilotIndex - 1 };
		}
		if (selectedPilotIndex === index) {
			selectedPilotIndex = Math.max(0, Math.min(index, nextPilots.length - 1));
		} else if (selectedPilotIndex > index) {
			selectedPilotIndex--;
		}
	}

	function removeUpgrade(pilotIndex: number, slotKey: string, itemIndex: number) {
		const pilots = squad.pilots.map((pilot, idx) => {
			if (idx !== pilotIndex) return pilot;
			const upgrades: Record<string, string[]> = {};
			for (const [key, items] of Object.entries(pilot.upgrades ?? {})) {
				upgrades[key] = [...items];
			}
			const next = (upgrades[slotKey] ?? []).filter((_, i) => i !== itemIndex);
			if (next.length) upgrades[slotKey] = next;
			else delete upgrades[slotKey];
			return { ...pilot, upgrades };
		});
		squad = { ...squad, pilots };
		if (
			inspector?.kind === 'upgrade' &&
			inspector.pilotIndex === pilotIndex &&
			inspector.replace?.slotKey === slotKey &&
			inspector.replace?.itemIndex === itemIndex
		) {
			inspector = null;
		}
	}

	function handleSelectUpgrade(
		pilotIndex: number,
		replace: PickerRequest['replace'] | null,
		cardId: string,
		slotKey: string,
	) {
		if (!catalog) return;
		const pilots = squad.pilots.map((pilot, idx) => {
			if (idx !== pilotIndex) return pilot;
			const upgrades: Record<string, string[]> = {};
			for (const [key, items] of Object.entries(pilot.upgrades ?? {})) {
				upgrades[key] = [...items];
			}
			if (replace) {
				const next = (upgrades[replace.slotKey] ?? []).filter(
					(_, i) => i !== replace.itemIndex,
				);
				if (next.length) upgrades[replace.slotKey] = next;
				else delete upgrades[replace.slotKey];
			}
			upgrades[slotKey] = [...(upgrades[slotKey] ?? []), cardId];
			return { ...pilot, upgrades };
		});
		squad = { ...squad, pilots };
		selectedPilotIndex = pilotIndex;
		inspector = null;
	}

	function handleRemoveFromPicker() {
		if (inspector?.kind !== 'upgrade' || !inspector.replace) return;
		const { pilotIndex, replace } = inspector;
		removeUpgrade(pilotIndex, replace.slotKey, replace.itemIndex);
		inspector = null;
	}

	function handleInspectorSelect(cardId: string, slotKey: string) {
		if (inspector?.kind !== 'upgrade') return;
		handleSelectUpgrade(inspector.pilotIndex, inspector.replace ?? null, cardId, slotKey);
	}

	function handleSuggestLoadout(index: number) {
		if (!catalog) return;
		selectedPilotIndex = index;
		inspector = null;
		recommenderPanel = 'loadouts';
	}

	function applyLoadoutProposal(
		pilotIndex: number,
		upgrades: Record<string, string[]>,
		successMessage?: string,
	): { ok: boolean; message: string } {
		if (!catalog) return { ok: false, message: 'Catalog is unavailable.' };
		const pilot = squad.pilots[pilotIndex];
		if (!pilot) return { ok: false, message: 'Select a ship first.' };
		const pilotCard = catalog.pilots?.[pilot.id];
		if (!pilotCard) return { ok: false, message: 'Unknown pilot.' };
		const clonedUpgrades = Object.fromEntries(
			Object.entries(upgrades ?? {}).map(([slot, items]) => [slot, [...items]]),
		);
		const trial: SquadDocument = {
			...squad,
			pilots: squad.pilots.map((entry, idx) =>
				idx === pilotIndex ? { ...entry, upgrades: clonedUpgrades } : entry,
			),
		};
		const errorKey = (issue: { code: string; path?: string; pilot_index?: number | null; card_id?: string | null }) =>
			`${issue.code}|${issue.path ?? ''}|${issue.pilot_index ?? ''}|${issue.card_id ?? ''}`;
		const baselineKeys = new Set(validateSquad(squad, catalog).errors.map(errorKey));
		const trialValidation = validateSquad(trial, catalog);
		const pilotErrors = trialValidation.pilots?.[pilotIndex]?.errors ?? [];
		if (pilotErrors.length > 0) {
			return { ok: false, message: `Could not apply loadout: ${pilotErrors[0].message}` };
		}
		const newError = trialValidation.errors.find((issue) => !baselineKeys.has(errorKey(issue)));
		if (newError) {
			return { ok: false, message: `Could not apply loadout: ${newError.message}` };
		}
		squad = trial;
		selectedPilotIndex = pilotIndex;
		inspector = null;
		notice = successMessage || `Applied loadout to ${pilotCard.name}.`;
		return { ok: true, message: notice };
	}

	function useReadyList(doc: SquadDocument): { ok: boolean; message: string } {
		if (!catalog) return { ok: false, message: 'Catalog is unavailable.' };
		const validation = validateSquad(doc, catalog);
		if (!validation.legal) {
			return {
				ok: false,
				message: `This list is not legal under current points: ${validation.errors[0]?.message ?? 'validation failed'}`,
			};
		}
		squad = cloneInitial(doc);
		inspector = null;
		selectedPilotIndex = 0;
		recommenderPanel = null;
		notice = 'Loaded ready list.';
		scrollMainTop();
		return { ok: true, message: notice };
	}

	function applyCompletion(doc: SquadDocument): { ok: boolean; message: string } {
		if (!catalog) return { ok: false, message: 'Catalog is unavailable.' };
		const validation = validateSquad(doc, catalog);
		if (!validation.legal) {
			return {
				ok: false,
				message: `Completion is not legal under current points: ${validation.errors[0]?.message ?? 'validation failed'}`,
			};
		}
		squad = cloneInitial(doc);
		inspector = null;
		selectedPilotIndex = 0;
		recommenderPanel = null;
		notice = 'Applied completion to the squad.';
		scrollMainTop();
		return { ok: true, message: notice };
	}

	function changeFaction(event: Event) {
		const select = event.target as HTMLSelectElement;
		const next = select.value;
		if (next === squad.faction) return;
		if (squad.pilots.length > 0) {
			const confirmed =
				typeof window !== 'undefined'
					? window.confirm('Changing faction clears the current roster. Continue?')
					: false;
			if (!confirmed) {
				select.value = squad.faction;
				return;
			}
		}
		squad = { ...squad, faction: next, pilots: [] };
		inspector = null;
		recommenderPanel = null;
		selectedPilotIndex = 0;
		scrollMainTop();
	}

	function clearRoster() {
		if (squad.pilots.length === 0) return;
		const confirmed =
			typeof window !== 'undefined'
				? window.confirm('Remove all pilots from this squad?')
				: false;
		if (!confirmed) return;
		squad = { ...squad, pilots: [] };
		inspector = null;
		recommenderPanel = null;
		selectedPilotIndex = 0;
		scrollMainTop();
	}

	function toggleObstacle(obstacleId: string) {
		const current = squad.obstacles ?? [];
		const required = catalog?.rules?.obstacles_required ?? 3;
		if (current.includes(obstacleId)) {
			squad = { ...squad, obstacles: current.filter((id) => id !== obstacleId) };
		} else if (current.length < required) {
			squad = { ...squad, obstacles: [...current, obstacleId] };
		}
	}

	function resetObstacles() {
		squad = { ...squad, obstacles: defaultObstacles() };
	}

	function handleImport(doc: SquadDocument) {
		squad = cloneInitial(doc);
		inspector = null;
		recommenderPanel = null;
		selectedPilotIndex = 0;
		notice = '';
		scrollMainTop();
	}

	async function copyReadableText() {
		const ok = await writeClipboard(readableText);
		notice = ok ? 'Copied readable squad text.' : 'Could not copy readable squad text.';
	}

	function openInfiniteArenas() {
		void writeClipboard(xwsJson).then((ok) => {
			notice = ok
				? 'XWS copied (including obstacles). On Infinite Arenas, click Import Squad and enable Include Summary Card → Include Obstacles.'
				: 'Could not copy XWS automatically. Copy XWS from Share / Export, then click Import Squad on Infinite Arenas.';
		});
	}

	function factionLabel(xws: string): string {
		return catalog?.factions.find((f) => f.xws === xws)?.name ?? xws;
	}

	interface StripPill {
		key: string;
		type: string;
		name: string;
		cost: number | null;
		fixed: boolean;
	}

	function pilotStripPills(pilot: SquadPilot): StripPill[] {
		const pills: StripPill[] = [];
		for (const [slotKey, items] of Object.entries(pilot.upgrades ?? {})) {
			(items ?? []).forEach((uid, itemIndex) => {
				const card = catalog?.upgrades?.[uid];
				if (!card) return;
				pills.push({
					key: `${slotKey}:${itemIndex}:${uid}`,
					type: card.type || card.slot_options?.[0]?.[0] || slotKey,
					name: card.name || uid,
					cost: Number(card.cost ?? 0),
					fixed: false,
				});
			});
		}
		const pilotCard = catalog?.pilots?.[pilot.id];
		if (pilotCard?.is_standard_loadout) {
			for (const uid of pilotCard.standard_loadout ?? []) {
				const card = catalog?.upgrades?.[uid];
				if (!card) continue;
				pills.push({
					key: `fixed:${uid}`,
					type: card.type || card.slot_options?.[0]?.[0] || '',
					name: card.name || uid,
					cost: null,
					fixed: true,
				});
			}
		}
		return pills;
	}

	const inspectorUpgradeKey = $derived.by(() => {
		if (inspector?.kind !== 'upgrade') return '';
		return `${inspector.pilotIndex}:${inspector.slotFilter ?? ''}:${inspector.replace?.slotKey ?? ''}:${inspector.replace?.itemIndex ?? ''}:${inspector.replace?.uid ?? ''}`;
	});
	const inspectorPilotKey = $derived.by(() => {
		if (inspector?.kind !== 'pilot') return '';
		return `${inspector.mode}:${inspector.replaceIndex ?? 'add'}`;
	});
</script>

<svelte:head>
	<title>Build — M3tacron XWA Standard Squad Builder</title>
</svelte:head>

{#if data.error || !catalog}
	<div class="min-h-screen bg-terminal-bg px-4 py-10 max-w-2xl mx-auto space-y-4">
		<div class="space-y-1">
			<h1 class="text-2xl font-mono font-bold uppercase tracking-tighter text-primary">Build</h1>
			<p class="text-xs font-mono text-secondary">XWA Standard squad builder</p>
		</div>
		{#if data.error}
			<ErrorPanel
				title="Builder unavailable"
				message={data.error}
				onRetry={() => invalidateAll()}
			/>
		{:else}
			<ContentLoader label="Loading Standard catalog" />
		{/if}
	</div>
{:else}
	<div class="h-full min-h-0 flex flex-col overflow-hidden bg-terminal-bg text-primary">
		<!-- Compact tabletop header -->
		<header class="shrink-0 border-b border-border-dark bg-terminal-bg/95">
			<div class="max-w-[1500px] mx-auto px-3 sm:px-4 py-2.5 space-y-2">
				<div class="flex items-start justify-between gap-3">
					<div class="min-w-0 flex-1">
						<div class="text-[10px] font-mono uppercase tracking-[0.18em] text-secondary/55">
							Build <span class="text-secondary/25">/</span> {config?.format_info?.label ?? 'XWA · Standard 50P'}
						</div>
						<div class="mt-0.5 flex items-center gap-2 min-w-0">
							<input
								type="text"
								value={squad.name}
								oninput={(e) => (squad = { ...squad, name: (e.target as HTMLInputElement).value })}
								placeholder="Untitled squad"
								class="min-w-0 flex-1 max-w-xl bg-transparent border-b border-transparent focus:border-white/35 focus:outline-none px-0 py-0.5 text-xl sm:text-2xl font-sans font-bold text-primary placeholder:text-secondary/35"
								aria-label="Squad name"
							/>
						</div>
					</div>
					<div class="hidden sm:flex items-center gap-1.5 shrink-0 pt-0.5">
						<button
							type="button"
							onclick={() => openRecommender('lists')}
							class="px-2.5 py-1.5 rounded-md border border-border-dark bg-white/[0.03] text-[11px] font-mono text-primary hover:bg-white/[0.08] hover:border-white/35 transition-colors"
						>
							Ready lists
						</button>
						<button
							type="button"
							onclick={() => openRecommender('complete')}
							class="px-2.5 py-1.5 rounded-md border border-border-dark bg-white/[0.03] text-[11px] font-mono text-primary hover:bg-white/[0.08] hover:border-white/35 transition-colors"
						>
							Complete
						</button>
						<button
							type="button"
							onclick={() => openExport('import')}
							class="px-2.5 py-1.5 rounded-md border border-border-dark bg-white/[0.03] text-[11px] font-mono text-primary hover:bg-white/[0.08] hover:border-white/35 transition-colors"
						>
							Import
						</button>
						<button
							type="button"
							onclick={() => openExport('share')}
							class="px-2.5 py-1.5 rounded-md border border-border-dark bg-white/[0.03] text-[11px] font-mono text-primary hover:bg-white/[0.08] hover:border-white/35 transition-colors"
						>
							Share
						</button>
						<button
							type="button"
							onclick={() => openExport('share')}
							class="px-2.5 py-1.5 rounded-md border border-white bg-white text-black text-[11px] font-mono font-bold hover:bg-white/90 transition-colors"
						>
							Export
						</button>
					</div>
				</div>

				<div class="flex flex-wrap items-center justify-between gap-2">
					<div class="flex flex-wrap items-center gap-1.5 min-w-0">
						<span class="inline-flex items-center rounded-full border border-white/25 bg-white/5 px-2 py-0.5 text-[10px] font-mono uppercase tracking-wider text-secondary">
							{config?.format_info?.label ?? 'XWA Standard 50P'}
						</span>
						<label class="inline-flex items-center gap-1.5 rounded-full border border-border-dark bg-white/[0.03] pl-2 pr-1 py-0.5 text-[10px] font-mono text-secondary">
							{#if squad.faction}
								<FactionIcon faction={squad.faction} size="xs" />
							{/if}
							<select
								value={squad.faction}
								onchange={changeFaction}
								class="bg-transparent border-0 py-0 pr-1 text-[10px] font-mono text-primary focus:outline-none max-w-[128px]"
								aria-label="Squad faction"
							>
								<option value="">Select faction</option>
								{#each catalog.factions as faction (faction.xws)}
									<option value={faction.xws}>{faction.name}</option>
								{/each}
							</select>
						</label>
						<span class="inline-flex items-center rounded-full border border-border-dark px-2 py-0.5 text-[10px] font-mono text-secondary">
							{shipCount} ships
						</span>
						<span class="inline-flex items-center rounded-full border border-border-dark px-2 py-0.5 text-[10px] font-mono text-secondary">
							{selectedObstacles.length}/{requiredObstacles} obstacles
						</span>
						<label class="inline-flex items-center gap-1.5 px-1 py-0.5 text-[10px] font-mono text-secondary select-none cursor-pointer">
							<Toggle
								checked={collection.ownedOnly}
								onchange={(e) => collection.setOwnedOnly((e.target as HTMLInputElement).checked)}
								ariaLabel="Owned only"
								size="xs"
							/>
							<span>Owned only</span>
						</label>
					</div>

					<div class="flex items-center gap-2">
						<div class="text-right">
							<p class="text-[9px] font-mono uppercase tracking-[0.16em] text-secondary/55 leading-none">Squad points</p>
							<p class="mt-0.5 font-mono font-bold text-xl leading-none {points > budget ? 'text-red-300' : 'text-emerald-400'}">
								{points}<span class="{points > budget ? 'text-red-300/60' : 'text-emerald-400/60'} text-xs font-normal">/{budget}</span>
							</p>
						</div>
						<span class="px-2 py-0.5 rounded-full border text-[10px] font-mono font-bold tracking-wider {legalityClass}">
							{legalityLabel}
						</span>
					</div>
				</div>
			</div>
		</header>

		{#if notice}
			<div class="shrink-0 max-w-[1500px] w-full mx-auto px-3 sm:px-4 pt-2.5">
				<div class="flex items-start justify-between gap-3 rounded-lg border border-white/20 bg-white/[0.04] px-3 py-2 text-[11px] font-mono text-secondary" role="status">
					<span class="break-words">{notice}</span>
					<button
						type="button"
						onclick={() => (notice = '')}
						class="shrink-0 text-secondary/60 hover:text-primary"
						aria-label="Dismiss notice"
					>
						×
					</button>
				</div>
			</div>
		{/if}

		<div class="flex-1 min-h-0 overflow-hidden">
			<div class="h-full w-full max-w-[1500px] mx-auto px-3 sm:px-4 py-3">
				<div class="grid h-full min-h-0 gap-3 lg:grid-cols-[minmax(0,1fr)_320px] xl:grid-cols-[minmax(0,1fr)_360px] items-stretch">
					<!-- Tabletop column -->
					<main bind:this={mainEl} class="min-w-0 min-h-0 overflow-y-auto custom-scrollbar pb-24 lg:pb-2 pr-0.5 space-y-2.5">
					{#if squad.pilots.length > 0}
						<!-- Mobile pilot picker strip: real card images only; unselected pilots show equipped upgrade capsules -->
						<div
							class="lg:hidden flex items-start gap-2 overflow-x-auto custom-scrollbar pb-1"
							aria-label="Squad pilot cards"
						>
							{#each squad.pilots as pilot, index (pilot.id + ':' + index)}
								{@const card = catalog.pilots?.[pilot.id]}
								{#if card}
									{@const pills = index === selectedPilotIndex ? [] : pilotStripPills(pilot)}
									<div class="w-[128px] shrink-0 space-y-1.5" role="listitem">
										<button
											type="button"
											onclick={() => selectPilot(index)}
											aria-label={`Select ${card.name} card`}
											aria-pressed={index === selectedPilotIndex}
											class="block w-full rounded-md border p-1 transition-colors {index === selectedPilotIndex
												? 'border-primary/70 bg-white/[0.06] shadow-[0_0_0_1px_rgba(255,255,255,0.14)]'
												: 'border-border-dark bg-terminal-panel hover:border-primary/40'}"
										>
											{#if pilotImage(card)}
												<img
													src={pilotImage(card)}
													alt=""
													class="w-full aspect-[503/700] object-cover rounded border border-border-dark display-block"
													loading="lazy"
												/>
											{:else}
												<div class="w-full aspect-[503/700] rounded border border-border-dark bg-black flex items-center justify-center">
													<FactionIcon faction={card.faction} size="sm" />
												</div>
											{/if}
										</button>
										{#if pills.length}
											<div class="flex flex-wrap gap-1">
												{#each pills as pill (pill.key)}
													<span
														class="inline-flex max-w-full items-center gap-1 rounded-full border border-border-dark bg-white/[0.03] px-1.5 py-0.5 text-[8px] font-sans text-secondary"
														title={`${pill.name}${pill.fixed ? ' (fixed)' : ` ${pill.cost} LV`}`}
													>
														<i
															class="xwing-miniatures-font xwing-miniatures-font-{slotFontClass(pill.type)} shrink-0 text-[10px] leading-none text-secondary/80"
															aria-hidden="true"
														></i>
														<span class="truncate">{pill.name}</span>
														<b class="shrink-0 font-mono font-semibold text-violet-300">
															{pill.fixed ? 'fixed' : pill.cost}
														</b>
													</span>
												{/each}
											</div>
										{/if}
									</div>
								{/if}
							{/each}
						</div>
					{/if}

					<div class="flex flex-wrap items-center justify-between gap-2 px-0.5">
						<div class="min-w-0">
							<p class="text-[10px] font-mono uppercase tracking-[0.16em] text-secondary/70">
								On the table · {shipCount} {shipCount === 1 ? 'ship' : 'ships'}
							</p>
							<p class="text-[10px] font-mono text-secondary/40 hidden sm:block">
								Select a ship to open its cards · click a slot to browse upgrades
							</p>
						</div>
						<div class="flex items-center gap-1.5">
							{#if squad.pilots.length > 0}
								<button
									type="button"
									onclick={clearRoster}
									class="px-2 py-1 rounded border border-border-dark text-[10px] font-mono text-secondary hover:text-red-300 hover:border-red-500/40 transition-colors"
								>
									Clear
								</button>
							{/if}
							<button
								type="button"
								onclick={openAddPilot}
								class="px-2.5 py-1.5 rounded-md border border-white/45 bg-white/5 text-[11px] font-mono font-bold text-primary hover:bg-white/10 transition-colors"
							>
								+ Add ship
							</button>
						</div>
					</div>

					{#if globalErrors.length > 0}
						<div class="rounded-lg border border-red-500/25 bg-red-950/15 px-3 py-2.5" role="alert">
							<p class="text-[10px] font-mono uppercase tracking-widest text-red-300/80 mb-1">Legality</p>
							<ul class="space-y-1">
								{#each globalErrors as error, i (error.code + ':' + error.path + ':' + i)}
									<li class="text-xs font-mono text-red-200 leading-snug">• {error.message}</li>
								{/each}
							</ul>
						</div>
					{/if}

					{#if squad.pilots.length === 0}
						<div class="rounded-lg border border-dashed border-white/15 bg-terminal-panel/40 px-4 py-10 text-center space-y-3">
							<div class="mx-auto w-11 h-11 rounded-full border border-white/15 bg-black/50 flex items-center justify-center">
								<svg xmlns="http://www.w3.org/2000/svg" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" class="text-secondary" aria-hidden="true">
									<path d="M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20z"></path>
									<path d="M12 6v12M6 12h12"></path>
								</svg>
							</div>
							<div>
								<h3 class="text-base font-sans font-bold text-primary">Start your squad</h3>
								<p class="mt-1 text-xs font-mono text-secondary/70 max-w-md mx-auto leading-relaxed">
									{#if squad.faction}
										Pick a pilot from the {factionLabel(squad.faction)} catalog to begin.
									{:else}
										Browse Standard-legal pilots, add ships, then fill their slot cards within each pilot's loadout.
									{/if}
								</p>
							</div>
							<button
								type="button"
								onclick={openAddPilot}
								class="px-4 py-2 rounded-md border border-white bg-white text-black text-xs font-mono font-bold hover:bg-white/90"
							>
								Browse pilots
							</button>
						</div>
					{:else}
						<div class="space-y-2">
							{#each squad.pilots as pilot, index (pilot.id + ':' + index)}
								{@const pilotCard = catalog.pilots?.[pilot.id]}
								{#if pilotCard}
									{#if index === selectedPilotIndex}
										<div data-pilot-index={index}>
											<BuildPilotRow
												{catalog}
												{pilot}
												{pilotCard}
												validation={validation?.pilots?.[index]}
												{index}
												expanded={true}
												activeSlotFilter={activeSlotFilter}
												onSelectPilot={selectPilot}
												onRemovePilot={removePilot}
												onSwapPilot={openSwapPilot}
												onOpenPicker={openUpgradePicker}
												onSuggestLoadout={handleSuggestLoadout}
											/>
										</div>
									{:else}
										<!-- Headless desktop roster: collapsed rows only on lg+ so mobile never duplicates pilots -->
										<div data-pilot-index={index} class="hidden lg:block">
											<BuildPilotRow
												{catalog}
												{pilot}
												{pilotCard}
												validation={validation?.pilots?.[index]}
												{index}
												expanded={false}
												activeSlotFilter=""
												onSelectPilot={selectPilot}
												onRemovePilot={removePilot}
												onSwapPilot={openSwapPilot}
												onOpenPicker={openUpgradePicker}
												onSuggestLoadout={handleSuggestLoadout}
											/>
										</div>
									{/if}
								{:else}
									<div class="rounded-lg border border-red-500/30 bg-red-950/20 p-3 text-xs font-mono text-red-200">
										Unknown pilot: {pilot.id}
										<button type="button" onclick={() => removePilot(index)} class="ml-2 underline">Remove</button>
									</div>
								{/if}
							{/each}
						</div>
					{/if}

					<!-- Compact obstacles bar -->
					<div class="rounded-lg border border-border-dark bg-terminal-panel/40 px-2.5 py-2 space-y-1.5">
						<div class="flex flex-wrap items-center gap-1.5">
							<span class="text-[10px] font-mono uppercase tracking-[0.16em] text-secondary/70">
								Obstacles
							</span>
							<span
								class="inline-flex items-center rounded border px-1.5 py-0.5 text-[9px] font-mono font-bold {selectedObstacles.length === requiredObstacles && obstacleIssues.length === 0
									? 'border-emerald-500/35 bg-emerald-500/10 text-emerald-300'
									: obstacleIssues.length > 0
										? 'border-red-500/35 bg-red-950/20 text-red-300'
										: 'border-white/25 bg-white/5 text-secondary'}"
							>
								{selectedObstacles.length}/{requiredObstacles}
							</span>
							{#each selectedObstacles as obstacle (obstacle.id + ':' + obstacle.index)}
								<span class="inline-flex items-center rounded-full border border-white/15 bg-white/[0.03] px-2 py-0.5 text-[10px] font-mono text-secondary break-words">
									{obstacle.name}
								</span>
							{/each}
							<button
								type="button"
								onclick={() => (showObstacles = true)}
								class="ml-auto px-2 py-1 rounded border border-border-dark text-[10px] font-mono text-secondary hover:text-primary hover:border-white/35 transition-colors"
							>
								Edit
							</button>
						</div>
					</div>
				</main>

				<!-- Desktop inspector / card picker -->
				<aside class="hidden lg:flex flex-col min-h-0 h-full rounded-lg border border-border-dark bg-terminal-panel/60 overflow-hidden">
					{#if isDesktop}
						{#if recommenderPanel && catalog}
							<BuildRecommenderPanel
								{catalog}
								{squad}
								{selectedPilotIndex}
								activeTab={recommenderPanel}
								onTabChange={(tab) => (recommenderPanel = tab)}
								onSelectPilot={(index) => {
									selectedPilotIndex = index;
									inspector = null;
									scrollPilotIntoView(index);
								}}
								onApplyLoadout={applyLoadoutProposal}
								onUseList={useReadyList}
								onApplyCompletion={applyCompletion}
								onClose={() => (recommenderPanel = null)}
							/>
						{:else if inspector?.kind === 'upgrade' && catalog && validation}
							{@const pilot = squad.pilots[inspector.pilotIndex]}
							{@const pilotCard = pilot ? catalog.pilots?.[pilot.id] : null}
							{#if pilot && pilotCard}
								{#key inspectorUpgradeKey}
									<BuildUpgradePicker
										{catalog}
										{squad}
										{pilot}
										{pilotCard}
										slotFilter={inspector.slotFilter ?? ''}
										replace={inspector.replace ?? null}
										onSelect={(card, slotKey) => handleInspectorSelect(card.id, slotKey)}
										onRemove={handleRemoveFromPicker}
										onClose={() => (inspector = null)}
									/>
								{/key}
							{/if}
						{:else if inspector?.kind === 'pilot' && catalog}
							{#key inspectorPilotKey}
								<BuildCatalogPanel
									{catalog}
									{squad}
									mode={inspector.mode}
									replaceIndex={inspector.replaceIndex ?? null}
									onSelect={handlePilotPickerSelect}
									onClose={() => (inspector = null)}
								/>
							{/key}
						{:else if selectedPilotCard}
							<div class="flex h-full min-h-0 flex-col">
								<div class="shrink-0 border-b border-border-dark p-3 flex items-start justify-between gap-2">
									<div class="min-w-0">
										<p class="text-[10px] font-mono uppercase tracking-[0.16em] text-secondary/70">
											Ship inspector
										</p>
										<p class="mt-0.5 text-sm font-sans font-bold text-primary truncate">
											{selectedPilotCard.name}
										</p>
									</div>
									<FactionIcon faction={selectedPilotCard.faction} size="sm" className="shrink-0 mt-0.5" />
								</div>
								<div class="flex-1 min-h-0 overflow-y-auto custom-scrollbar p-3 space-y-3">
									<div class="rounded-lg border border-white/12 bg-black overflow-hidden">
										{#if pilotArtwork(selectedPilotCard)}
											<img
												src={pilotArtwork(selectedPilotCard)}
												alt="{selectedPilotCard.name} artwork"
												class="w-full aspect-[738/310] object-cover display-block border-b border-white/10"
												loading="lazy"
											/>
										{:else if pilotImage(selectedPilotCard)}
											<img
												src={pilotImage(selectedPilotCard)}
												alt={selectedPilotCard.name}
												class="w-full aspect-[503/700] object-contain display-block bg-black border-b border-white/10"
												loading="lazy"
											/>
										{/if}
										<div class="p-3 space-y-2">
											<div class="flex items-start justify-between gap-2">
												<div class="min-w-0">
													<p class="text-[10px] font-mono text-secondary/65 break-words">
														{selectedPilotCard.ship_name || selectedPilotCard.ship} · I{selectedPilotCard.initiative ?? 0}
													</p>
												</div>
												<span class="shrink-0 rounded border border-emerald-500/35 bg-emerald-500/15 px-1.5 py-0.5 text-[10px] font-mono font-bold text-emerald-300">
													{selectedPilotCard.cost} pts
												</span>
											</div>
											{#if pilotEffectText(selectedPilotCard)}
												<BuildGameText
													text={pilotEffectText(selectedPilotCard)}
													className="block text-xs leading-relaxed text-primary/90"
												/>
											{/if}
											{#if selectedPilotCard.ship_ability?.text}
												<div class="rounded border border-border-dark bg-white/[0.02] px-2 py-1.5">
													<p class="text-[10px] font-mono uppercase tracking-wider text-secondary/60">
														{selectedPilotCard.ship_ability.name || 'Ship ability'}
													</p>
													<BuildGameText
														text={selectedPilotCard.ship_ability.text}
														className="mt-0.5 block text-[11px] leading-relaxed text-secondary"
													/>
												</div>
											{/if}
										</div>
									</div>
									<div class="rounded-lg border border-border-dark bg-black/30 p-3 space-y-1">
										<p class="text-[11px] font-mono text-secondary/70 leading-relaxed">
											Select an empty slot on the table to browse upgrades. Click a filled card to swap or remove it.
										</p>
										{#if !selectedPilotCard.is_standard_loadout}
											<button
												type="button"
												onclick={() => openUpgradePicker({ pilotIndex: selectedPilotIndex })}
												class="mt-2 px-2.5 py-1.5 rounded border border-white/35 bg-white/5 text-[11px] font-mono text-primary hover:bg-white/10"
											>
												Browse all upgrades
											</button>
										{/if}
									</div>
								</div>
							</div>
						{:else}
							<div class="h-full flex items-center justify-center p-6 text-center">
								<div class="space-y-2">
									<p class="text-sm font-sans font-bold text-primary">Card inspector</p>
									<p class="text-xs font-mono text-secondary/60 leading-relaxed">
										Add a ship to inspect its pilot card, artwork, and upgrades here.
									</p>
								</div>
							</div>
						{/if}
					{/if}
				</aside>
				</div>
			</div>
		</div>

		<!-- Desktop footer quick actions -->
		<footer class="hidden lg:flex shrink-0 border-t border-border-dark bg-black/95 backdrop-blur px-4 py-2 items-center justify-between gap-3">
			<div class="min-w-0 flex items-center gap-2 text-[11px] font-mono text-secondary">
				<span
					class="inline-block w-2 h-2 rounded-full shrink-0 {validation?.legal
						? 'bg-emerald-400'
						: draftOnlyErrors
							? 'bg-white/40'
							: 'bg-red-400'}"
					aria-hidden="true"
				></span>
				<span class="shrink-0 text-primary">
					{validation?.legal ? 'Legal Standard squad' : draftOnlyErrors ? 'Incomplete Standard squad' : 'Invalid Standard squad'}
				</span>
				<span class="text-secondary/35" aria-hidden="true">·</span>
				<span class="truncate">
					Obstacles: {selectedObstacles.map((obstacle) => obstacle.name).join(', ') || 'none'}
				</span>
			</div>
			<div class="flex items-center gap-1.5 shrink-0">
				{#if yasb.url}
					<a
						href={yasb.url}
						target="_blank"
						rel="noopener noreferrer"
						class="px-2 py-1 rounded border border-border-dark bg-white/[0.03] text-[10px] font-mono text-primary hover:bg-white/[0.08] hover:border-white/35 transition-colors"
					>
						Open on YASB ↗
					</a>
				{:else}
					<button
						type="button"
						disabled
						title={yasb.error}
						class="px-2 py-1 rounded border border-border-dark text-[10px] font-mono text-secondary/40 cursor-not-allowed"
					>
						Open on YASB ↗
					</button>
				{/if}
				<a
					href={INFINITE_ARENAS_PRINTER_URL}
					target="_blank"
					rel="noopener noreferrer"
					onclick={openInfiniteArenas}
					class="px-2 py-1 rounded border border-border-dark bg-white/[0.03] text-[10px] font-mono text-primary hover:bg-white/[0.08] hover:border-white/35 transition-colors"
				>
					Print on Infinite Arenas ↗
				</a>
				<button
					type="button"
					onclick={copyReadableText}
					class="px-2 py-1 rounded border border-border-dark bg-white/[0.03] text-[10px] font-mono text-primary hover:bg-white/[0.08] hover:border-white/35 transition-colors"
				>
					Copy text
				</button>
				<button
					type="button"
					onclick={() => openExport('share')}
					class="px-2 py-1 rounded border border-border-dark bg-white/[0.03] text-[10px] font-mono text-primary hover:bg-white/[0.08] hover:border-white/35 transition-colors"
					title="Open XWS export"
				>
					XWS
				</button>
			</div>
		</footer>

		<!-- Mobile bottom bar -->
		<div class="fixed inset-x-0 bottom-0 z-[70] lg:hidden border-t border-border-dark bg-terminal-panel/95 backdrop-blur-md px-3 py-2 flex items-center gap-2">
			<div class="min-w-0 flex-1">
				<p class="font-mono font-bold text-sm leading-none {points > budget ? 'text-red-300' : 'text-emerald-400'}">
					{points}<span class="{points > budget ? 'text-red-300/60' : 'text-emerald-400/60'} font-normal text-xs">/{budget}</span>
					<span class="ml-1.5 text-[9px] font-mono px-1.5 py-0.5 rounded border {legalityClass}">{legalityLabel}</span>
				</p>
				<p class="mt-0.5 text-[10px] font-mono text-secondary/60 truncate">
					{shipCount} ships · {selectedObstacles.length}/{requiredObstacles} obstacles ·
					<span class={remaining >= 0 ? 'text-emerald-400/80' : 'text-red-300'}>
						{remaining >= 0 ? `${remaining} pts free` : `${Math.abs(remaining)} over`}
					</span>
				</p>
			</div>
			<button
				type="button"
				onclick={() => openRecommender('lists')}
				class="shrink-0 px-2.5 py-2 rounded-md border border-border-dark text-xs font-mono text-secondary hover:text-primary"
			>
				Suggest
			</button>
			<button
				type="button"
				onclick={openAddPilot}
				class="shrink-0 px-2.5 py-2 rounded-md border border-white/45 bg-white/5 text-xs font-mono font-bold text-primary"
			>
				+ Add
			</button>
			<button
				type="button"
				onclick={() => openExport('share')}
				class="shrink-0 px-2.5 py-2 rounded-md border border-border-dark text-xs font-mono text-secondary hover:text-primary"
			>
				Share
			</button>
		</div>

		<!-- Mobile inspector / picker bottom sheet -->
		{#if !isDesktop && inspector}
			<div
				class="fixed inset-0 z-[120] lg:hidden bg-black/75 backdrop-blur-sm flex items-end"
				role="dialog"
				aria-modal="true"
				aria-label={inspector.kind === 'upgrade' ? 'Choose upgrade' : 'Pilot catalog'}
			>
				<button
					type="button"
					class="absolute inset-0 cursor-default"
					aria-label="Close bottom sheet"
					onclick={() => (inspector = null)}
				></button>
				<div class="relative z-10 w-full h-[86vh] max-h-[90vh] bg-terminal-panel border-t border-white/15 rounded-t-2xl overflow-hidden shadow-2xl flex flex-col">
					<div class="shrink-0 flex justify-center pt-2 pb-1">
						<span class="w-9 h-1 rounded-full bg-white/25" aria-hidden="true"></span>
					</div>
					<div class="flex-1 min-h-0 overflow-hidden">
						{#if inspector.kind === 'upgrade' && validation}
							{@const pilot = squad.pilots[inspector.pilotIndex]}
							{@const pilotCard = pilot ? catalog.pilots?.[pilot.id] : null}
							{#if pilot && pilotCard}
								{#key inspectorUpgradeKey}
									<BuildUpgradePicker
										{catalog}
										{squad}
										{pilot}
										{pilotCard}
										slotFilter={inspector.slotFilter ?? ''}
										replace={inspector.replace ?? null}
										onSelect={(card, slotKey) => handleInspectorSelect(card.id, slotKey)}
										onRemove={handleRemoveFromPicker}
										onClose={() => (inspector = null)}
									/>
								{/key}
							{/if}
						{:else if inspector.kind === 'pilot'}
							{#key inspectorPilotKey}
								<BuildCatalogPanel
									{catalog}
									{squad}
									mode={inspector.mode}
									replaceIndex={inspector.replaceIndex ?? null}
									onSelect={handlePilotPickerSelect}
									onClose={() => (inspector = null)}
								/>
							{/key}
						{/if}
					</div>
				</div>
			</div>
		{/if}

		<!-- Mobile recommender bottom sheet -->
		{#if !isDesktop && recommenderPanel && catalog}
			<div
				class="fixed inset-0 z-[120] lg:hidden bg-black/75 backdrop-blur-sm flex items-end"
				role="dialog"
				aria-modal="true"
				aria-label="Recommender suggestions"
			>
				<button
					type="button"
					class="absolute inset-0 cursor-default"
					aria-label="Close bottom sheet"
					onclick={() => (recommenderPanel = null)}
				></button>
				<div class="relative z-10 w-full h-[86vh] max-h-[90vh] bg-terminal-panel border-t border-white/15 rounded-t-2xl overflow-hidden shadow-2xl flex flex-col">
					<div class="shrink-0 flex justify-center pt-2 pb-1">
						<span class="w-9 h-1 rounded-full bg-white/25" aria-hidden="true"></span>
					</div>
					<div class="flex-1 min-h-0 overflow-hidden">
						<BuildRecommenderPanel
							{catalog}
							{squad}
							{selectedPilotIndex}
							activeTab={recommenderPanel}
							onTabChange={(tab) => (recommenderPanel = tab)}
							onSelectPilot={(index) => {
								selectedPilotIndex = index;
								inspector = null;
								scrollPilotIntoView(index);
							}}
							onApplyLoadout={applyLoadoutProposal}
							onUseList={useReadyList}
							onApplyCompletion={applyCompletion}
							onClose={() => (recommenderPanel = null)}
						/>
					</div>
				</div>
			</div>
		{/if}

		<!-- Obstacles modal -->
		{#if showObstacles}
			<div
				class="fixed inset-0 z-[120] bg-black/75 backdrop-blur-sm flex items-end sm:items-center justify-center p-0 sm:p-4"
				role="dialog"
				aria-modal="true"
				aria-label="Edit obstacles"
			>
				<button
					type="button"
					class="absolute inset-0 cursor-default"
					aria-label="Close obstacles dialog"
					onclick={() => (showObstacles = false)}
				></button>
				<div class="relative z-10 w-full max-w-3xl max-h-[90vh] bg-terminal-panel border border-border-dark rounded-t-lg sm:rounded-lg flex flex-col overflow-hidden shadow-2xl">
					<div class="shrink-0 px-3 sm:px-4 py-3 border-b border-border-dark flex items-center justify-between gap-3">
						<h2 class="text-sm font-mono font-bold uppercase tracking-widest text-primary">
							Standard obstacles
						</h2>
						<button
							type="button"
							onclick={() => (showObstacles = false)}
							class="px-2.5 py-1.5 rounded-md border border-border-dark text-xs font-mono text-secondary hover:text-primary hover:border-white/35"
						>
							Close
						</button>
					</div>
					<div class="flex-1 min-h-0 overflow-y-auto custom-scrollbar p-3">
						<BuildObstacles
							{catalog}
							{squad}
							validation={validation}
							onToggleObstacle={toggleObstacle}
							onResetObstacles={resetObstacles}
						/>
					</div>
				</div>
			</div>
		{/if}

		<!-- Export / share / import modal -->
		{#if showExport && validation}
			{#key exportTab}
				<BuildExportModal
					{catalog}
					{squad}
					{validation}
					initialTab={exportTab}
					onImport={handleImport}
					onClose={() => (showExport = false)}
				/>
			{/key}
		{/if}
	</div>
{/if}
