<script lang="ts">
	import { invalidateAll } from '$app/navigation';
	import { untrack } from 'svelte';
	import ErrorPanel from '$lib/components/ErrorPanel.svelte';
	import ContentLoader from '$lib/components/ContentLoader.svelte';
	import FactionIcon from '$lib/components/FactionIcon.svelte';
	import BuildCatalogPanel from '$lib/components/build/BuildCatalog.svelte';
	import BuildPilotRow from '$lib/components/build/BuildPilotRow.svelte';
	import BuildUpgradePicker from '$lib/components/build/BuildUpgradePicker.svelte';
	import BuildExportModal from '$lib/components/build/BuildExportModal.svelte';
	import BuildObstacles from '$lib/components/build/BuildObstacles.svelte';
	import { collection } from '$lib/build/collection.svelte';
	import { validateSquad } from '$lib/build/rules';
	import { BUILD_FORMAT_STANDARD_XWA, SQUAD_SCHEMA } from '$lib/build/types';
	import type {
		BuildCatalog,
		BuildConfig,
		CatalogUpgrade,
		PickerRequest,
		SquadDocument,
	} from '$lib/build/types';

	let { data }: { data: any } = $props();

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
	let mobileCatalogOpen = $state(false);
	let pickerRequest = $state<PickerRequest | null>(null);

	$effect(() => {
		collection.ensureLoaded();
	});

	const validation = $derived(catalog ? validateSquad(squad, catalog) : null);

	const budget = $derived(validation?.budget ?? catalog?.rules?.points_budget ?? 50);
	const points = $derived(validation?.points ?? 0);
	const remaining = $derived(validation?.remaining_points ?? budget - points);
	const shipCount = $derived(validation?.ship_count ?? squad.pilots.length);
	const minShips = $derived(validation?.min_ships ?? catalog?.rules?.min_ships ?? 3);
	const maxShips = $derived(validation?.max_ships ?? catalog?.rules?.max_ships ?? 8);
	const totalLoadoutSpent = $derived(
		(validation?.pilots ?? []).reduce((sum, pilot) => sum + pilot.loadout_spent, 0),
	);
	const totalLoadoutCap = $derived(
		(validation?.pilots ?? []).reduce((sum, pilot) => sum + pilot.loadout_cap, 0),
	);
	const globalErrors = $derived(
		(validation?.errors ?? []).filter(
			(error) =>
				(error.pilot_index === null || error.pilot_index === undefined) &&
				!error.path?.startsWith('obstacles'),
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
				? 'bg-amber-500/10 text-amber-300 border-amber-500/35'
				: 'bg-red-500/10 text-red-300 border-red-500/35',
	);

	function addPilot(pilotId: string) {
		if (!catalog) return;
		const card = catalog.pilots?.[pilotId];
		if (!card) return;
		if (squad.faction && card.faction !== squad.faction) return;
		squad = {
			...squad,
			faction: squad.faction || card.faction,
			pilots: [
				...squad.pilots,
				{ id: card.id, ship: card.ship, upgrades: {} },
			],
		};
		if (mobileCatalogOpen) mobileCatalogOpen = false;
	}

	function removePilot(index: number) {
		squad = { ...squad, pilots: squad.pilots.filter((_, i) => i !== index) };
		if (pickerRequest?.pilotIndex === index) pickerRequest = null;
		else if (pickerRequest && pickerRequest.pilotIndex > index) {
			pickerRequest = { ...pickerRequest, pilotIndex: pickerRequest.pilotIndex - 1 };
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
	}

	function handleSelectUpgrade(
		pilotIndex: number,
		replace: PickerRequest['replace'],
		card: CatalogUpgrade,
		slotKey: string,
	) {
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
			upgrades[slotKey] = [...(upgrades[slotKey] ?? []), card.id];
			return { ...pilot, upgrades };
		});
		squad = { ...squad, pilots };
		pickerRequest = null;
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
		pickerRequest = null;
	}

	function clearRoster() {
		if (squad.pilots.length === 0) return;
		const confirmed =
			typeof window !== 'undefined'
				? window.confirm('Remove all pilots from this squad?')
				: false;
		if (!confirmed) return;
		squad = { ...squad, pilots: [] };
		pickerRequest = null;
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
		pickerRequest = null;
		notice = '';
	}

	function factionLabel(xws: string): string {
		return catalog?.factions.find((f) => f.xws === xws)?.name ?? xws;
	}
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
	<div class="min-h-screen bg-terminal-bg text-primary">
		<!-- Header / summary -->
		<header class="border-b border-border-dark bg-terminal-panel/60">
			<div class="max-w-[1500px] mx-auto px-3 sm:px-5 py-3 sm:py-4 space-y-3">
				<div class="flex flex-col gap-3 sm:flex-row sm:flex-wrap sm:items-start sm:justify-between">
					<div class="min-w-0 w-full sm:w-auto sm:flex-1">
						<div class="flex flex-wrap items-center gap-2">
							<h1 class="text-xl sm:text-2xl font-mono font-bold uppercase tracking-tighter leading-none text-primary">
								Build
							</h1>
							<span class="px-2 py-0.5 rounded-full border border-amber-500/40 bg-amber-500/10 text-amber-300 text-[10px] font-mono font-bold uppercase tracking-wider whitespace-nowrap">
								{config?.format_info?.label ?? 'XWA Standard (50P)'}
							</span>
							<span class="text-[10px] font-mono text-secondary/60 whitespace-nowrap">
								Points {catalog.points_date}{catalog.version ? ` · ${catalog.version}` : ''}
							</span>
						</div>
						<div class="mt-2 flex flex-col sm:flex-row gap-2">
							<input
								type="text"
								value={squad.name}
								oninput={(e) => (squad = { ...squad, name: (e.target as HTMLInputElement).value })}
								placeholder="Squad name (optional)"
								class="w-full sm:max-w-md bg-transparent border-b border-border-dark focus:border-primary/60 focus:outline-none px-0.5 py-1 text-sm sm:text-base font-sans font-semibold text-primary placeholder:text-secondary/40 placeholder:font-normal"
								aria-label="Squad name"
							/>
							<div class="flex items-center gap-1.5">
								{#if squad.faction}
									<FactionIcon faction={squad.faction} size="sm" />
								{/if}
								<select
									value={squad.faction}
									onchange={changeFaction}
									class="bg-black border border-border-dark rounded-md px-2 py-1.5 text-xs font-sans text-primary focus:outline-none focus:border-primary/60"
									aria-label="Squad faction"
								>
									<option value="">Select faction</option>
									{#each catalog.factions as faction (faction.xws)}
										<option value={faction.xws}>{faction.name}</option>
									{/each}
								</select>
							</div>
						</div>
					</div>

					<div class="flex w-full flex-wrap items-center justify-between gap-2 sm:w-auto sm:justify-start sm:gap-3">
						<div class="flex items-center gap-3 rounded-lg border border-border-dark bg-black/50 px-3 py-2">
							<div class="text-right">
								<p class="text-[9px] font-mono uppercase tracking-widest text-secondary/70 leading-none">Squad points</p>
								<p class="font-mono font-bold text-xl sm:text-2xl leading-tight {points > budget
									? 'text-red-300'
									: validation?.legal
										? 'text-primary'
										: 'text-amber-200'}">
									{points}<span class="text-secondary/50 text-sm font-normal">/{budget}</span>
								</p>
							</div>
							<div class="h-8 w-px bg-border-dark"></div>
							<div class="text-[10px] font-mono text-secondary space-y-0.5">
								<p>Ships <span class="text-primary">{shipCount}</span><span class="text-secondary/50">/{maxShips}</span></p>
								<p>Loadout <span class="text-primary">{totalLoadoutSpent}</span><span class="text-secondary/50">/{totalLoadoutCap}</span></p>
								<p class="text-secondary/60">{remaining >= 0 ? `${remaining} pts free` : `${Math.abs(remaining)} over`}</p>
							</div>
						</div>
						<div class="flex flex-col items-end gap-1.5">
							<span class="px-2.5 py-1 rounded-full border text-[11px] font-mono font-bold tracking-wider {legalityClass}">
								{legalityLabel}
							</span>
							<div class="flex items-center gap-1.5">
								<button
									type="button"
									onclick={() => (showExport = true)}
									class="px-2.5 py-1.5 rounded-md border border-primary/50 bg-white/5 text-[11px] font-mono font-bold text-primary hover:bg-white/10 transition-colors"
								>
									Share / Import
								</button>
							</div>
						</div>
					</div>
				</div>
			</div>
		</header>

		{#if notice}
			<div class="max-w-[1500px] mx-auto px-3 sm:px-5 pt-3">
				<div class="flex items-start justify-between gap-3 rounded-lg border border-amber-500/35 bg-amber-500/10 px-3 py-2 text-xs font-mono text-amber-200" role="status">
					<span>{notice}</span>
					<button type="button" onclick={() => (notice = '')} class="shrink-0 text-amber-200/70 hover:text-amber-100" aria-label="Dismiss notice">×</button>
				</div>
			</div>
		{/if}

		<div class="max-w-[1500px] mx-auto grid lg:grid-cols-[minmax(340px,400px)_1fr]">
			<!-- Desktop catalog sidebar -->
			<aside class="hidden lg:block sticky top-0 h-screen border-r border-border-dark bg-terminal-panel/30 min-h-0">
				<BuildCatalogPanel {catalog} {squad} onAddPilot={addPilot} />
			</aside>

			<!-- Roster editor -->
			<main class="min-w-0 p-3 sm:p-5 pb-28 lg:pb-8 space-y-4">
				<div class="flex flex-wrap items-center justify-between gap-2">
					<div>
						<h2 class="text-sm font-mono font-bold uppercase tracking-widest text-primary">Roster</h2>
						<p class="text-[10px] font-mono text-secondary/60">
							Standard · 3–8 ships · 46–50 pts · single faction
						</p>
					</div>
					<div class="flex items-center gap-1.5">
						<button
							type="button"
							onclick={() => (mobileCatalogOpen = true)}
							class="lg:hidden px-2.5 py-1.5 rounded-md border border-primary/50 bg-white/5 text-[11px] font-mono font-bold text-primary"
						>
							+ Add pilot
						</button>
						{#if squad.pilots.length > 0}
							<button
								type="button"
								onclick={clearRoster}
								class="px-2.5 py-1.5 rounded-md border border-border-dark text-[11px] font-mono text-secondary hover:text-red-300 hover:border-red-500/40 transition-colors"
							>
								Clear
							</button>
						{/if}
					</div>
				</div>

				<BuildObstacles
					{catalog}
					{squad}
					validation={validation}
					onToggleObstacle={toggleObstacle}
					onResetObstacles={resetObstacles}
				/>

				{#if globalErrors.length > 0}
					<div class="rounded-lg border border-red-500/25 bg-red-950/15 px-3 py-2.5" role="alert">
						<p class="text-[10px] font-mono uppercase tracking-widest text-red-300/80 mb-1.5">Legality</p>
						<ul class="space-y-1">
							{#each globalErrors as error, i (error.code + ':' + error.path + ':' + i)}
								<li class="text-xs font-mono text-red-200 leading-snug">• {error.message}</li>
							{/each}
						</ul>
					</div>
				{/if}

				{#if squad.pilots.length === 0}
					<div class="rounded-lg border border-dashed border-border-dark bg-terminal-panel/40 px-4 py-12 text-center space-y-3">
						<div class="mx-auto w-12 h-12 rounded-full border border-border-dark bg-black/50 flex items-center justify-center">
							<svg xmlns="http://www.w3.org/2000/svg" width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" class="text-secondary" aria-hidden="true">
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
									Browse Standard-legal pilots, add a ship, then slot upgrades within each pilot's loadout.
								{/if}
							</p>
						</div>
						<button
							type="button"
							onclick={() => (mobileCatalogOpen = true)}
							class="lg:hidden px-4 py-2 rounded-md border border-primary/50 bg-white/5 text-xs font-mono font-bold text-primary"
						>
							Browse catalog
						</button>
					</div>
				{:else}
					<div class="space-y-3">
						{#each squad.pilots as pilot, index (pilot.id + ':' + index)}
							{@const pilotCard = catalog.pilots?.[pilot.id]}
							{#if pilotCard}
								<BuildPilotRow
									{catalog}
									{pilot}
									{pilotCard}
									validation={validation?.pilots?.[index]}
									{index}
									onRemovePilot={removePilot}
									onOpenPicker={(request) => (pickerRequest = request)}
									onRemoveUpgrade={removeUpgrade}
								/>
							{:else}
								<div class="rounded-lg border border-red-500/30 bg-red-950/20 p-3 text-xs font-mono text-red-200">
									Unknown pilot: {pilot.id}
									<button type="button" onclick={() => removePilot(index)} class="ml-2 underline">Remove</button>
								</div>
							{/if}
						{/each}
					</div>
				{/if}
			</main>
		</div>

		<!-- Mobile bottom bar -->
		<div class="fixed inset-x-0 bottom-0 z-[70] lg:hidden border-t border-border-dark bg-terminal-panel/95 backdrop-blur-md px-3 py-2 flex items-center gap-2">
			<div class="min-w-0 flex-1">
				<p class="font-mono font-bold text-sm leading-none {points > budget ? 'text-red-300' : 'text-primary'}">
					{points}<span class="text-secondary/50 font-normal text-xs">/{budget}</span>
					<span class="ml-1.5 text-[10px] font-mono px-1.5 py-0.5 rounded border {legalityClass}">{legalityLabel}</span>
				</p>
				<p class="text-[10px] font-mono text-secondary/60 truncate">
					{shipCount}/{maxShips} ships · {remaining >= 0 ? `${remaining} pts free` : `${Math.abs(remaining)} over`}
				</p>
			</div>
			<button
				type="button"
				onclick={() => (mobileCatalogOpen = true)}
				class="shrink-0 px-3 py-2 rounded-md border border-primary/50 bg-white/5 text-xs font-mono font-bold text-primary"
			>
				+ Add
			</button>
			<button
				type="button"
				onclick={() => (showExport = true)}
				class="shrink-0 px-3 py-2 rounded-md border border-border-dark text-xs font-mono text-secondary hover:text-primary"
			>
				Share
			</button>
		</div>

		<!-- Mobile catalog overlay -->
		{#if mobileCatalogOpen}
			<div class="fixed inset-0 z-[80] lg:hidden bg-terminal-bg flex flex-col" role="dialog" aria-modal="true" aria-label="Pilot catalog">
				<div class="shrink-0 flex items-center justify-between px-3 py-2 border-b border-border-dark">
					<span class="text-sm font-mono font-bold uppercase tracking-widest text-primary">Add pilot</span>
					<button
						type="button"
						onclick={() => (mobileCatalogOpen = false)}
						class="px-2.5 py-1.5 rounded-md border border-border-dark text-xs font-mono text-secondary hover:text-primary"
					>
						Close
					</button>
				</div>
				<div class="flex-1 min-h-0">
					<BuildCatalogPanel {catalog} {squad} onAddPilot={addPilot} />
				</div>
			</div>
		{/if}

		<!-- Upgrade picker -->
		{#if catalog && validation && pickerRequest}
			{@const request = pickerRequest}
			{@const pilot = squad.pilots[request.pilotIndex]}
			{@const pilotCard = pilot ? catalog.pilots?.[pilot.id] : null}
			{#if pilot && pilotCard}
				{#key `${request.pilotIndex}:${request.slotFilter ?? ''}:${request.replace?.uid ?? ''}:${request.replace?.itemIndex ?? ''}`}
					<BuildUpgradePicker
						{catalog}
						{squad}
						{pilot}
						{pilotCard}
						slotFilter={request.slotFilter ?? ''}
						replace={request.replace ?? null}
						onSelect={(card, slotKey) =>
							handleSelectUpgrade(request.pilotIndex, request.replace, card, slotKey)}
						onClose={() => (pickerRequest = null)}
					/>
				{/key}
			{/if}
		{/if}

		<!-- Export / share / import modal -->
		{#if showExport && validation}
			<BuildExportModal
				{catalog}
				{squad}
				{validation}
				onImport={handleImport}
				onClose={() => (showExport = false)}
			/>
		{/if}
	</div>
{/if}
