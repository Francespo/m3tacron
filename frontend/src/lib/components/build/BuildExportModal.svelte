<script lang="ts">
	import { browser } from '$app/environment';
	import type { BuildCatalog, SquadDocument, ValidationResult } from '$lib/build/types';
	import { buildSharePath, formatSquadText, parseSquadInput, toXws } from '$lib/build/codec';

	let {
		catalog,
		squad,
		validation,
		onImport,
		onClose,
	}: {
		catalog: BuildCatalog;
		squad: SquadDocument;
		validation: ValidationResult;
		onImport: (squad: SquadDocument) => void;
		onClose: () => void;
	} = $props();

	let tab = $state<'share' | 'import'>('share');
	let importText = $state('');
	let importError = $state('');
	let status = $state('');
	let statusTimer: ReturnType<typeof setTimeout> | null = null;

	const shareLink = $derived(`${browser ? window.location.origin : ''}${buildSharePath(squad, catalog)}`);
	const xwsJson = $derived(JSON.stringify(toXws(squad, catalog), null, 2));
	const textList = $derived(formatSquadText(squad, catalog, validation));

	function setStatus(message: string) {
		status = message;
		if (statusTimer) clearTimeout(statusTimer);
		statusTimer = setTimeout(() => {
			status = '';
			statusTimer = null;
		}, 2400);
	}

	async function copyText(text: string, label: string) {
		try {
			if (typeof navigator !== 'undefined' && navigator.clipboard?.writeText) {
				await navigator.clipboard.writeText(text);
				setStatus(`Copied ${label}`);
				return;
			}
		} catch {
			// fall through to legacy copy
		}
		try {
			const el = document.createElement('textarea');
			el.value = text;
			el.style.position = 'fixed';
			el.style.opacity = '0';
			document.body.appendChild(el);
			el.select();
			document.execCommand('copy');
			el.remove();
			setStatus(`Copied ${label}`);
		} catch {
			importError = `Could not copy ${label}. Select the text and copy manually.`;
			tab = 'share';
		}
	}

	function downloadXws() {
		try {
			const blob = new Blob([xwsJson], { type: 'application/json' });
			const url = URL.createObjectURL(blob);
			const a = document.createElement('a');
			const slug =
				(squad.name || 'squad')
					.trim()
					.toLowerCase()
					.replace(/[^a-z0-9]+/g, '-')
					.replace(/^-+|-+$/g, '') || 'squad';
			a.href = url;
			a.download = `${slug}.xws.json`;
			document.body.appendChild(a);
			a.click();
			a.remove();
			URL.revokeObjectURL(url);
			setStatus('Downloaded XWS');
		} catch (error) {
			setStatus(`Download failed: ${error instanceof Error ? error.message : String(error)}`);
		}
	}

	function handleLoadImport() {
		importError = '';
		try {
			const doc = parseSquadInput(importText, catalog);
			onImport(doc);
			setStatus('Squad loaded');
			onClose();
		} catch (error) {
			importError = error instanceof Error ? error.message : String(error);
		}
	}

	async function handleFile(event: Event) {
		const input = event.target as HTMLInputElement;
		const file = input.files?.[0];
		if (!file) return;
		importError = '';
		try {
			importText = await file.text();
		} catch (error) {
			importError = `Could not read file: ${error instanceof Error ? error.message : String(error)}`;
		} finally {
			input.value = '';
		}
	}

	const inputClass =
		'w-full bg-black border border-border-dark rounded-md px-2.5 py-2 text-xs font-mono text-primary placeholder:text-secondary/40 focus:outline-none focus:border-primary/60';
</script>

<svelte:window onkeydown={(e) => { if (e.key === 'Escape') onClose(); }} />

<div class="fixed inset-0 z-[95] bg-black/75 backdrop-blur-sm flex items-end sm:items-center justify-center p-0 sm:p-4" role="dialog" aria-modal="true" aria-label="Export and import squad">
	<button type="button" class="absolute inset-0 cursor-default" aria-label="Close export dialog" onclick={onClose}></button>
	<div class="relative z-10 w-full max-w-2xl max-h-[92vh] sm:max-h-[88vh] bg-terminal-panel border border-border-dark rounded-t-lg sm:rounded-lg flex flex-col overflow-hidden shadow-2xl">
		<div class="shrink-0 px-3 sm:px-4 py-3 border-b border-border-dark flex items-center justify-between gap-3">
			<div class="flex items-center gap-2">
				<button
					type="button"
					onclick={() => (tab = 'share')}
					class="px-3 py-1.5 rounded-md text-xs font-mono border transition-colors {tab === 'share'
						? 'border-primary/60 text-primary bg-white/5'
						: 'border-border-dark text-secondary hover:text-primary'}"
				>
					Share / Export
				</button>
				<button
					type="button"
					onclick={() => (tab = 'import')}
					class="px-3 py-1.5 rounded-md text-xs font-mono border transition-colors {tab === 'import'
						? 'border-primary/60 text-primary bg-white/5'
						: 'border-border-dark text-secondary hover:text-primary'}"
				>
					Import
				</button>
			</div>
			<button
				type="button"
				onclick={onClose}
				class="px-2.5 py-1.5 rounded-md border border-border-dark text-xs font-mono text-secondary hover:text-primary hover:border-primary/40"
			>
				Close
			</button>
		</div>

		<div class="flex-1 min-h-0 overflow-y-auto custom-scrollbar p-3 sm:p-4 space-y-5">
			{#if tab === 'share'}
				<section class="space-y-2">
					<div class="flex items-center justify-between gap-2">
						<h3 class="text-xs font-mono uppercase tracking-widest text-secondary">m3tacron link</h3>
						<button
							type="button"
							onclick={() => copyText(shareLink, 'link')}
							class="px-2.5 py-1 rounded-md border border-primary/50 bg-white/5 text-[11px] font-mono text-primary hover:bg-white/10"
						>
							Copy link
						</button>
					</div>
					<input
						type="text"
						readonly
						value={shareLink}
						class={inputClass}
						onfocus={(e) => (e.currentTarget as HTMLInputElement).select()}
						aria-label="Share link"
					/>
					<p class="text-[10px] font-mono text-secondary/60">
						Squads store card identities only. Opening the link recalculates points, loadout and legality from the current Standard catalog.
					</p>
				</section>

				<section class="space-y-2">
					<div class="flex items-center justify-between gap-2">
						<h3 class="text-xs font-mono uppercase tracking-widest text-secondary">Readable text</h3>
						<button
							type="button"
							onclick={() => copyText(textList, 'text list')}
							class="px-2.5 py-1 rounded-md border border-border-dark text-[11px] font-mono text-secondary hover:text-primary hover:border-primary/40"
						>
							Copy text
						</button>
					</div>
					<textarea readonly rows="5" value={textList} class="{inputClass} leading-relaxed" aria-label="Readable squad text"></textarea>
				</section>

				<section class="space-y-2">
					<div class="flex flex-wrap items-center justify-between gap-2">
						<h3 class="text-xs font-mono uppercase tracking-widest text-secondary">XWS (JSON)</h3>
						<div class="flex items-center gap-2">
							<button
								type="button"
								onclick={() => copyText(xwsJson, 'XWS')}
								class="px-2.5 py-1 rounded-md border border-border-dark text-[11px] font-mono text-secondary hover:text-primary hover:border-primary/40"
							>
								Copy XWS
							</button>
							<button
								type="button"
								onclick={downloadXws}
								class="px-2.5 py-1 rounded-md border border-border-dark text-[11px] font-mono text-secondary hover:text-primary hover:border-primary/40"
							>
								Download
							</button>
						</div>
					</div>
					<textarea readonly rows="7" value={xwsJson} class="{inputClass} text-[10px] leading-relaxed" aria-label="XWS JSON"></textarea>
				</section>
			{:else}
				<section class="space-y-3">
					<div>
						<h3 class="text-xs font-mono uppercase tracking-widest text-secondary">Import squad</h3>
						<p class="mt-1 text-[11px] font-mono text-secondary/70">
							Paste XWS JSON or a m3tacron <code>/build?d=...</code> link. Older XWS variants (list or dict upgrades, pack suffixes, Gar Saxon alias) are accepted.
						</p>
					</div>
					<textarea
						bind:value={importText}
						rows="9"
						placeholder={'{"faction":"rebelalliance","pilots":[...]}\n\nor https://m3tacron.com/build?d=...'}
						class="{inputClass} text-[11px] leading-relaxed"
						aria-label="Import XWS or link"
					></textarea>
					<div class="flex flex-wrap items-center gap-2">
						<label class="px-3 py-1.5 rounded-md border border-border-dark text-xs font-mono text-secondary hover:text-primary hover:border-primary/40 cursor-pointer">
							Choose file (.json / .xws)
							<input type="file" accept=".json,.xws,application/json,text/plain" class="sr-only" onchange={handleFile} />
						</label>
						<button
							type="button"
							onclick={handleLoadImport}
							disabled={!importText.trim()}
							class="px-3 py-1.5 rounded-md border border-primary/50 bg-white/5 text-xs font-mono font-bold text-primary hover:bg-white/10 disabled:opacity-40 disabled:cursor-not-allowed"
						>
							Load squad
						</button>
					</div>
					{#if importError}
						<p class="text-xs font-mono text-red-300 rounded-md border border-red-500/30 bg-red-950/20 px-2.5 py-2" role="alert">
							{importError}
						</p>
					{/if}
				</section>
			{/if}
		</div>

		{#if status}
			<div class="shrink-0 px-4 py-2 border-t border-border-dark text-[11px] font-mono text-emerald-300" role="status">
				{status}
			</div>
		{/if}
	</div>
</div>
