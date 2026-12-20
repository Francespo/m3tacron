<script lang="ts" module>
	type TextNode =
		| { kind: 'text'; value: string }
		| { kind: 'icon'; font: string; label: string };

	const TOKEN_FONTS: Record<string, string> = {
		// Tokens and game keywords
		charge: 'charge',
		force: 'forcecharge',
		'force power': 'forcepower',
		hit: 'hit',
		crit: 'crit',
		'critical hit': 'crit',
		lock: 'lock',
		focus: 'focus',
		evade: 'evade',
		boost: 'boost',
		'barrel roll': 'barrelroll',
		calculate: 'calculate',
		reinforce: 'reinforce',
		jam: 'jam',
		coordinate: 'coordinate',
		cloak: 'cloak',
		slam: 'slam',
		reload: 'reload',
		'rotate arc': 'rotatearc',
		shield: 'shield',
		// Arcs
		'front arc': 'frontarc',
		'full front arc': 'fullfrontarc',
		'rear arc': 'reararc',
		'full rear arc': 'fullreararc',
		'left arc': 'leftarc',
		'right arc': 'rightarc',
		'bullseye arc': 'bullseyearc',
		'bulls-eye arc': 'bullseyearc',
		'single turret arc': 'singleturretarc',
		'double turret arc': 'doubleturretarc',
		'turret': 'turret',
		// Maneuvers
		straight: 'straight',
		'bank left': 'bankleft',
		'bank right': 'bankright',
		'turn left': 'turnleft',
		'turn right': 'turnright',
		'koiogran turn': 'kturn',
		"segnor's loop left": 'sloopleft',
		"segnor's loop right": 'sloopright',
		'tallon roll left': 'trollleft',
		'tallon roll right': 'trollright',
		stationary: 'stop',
		stop: 'stop',
		'reverse straight': 'reversestraight',
		'reverse bank left': 'reversebankleft',
		'reverse bank right': 'reversebankright',
		// Slots / card types
		astromech: 'astromech',
		cannon: 'cannon',
		cargo: 'cargo',
		command: 'command',
		config: 'config',
		configuration: 'config',
		crew: 'crew',
		device: 'device',
		payload: 'device',
		gunner: 'gunner',
		hardpoint: 'hardpoint',
		hyperdrive: 'hardpoint',
		illicit: 'illicit',
		missile: 'missile',
		modification: 'modification',
		ordnance: 'missile',
		sensor: 'sensor',
		'tactical relay': 'tacticalrelay',
		talent: 'talent',
		team: 'team',
		tech: 'tech',
		title: 'title',
		torpedo: 'torpedo',
	};

	const cache = new Map<string, TextNode[]>();

	function findClosingBracket(text: string, start: number): number {
		let depth = 0;
		for (let i = start; i < text.length; i++) {
			const ch = text[i];
			if (ch === '[') depth++;
			else if (ch === ']') {
				depth--;
				if (depth === 0) return i;
			}
		}
		return -1;
	}

	function parseRange(text: string, start: number, end: number): TextNode[] {
		const nodes: TextNode[] = [];
		let buffer = '';
		let i = start;
		const flush = () => {
			if (buffer) {
				nodes.push({ kind: 'text', value: buffer });
				buffer = '';
			}
		};
		while (i < end) {
			const ch = text[i];
			if (ch === '[') {
				const close = findClosingBracket(text, i);
				if (close !== -1 && close < end) {
					flush();
					const inner = text.slice(i + 1, close);
					if (inner.includes('[')) {
						nodes.push(...parseRange(inner, 0, inner.length));
					} else {
						const token = inner.trim().replace(/\s+/g, ' ');
						const font = TOKEN_FONTS[token.toLowerCase()];
						if (font) {
							nodes.push({ kind: 'icon', font, label: token });
						} else if (token) {
							nodes.push({ kind: 'text', value: token });
						}
					}
					i = close + 1;
					continue;
				}
			}
			buffer += ch;
			i++;
		}
		flush();
		return nodes;
	}

	export function parseGameText(text: string | null | undefined): TextNode[] {
		const raw = String(text ?? '');
		const cached = cache.get(raw);
		if (cached) return cached;
		const parsed = parseRange(raw, 0, raw.length);
		if (cache.size > 1500) cache.clear();
		cache.set(raw, parsed);
		return parsed;
	}
</script>

<script lang="ts">
	let {
		text = '',
		className = '',
	}: {
		text?: string | null;
		className?: string;
	} = $props();

	const nodes = $derived(parseGameText(text));
</script>

<span class={className}>
	{#each nodes as node, index (index)}
		{#if node.kind === 'text'}{node.value}{:else}<i
				class="xwing-miniatures-font xwing-miniatures-font-{node.font} mx-[0.08em] inline-block align-middle text-[1.08em] leading-none"
				title={node.label}
				aria-label={node.label}
			></i>{/if}
	{/each}
</span>
