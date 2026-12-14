<script lang="ts">
	import { onMount, tick } from 'svelte';
	import {
		ArrowDown,
		ArrowUp,
		ChevronLeft,
		Eye,
		LoaderCircle,
		Minus,
		Plus,
		RotateCcw,
		Trash2,
		X
	} from 'lucide-svelte';

	type Field = {
		key: string;
		label: string;
		kind: 'list' | 'text' | 'mood';
		hint: string;
		max: number;
		enabled: boolean;
		place: 'main' | 'extra';
		checkboxes?: boolean;
	};
	type PromptKey = 'system' | 'incremental' | 'merge';
	type Config = { fields: Field[]; prompts: Record<PromptKey, string> };

	let { day, onclose }: { day: string; onclose: () => void } = $props();

	let cfg = $state<Config | null>(null);
	let defaults = $state<Config | null>(null);
	let coreKeys = $state<Set<string>>(new Set());
	let tab = $state<'structure' | 'prompts'>('structure');
	let sel = $state<number | null>(null);
	let promptKey = $state<PromptKey>('system');
	let loading = $state(true);
	let saving = $state<'' | 'save' | 'rebuild'>('');
	let error = $state('');
	let notice = $state('');
	let preview = $state<Record<PromptKey, string> | null>(null);
	let previewErr = $state('');
	let previewBusy = $state(false);
	let showPreview = $state(false);
	let savedSnapshot = $state('');
	let dialogEl: HTMLDivElement | undefined = $state();
	let promptEl: HTMLTextAreaElement | undefined = $state();
	let loadGen = 0;
	let narrow = false;

	const PROMPT_TABS: { key: PromptKey; label: string; desc: string; rows: number }[] = [
		{
			key: 'system',
			label: 'Основной',
			desc: 'Полная сборка: день режут на части, каждая разбирается этим промптом, потом части сводятся вместе.',
			rows: 14
		},
		{
			key: 'incremental',
			label: 'Дополнение',
			desc: 'Когда пришли новые фразы: на вход идёт current (прошлые итоги) и new (новые фразы). Модель обновляет итоги, а не пересказывает день заново.',
			rows: 11
		},
		{
			key: 'merge',
			label: 'Сведение',
			desc: 'Финальный шаг полной сборки: свести выжимки из частей в один ответ без повторов.',
			rows: 10
		}
	];

	const dirty = $derived(!!cfg && JSON.stringify(cfg) !== savedSnapshot);
	const statusText = $derived(notice || (dirty ? 'Есть несохранённые изменения' : ''));
	const activePrompt = $derived(PROMPT_TABS.find((p) => p.key === promptKey) ?? PROMPT_TABS[0]);

	function syncNarrow() {
		narrow = typeof window !== 'undefined' && window.innerWidth < 640;
	}

	async function fetchSettings() {
		const my = ++loadGen;
		const r = await fetch('/api/settings');
		if (!r.ok) throw new Error(String(r.status));
		const d = await r.json();
		if (my !== loadGen) return;
		cfg = JSON.parse(JSON.stringify(d.config));
		defaults = JSON.parse(JSON.stringify(d.defaults));
		coreKeys = new Set((d.defaults.fields as Field[]).map((f) => f.key));
		preview = d.preview ?? null;
		savedSnapshot = JSON.stringify(cfg);
	}

	onMount(async () => {
		syncNarrow();
		try {
			await fetchSettings();
			if (!narrow && cfg) sel = 0;
		} catch {
			error = 'Не удалось загрузить настройки';
		} finally {
			loading = false;
		}
		await tick();
		dialogEl?.focus();
		const onResize = () => {
			syncNarrow();
			if (!narrow && sel === null && cfg) sel = 0;
		};
		window.addEventListener('resize', onResize);
		return () => window.removeEventListener('resize', onResize);
	});

	function isCore(f: Field) {
		return coreKeys.has(f.key);
	}

	function kindLabel(kind: string) {
		if (kind === 'text') return 'текст';
		if (kind === 'mood') return 'настроение';
		return 'список';
	}

	function selectField(i: number) {
		sel = i;
		showPreview = false;
	}

	function moveField(i: number, d: number) {
		if (!cfg) return;
		const j = i + d;
		if (j < 0 || j >= cfg.fields.length) return;
		const copy = [...cfg.fields];
		[copy[i], copy[j]] = [copy[j], copy[i]];
		cfg.fields = copy;
		sel = j;
	}

	function toggleField(i: number) {
		if (!cfg) return;
		const f = cfg.fields[i];
		if (f.key === 'summary') return;
		f.enabled = !f.enabled;
	}

	function addField() {
		if (!cfg) return;
		const keys = new Set(cfg.fields.map((f) => f.key));
		let n = 1;
		while (keys.has('section_' + n)) n++;
		cfg.fields = [
			...cfg.fields,
			{
				key: 'section_' + n,
				label: 'Новый раздел',
				kind: 'list',
				hint: 'что сюда записывать',
				max: 5,
				enabled: true,
				place: 'extra',
				checkboxes: false
			}
		];
		sel = cfg.fields.length - 1;
		tab = 'structure';
	}

	function removeField(i: number) {
		if (!cfg || isCore(cfg.fields[i])) return;
		cfg.fields = cfg.fields.filter((_, k) => k !== i);
		sel = cfg.fields.length ? Math.min(i, cfg.fields.length - 1) : null;
	}

	function stepMax(f: Field, d: number) {
		const cur = Number(f.max) || 5;
		f.max = Math.min(12, Math.max(1, cur + d));
	}

	function resetFields() {
		if (!cfg || !defaults) return;
		cfg.fields = JSON.parse(JSON.stringify(defaults.fields));
		sel = narrow ? null : 0;
	}

	function resetPrompt() {
		if (!cfg || !defaults) return;
		cfg.prompts[promptKey] = defaults.prompts[promptKey];
	}

	function insertToken(token: string) {
		if (!cfg) return;
		const cur = cfg.prompts[promptKey] ?? '';
		const el = promptEl;
		if (!el) {
			cfg.prompts[promptKey] = cur + token;
			return;
		}
		const start = el.selectionStart ?? cur.length;
		const end = el.selectionEnd ?? cur.length;
		cfg.prompts[promptKey] = cur.slice(0, start) + token + cur.slice(end);
		setTimeout(() => {
			el.focus();
			const pos = start + token.length;
			el.setSelectionRange(pos, pos);
		}, 0);
	}

	function buildPayload(): Config {
		const payload: Config = JSON.parse(JSON.stringify(cfg));
		for (const f of payload.fields) {
			if (!coreKeys.has(f.key)) f.key = f.key.trim().toLowerCase();
			if (f.kind !== 'list') f.max = 0;
		}
		return payload;
	}

	async function loadPreview() {
		if (!cfg || previewBusy) return;
		previewBusy = true;
		previewErr = '';
		error = '';
		try {
			const r = await fetch('/api/settings', {
				method: 'POST',
				headers: { 'Content-Type': 'application/json' },
				body: JSON.stringify({ action: 'preview', config: buildPayload() })
			});
			const res = await r.json().catch(() => ({}));
			if (!r.ok || !res.ok) throw new Error(res.error || 'Не удалось построить запрос');
			preview = res.preview ?? null;
			showPreview = true;
		} catch (e) {
			previewErr = e instanceof Error ? e.message : 'Не удалось построить запрос';
			showPreview = true;
		} finally {
			previewBusy = false;
		}
	}

	async function save(rebuild: boolean) {
		if (!cfg || saving) return;
		saving = rebuild ? 'rebuild' : 'save';
		error = '';
		notice = rebuild ? 'Сохраняю и запускаю пересборку…' : '';
		try {
			const r = await fetch('/api/settings', {
				method: 'POST',
				headers: { 'Content-Type': 'application/json' },
				body: JSON.stringify({ config: buildPayload() })
			});
			const res = await r.json().catch(() => ({}));
			if (!r.ok || !res.ok) throw new Error(res.error || 'Не удалось сохранить настройки');
			cfg = JSON.parse(JSON.stringify(res.config));
			savedSnapshot = JSON.stringify(cfg);
			preview = res.preview ?? preview;
			if (rebuild) {
				const pr = await fetch('/api/insights', {
					method: 'POST',
					headers: { 'Content-Type': 'application/json' },
					body: JSON.stringify({ date: day, force: true, full: true })
				});
				const prRes = await pr.json().catch(() => ({}));
				if (!pr.ok) throw new Error(prRes.error || 'Настройки сохранены, но пересборка не запустилась');
				// wait until the worker marks the day as running, so the panel
				// switches to "Собираем…" instead of showing the old result
				for (let i = 0; i < 16; i++) {
					await new Promise((res) => setTimeout(res, 500));
					const st = await fetch('/api/insights?date=' + encodeURIComponent(day))
						.then((x) => x.json())
						.catch(() => ({}));
					if (st.status === 'running') break;
				}
				window.dispatchEvent(new CustomEvent('diary-settings-changed', { detail: { rebuild: true, day } }));
			} else {
				window.dispatchEvent(new CustomEvent('diary-settings-changed', { detail: { rebuild: false, day } }));
			}
			onclose();
		} catch (e) {
			error = e instanceof Error ? e.message : 'Не удалось сохранить настройки';
			notice = '';
		} finally {
			saving = '';
		}
	}
</script>

<svelte:window
	onkeydown={(e) => {
		if (e.key === 'Escape' && !saving) {
			e.stopPropagation();
			onclose();
		}
	}}
/>

<div
	class="fixed inset-0 z-50 flex items-start justify-center overflow-y-auto bg-black/65 p-3 sm:p-6"
	role="presentation"
	onclick={(e) => {
		if (e.target === e.currentTarget && !saving) onclose();
	}}
>
	<div
		bind:this={dialogEl}
		tabindex="-1"
		role="dialog"
		aria-modal="true"
		aria-label="Настройки итогов"
		class="flex max-h-[calc(100dvh-1.5rem)] w-full max-w-4xl flex-col rounded-xl border border-[#26313a] bg-[#0b0f13] text-[#f2ecdd] shadow-[0_24px_60px_-12px_rgba(0,0,0,0.7)] outline-none sm:max-h-[calc(100dvh-3rem)]"
	>
		<!-- header -->
		<div class="flex shrink-0 items-start gap-3 px-4 pb-3 pt-4 sm:px-6 sm:pt-5">
			<div class="min-w-0 flex-1">
				<h2 class="text-[16px] font-medium tracking-tight">Настройки итогов</h2>
				<p class="mt-0.5 text-[12px] text-[#a49e8e]">Что вытаскивать из дня и какими словами просить это у модели.</p>
			</div>
			<button
				type="button"
				onclick={onclose}
				disabled={!!saving}
				aria-label="Закрыть настройки"
				class="-mr-1.5 grid size-9 shrink-0 place-items-center rounded-lg text-[#bcb6a6] transition hover:bg-[#131a20] hover:text-[#f2ecdd] disabled:opacity-40 max-sm:size-10"
			>
				<X size={17} aria-hidden="true" />
			</button>
		</div>

		<!-- main tabs -->
		<div class="flex shrink-0 gap-5 border-b border-[#26313a] px-4 text-[13px] sm:px-6" role="tablist" aria-label="Разделы настроек">
			<button
				type="button"
				role="tab"
				aria-selected={tab === 'structure'}
				onclick={() => (tab = 'structure')}
				class="-mb-px inline-flex min-h-10 items-center border-b-2 px-0.5 transition {tab === 'structure' ? 'border-[#e2674c] text-[#f2ecdd]' : 'border-transparent text-[#a49e8e] hover:text-[#f2ecdd]'}"
			>
				Структура и вывод
			</button>
			<button
				type="button"
				role="tab"
				aria-selected={tab === 'prompts'}
				onclick={() => (tab = 'prompts')}
				class="-mb-px inline-flex min-h-10 items-center border-b-2 px-0.5 transition {tab === 'prompts' ? 'border-[#e2674c] text-[#f2ecdd]' : 'border-transparent text-[#a49e8e] hover:text-[#f2ecdd]'}"
			>
				Промпты
			</button>
		</div>

		<!-- body -->
		<div class="min-h-0 flex-1 overflow-hidden">
			{#if loading}
				<div class="flex items-center justify-center gap-2 px-6 py-16 text-[13px] text-[#a49e8e]">
					<LoaderCircle size={15} class="animate-spin" aria-hidden="true" /> Загружаю настройки…
				</div>
			{:else if cfg && tab === 'structure'}
				<div class="grid h-full min-h-0 sm:grid-cols-[264px_minmax(0,1fr)]">
					<!-- section list -->
					<aside class="flex min-h-0 flex-col border-[#26313a] sm:border-r {narrow && sel !== null ? 'hidden' : ''}">
						<div class="min-h-0 flex-1 overflow-y-auto px-3 py-3 sm:px-4">
							<div class="mb-2 flex items-baseline justify-between px-1">
								<span class="text-[11px] uppercase tracking-[0.12em] text-[#8a8576]">Разделы</span>
								<span class="text-[11px] tabular-nums text-[#8a8576]">{cfg.fields.length}</span>
							</div>
							<ul class="space-y-0.5">
								{#each cfg.fields as f, i}
									<li>
										<div
											class="flex items-center gap-1 rounded-lg transition-colors {sel === i ? 'bg-[#131a20]' : 'hover:bg-[#0f151a]'}"
										>
											<button
												type="button"
												onclick={() => selectField(i)}
												aria-current={sel === i ? 'true' : undefined}
												class="flex min-h-11 min-w-0 flex-1 items-center rounded-lg px-2.5 py-1.5 text-left"
											>
												<span class="min-w-0 flex-1">
													<span class="block truncate text-[13px] {f.enabled ? 'text-[#f2ecdd]' : 'text-[#8a8576]'}">
														{f.label || 'Без названия'}
													</span>
													<span class="mt-0.5 block truncate text-[11px] text-[#8a8576]">
														{kindLabel(f.kind)}{#if f.kind === 'list'} · до {f.max}{/if}{#if f.place === 'extra'} · прочее{/if}{#if !f.enabled} · выкл{/if}
													</span>
												</span>
											</button>
											<button
												type="button"
												role="switch"
												aria-checked={f.enabled}
												aria-label="Показывать раздел «{f.label || f.key}»"
												title={f.key === 'summary' ? 'Сводка обязательна, отключить её нельзя' : f.enabled ? 'Скрыть раздел' : 'Показать раздел'}
												disabled={f.key === 'summary'}
												onclick={() => toggleField(i)}
												class="relative mr-2 h-5 w-9 shrink-0 rounded-full border transition-colors disabled:cursor-not-allowed disabled:opacity-60 {f.enabled ? 'border-[#a9bb95]/60 bg-[#a9bb95]/30' : 'border-[#2a343d] bg-[#131a20]'}"
											>
												<span
													class="absolute left-0.5 top-0.5 size-3.5 rounded-full transition-transform {f.enabled ? 'translate-x-4 bg-[#cfe0b8]' : 'translate-x-0 bg-[#5b5446]'}"
												></span>
											</button>
										</div>
									</li>
								{/each}
							</ul>
						</div>
						<div class="shrink-0 space-y-1 border-t border-[#26313a] p-3 sm:p-4">
							<button
								type="button"
								onclick={addField}
								class="flex min-h-10 w-full items-center justify-center gap-1.5 rounded-lg border border-dashed border-[#2a343d] px-3 py-2 text-[12px] text-[#bcb6a6] transition hover:border-[#a9bb95]/50 hover:text-[#f2ecdd]"
							>
								<Plus size={14} aria-hidden="true" /> Добавить раздел
							</button>
							<button
								type="button"
								onclick={resetFields}
								class="inline-flex min-h-9 w-full items-center justify-center gap-1.5 rounded-lg px-2 text-[11px] text-[#8a8576] transition hover:text-[#f2ecdd]"
							>
								<RotateCcw size={12} aria-hidden="true" /> Стандартная структура
							</button>
						</div>
					</aside>

					<!-- section editor -->
					<div class="min-h-0 overflow-y-auto px-4 py-4 sm:px-6 sm:py-5 {narrow && sel === null ? 'hidden' : ''}">
						{#if sel != null && cfg.fields[sel]}
							{#each [cfg.fields[sel]] as f (sel)}
								<div class="mx-auto max-w-xl">
									{#if narrow}
										<button
											type="button"
											onclick={() => (sel = null)}
											class="-ml-1 mb-2 inline-flex min-h-9 items-center gap-1 rounded-lg px-1 text-[12px] text-[#bcb6a6] transition hover:text-[#f2ecdd]"
										>
											<ChevronLeft size={15} aria-hidden="true" /> Все разделы
										</button>
									{/if}

									<div class="flex items-start justify-between gap-3">
										<div class="min-w-0">
											<div class="flex flex-wrap items-center gap-2">
												<h3 class="truncate text-[15px] text-[#f2ecdd]">{f.label || 'Без названия'}</h3>
												<span class="rounded-full border border-[#26313a] px-2 py-0.5 text-[10px] text-[#a49e8e]">
													{kindLabel(f.kind)}
												</span>
												{#if !isCore(f)}
													<span class="rounded-full bg-[#a9bb95]/15 px-2 py-0.5 text-[10px] text-[#cfe0b8]">свой</span>
												{/if}
											</div>
											<p class="mt-1 text-[11px] text-[#8a8576]">
												ключ в JSON: <code class="text-[#bcb6a6]">{f.key}</code>
											</p>
										</div>
										<div class="flex shrink-0 items-center gap-0.5">
											<button
												type="button"
												onclick={() => moveField(sel as number, -1)}
												disabled={sel === 0}
												aria-label="Поднять раздел выше"
												title="Выше"
												class="grid size-9 place-items-center rounded-lg text-[#a49e8e] transition hover:bg-[#131a20] hover:text-[#f2ecdd] disabled:opacity-25 max-sm:size-10"
											>
												<ArrowUp size={16} aria-hidden="true" />
											</button>
											<button
												type="button"
												onclick={() => moveField(sel as number, 1)}
												disabled={sel === cfg.fields.length - 1}
												aria-label="Опустить раздел ниже"
												title="Ниже"
												class="grid size-9 place-items-center rounded-lg text-[#a49e8e] transition hover:bg-[#131a20] hover:text-[#f2ecdd] disabled:opacity-25 max-sm:size-10"
											>
												<ArrowDown size={16} aria-hidden="true" />
											</button>
										</div>
									</div>

									<div class="mt-5 space-y-5">
										<div>
											<label for="f-label" class="block text-[12px] text-[#bcb6a6]">Название</label>
											<input
												id="f-label"
												type="text"
												bind:value={f.label}
												maxlength="40"
												class="mt-1.5 h-10 w-full rounded-lg border border-[#26313a] bg-[#070a0e] px-3 text-[13px] text-[#f2ecdd] transition focus:border-[#a9bb95] focus:outline-none"
											/>
										</div>

										{#if !isCore(f)}
											<div>
												<label for="f-key" class="block text-[12px] text-[#bcb6a6]">Ключ в JSON</label>
												<input
													id="f-key"
													type="text"
													bind:value={f.key}
													maxlength="32"
													spellcheck="false"
													autocomplete="off"
													class="mt-1.5 h-10 w-full rounded-lg border border-[#26313a] bg-[#070a0e] px-3 font-mono text-[12px] text-[#f2ecdd] transition focus:border-[#a9bb95] focus:outline-none"
												/>
												<p class="mt-1.5 text-[11px] text-[#8a8576]">Латиница, цифры и подчёркивание, например gratitude.</p>
											</div>
										{/if}

										<div>
											<label for="f-hint" class="block text-[12px] text-[#bcb6a6]">Подсказка для модели</label>
											<textarea
												id="f-hint"
												bind:value={f.hint}
												rows="3"
												maxlength="400"
												class="mt-1.5 block w-full resize-y rounded-lg border border-[#26313a] bg-[#070a0e] px-3 py-2 text-[13px] leading-relaxed text-[#f2ecdd] transition focus:border-[#a9bb95] focus:outline-none"
											></textarea>
											<p class="mt-1.5 text-[11px] text-[#8a8576]">Что именно вытаскивать из дневника. Попадает в промпт рядом с ключом раздела.</p>
										</div>

										<div class="grid gap-5 sm:grid-cols-2">
											<div>
												<span class="block text-[12px] text-[#bcb6a6]">Где показывать</span>
												<div class="mt-1.5 inline-flex rounded-lg border border-[#26313a] bg-[#070a0e] p-0.5" role="group" aria-label="Где показывать раздел">
													<button
														type="button"
														onclick={() => (f.place = 'main')}
														aria-pressed={f.place === 'main'}
														class="min-h-9 rounded-md px-3 text-[12px] transition {f.place === 'main' ? 'bg-[#a9bb95]/20 text-[#dcebc8]' : 'text-[#a49e8e] hover:text-[#f2ecdd]'} max-sm:min-h-10"
													>
														Основной
													</button>
													<button
														type="button"
														onclick={() => (f.place = 'extra')}
														aria-pressed={f.place === 'extra'}
														class="min-h-9 rounded-md px-3 text-[12px] transition {f.place === 'extra' ? 'bg-[#a9bb95]/20 text-[#dcebc8]' : 'text-[#a49e8e] hover:text-[#f2ecdd]'} max-sm:min-h-10"
													>
														Прочее
													</button>
												</div>
												<p class="mt-1.5 text-[11px] text-[#8a8576]">Основной блок виден сразу, «прочее» — под раскрывающимся списком.</p>
											</div>

											{#if f.kind === 'list'}
												<div>
													<label for="f-max" class="block text-[12px] text-[#bcb6a6]">Максимум пунктов</label>
													<div class="mt-1.5 inline-flex items-center rounded-lg border border-[#26313a] bg-[#070a0e]">
														<button
															type="button"
															onclick={() => stepMax(f, -1)}
															disabled={f.max <= 1}
															aria-label="Уменьшить максимум"
															class="grid size-9 place-items-center rounded-l-lg text-[#bcb6a6] transition hover:text-[#f2ecdd] disabled:opacity-30 max-sm:size-10"
														>
															<Minus size={14} aria-hidden="true" />
														</button>
														<input
															id="f-max"
															type="number"
															min="1"
															max="12"
															bind:value={f.max}
															class="h-9 w-11 border-x border-[#26313a] bg-transparent text-center text-[13px] tabular-nums text-[#f2ecdd] focus:outline-none max-sm:h-10 [appearance:textfield] [&::-webkit-inner-spin-button]:appearance-none [&::-webkit-outer-spin-button]:appearance-none"
														/>
														<button
															type="button"
															onclick={() => stepMax(f, 1)}
															disabled={f.max >= 12}
															aria-label="Увеличить максимум"
															class="grid size-9 place-items-center rounded-r-lg text-[#bcb6a6] transition hover:text-[#f2ecdd] disabled:opacity-30 max-sm:size-10"
														>
															<Plus size={14} aria-hidden="true" />
														</button>
													</div>
													<p class="mt-1.5 text-[11px] text-[#8a8576]">Сколько пунктов оставить в ответе модели.</p>
												</div>
											{/if}
										</div>

										{#if f.key === 'summary'}
											<p class="rounded-lg bg-[#10161c] px-3 py-2.5 text-[12px] leading-relaxed text-[#a49e8e]">
												Обязательный раздел: сводка есть в каждом дне, отключить её нельзя.
											</p>
										{:else if f.key === 'tasks'}
											<p class="rounded-lg bg-[#10161c] px-3 py-2.5 text-[12px] leading-relaxed text-[#a49e8e]">
												Пункты этого раздела показываются с чекбоксами: отметка хранится в базе и переживает перезагрузку.
											</p>
										{:else if f.kind === 'mood'}
											<p class="rounded-lg bg-[#10161c] px-3 py-2.5 text-[12px] leading-relaxed text-[#a49e8e]">
												Модель возвращает настроение одним словом и энергию от 1 до 5; подсказка задаёт формулировку.
											</p>
										{:else if f.kind === 'text'}
											<p class="rounded-lg bg-[#10161c] px-3 py-2.5 text-[12px] leading-relaxed text-[#a49e8e]">
												Одна строка текста; у цитаты кавычки по краям убираются автоматически.
											</p>
										{/if}

										{#if !isCore(f)}
											<div class="flex flex-wrap items-center justify-between gap-3 border-t border-[#26313a] pt-4">
												<p class="text-[11px] text-[#8a8576]">Удаление применится после сохранения.</p>
												<button
													type="button"
													onclick={() => removeField(sel as number)}
													class="inline-flex items-center gap-1.5 rounded-lg border border-[#e08a78]/40 px-3 py-1.5 text-[12px] text-[#e08a78] transition hover:bg-[#e08a78]/10 max-sm:min-h-10"
												>
													<Trash2 size={14} aria-hidden="true" /> Удалить раздел
												</button>
											</div>
										{/if}
									</div>
								</div>
							{/each}
						{:else}
							<p class="py-16 text-center text-[12px] text-[#8a8576]">Выбери раздел слева, чтобы его настроить.</p>
						{/if}
					</div>
				</div>
			{:else if cfg && tab === 'prompts'}
				<div class="h-full min-h-0 overflow-y-auto px-4 py-4 sm:px-6 sm:py-5">
					<div class="mx-auto max-w-2xl">
						<div class="inline-flex flex-wrap gap-1 rounded-lg border border-[#26313a] bg-[#070a0e] p-1" role="tablist" aria-label="Какой промпт редактировать">
							{#each PROMPT_TABS as p (p.key)}
								<button
									type="button"
									role="tab"
									aria-selected={promptKey === p.key}
									onclick={() => {
										promptKey = p.key;
										showPreview = false;
										previewErr = '';
									}}
									class="min-h-9 rounded-md px-3 text-[12px] transition max-sm:min-h-10 {promptKey === p.key ? 'bg-[#131a20] text-[#f2ecdd]' : 'text-[#a49e8e] hover:text-[#f2ecdd]'}"
								>
									{p.label}
								</button>
							{/each}
						</div>

						<p class="mt-3 text-[12px] leading-relaxed text-[#a49e8e]">{activePrompt.desc}</p>

						<div class="mt-3 flex flex-wrap items-center justify-between gap-2">
							<p class="text-[11px] leading-relaxed text-[#8a8576]">
								Вставки
								<code class="rounded bg-[#10161c] px-1 py-0.5 text-[#bcb6a6]">{'{fields}'}</code>
								и
								<code class="rounded bg-[#10161c] px-1 py-0.5 text-[#bcb6a6]">{'{schema}'}</code>
								подставляются из структуры.
							</p>
							<div class="flex flex-wrap gap-1.5">
								<button
									type="button"
									onclick={() => insertToken('{fields}')}
									class="min-h-8 rounded-md border border-[#26313a] px-2 text-[11px] text-[#bcb6a6] transition hover:border-[#a9bb95]/50 hover:text-[#f2ecdd] max-sm:min-h-10"
								>
									+ {'{fields}'}
								</button>
								<button
									type="button"
									onclick={() => insertToken('{schema}')}
									class="min-h-8 rounded-md border border-[#26313a] px-2 text-[11px] text-[#bcb6a6] transition hover:border-[#a9bb95]/50 hover:text-[#f2ecdd] max-sm:min-h-10"
								>
									+ {'{schema}'}
								</button>
							</div>
						</div>

						<label for="prompt-area" class="sr-only">Текст промпта: {activePrompt.label}</label>
						<textarea
							bind:this={promptEl}
							id="prompt-area"
							bind:value={cfg.prompts[promptKey]}
							rows={activePrompt.rows}
							maxlength="8000"
							spellcheck="false"
							class="mt-2 block w-full resize-y rounded-lg border border-[#26313a] bg-[#070a0e] px-3 py-2.5 font-mono text-[12px] leading-relaxed text-[#f2ecdd] transition focus:border-[#a9bb95] focus:outline-none"
						></textarea>
						<div class="mt-1.5 flex items-center justify-between gap-3 text-[11px] text-[#8a8576]">
							<span>Без {'{fields}'} и {'{schema}'} сохранение не пройдёт.</span>
							<span class="tabular-nums">{(cfg.prompts[promptKey] ?? '').length} / 8000</span>
						</div>

						<div class="mt-3 flex flex-wrap items-center gap-2">
							<button
								type="button"
								onclick={loadPreview}
								disabled={previewBusy}
								class="inline-flex min-h-9 items-center gap-1.5 rounded-lg border border-[#26313a] px-3 py-1.5 text-[12px] text-[#f2ecdd] transition hover:border-[#a9bb95]/50 disabled:opacity-50 max-sm:min-h-10"
							>
								{#if previewBusy}
									<LoaderCircle size={14} class="animate-spin" aria-hidden="true" />
								{:else}
									<Eye size={14} aria-hidden="true" />
								{/if}
								Показать итоговый запрос
							</button>
							<button
								type="button"
								onclick={resetPrompt}
								class="inline-flex min-h-9 items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-[12px] text-[#bcb6a6] transition hover:text-[#f2ecdd] max-sm:min-h-10"
							>
								<RotateCcw size={13} aria-hidden="true" /> Вернуть стандартный
							</button>
						</div>

						{#if showPreview}
							<div class="mt-3 rounded-lg border border-[#26313a] bg-[#070a0e]">
								<div class="flex items-center justify-between border-b border-[#26313a] px-3 py-2">
									<span class="text-[11px] uppercase tracking-[0.12em] text-[#8a8576]">Итоговый запрос · {activePrompt.label}</span>
									<button
										type="button"
										onclick={() => (showPreview = false)}
										aria-label="Скрыть предпросмотр"
										class="grid size-7 place-items-center rounded text-[#a49e8e] hover:text-[#f2ecdd] max-sm:size-10"
									>
										<X size={14} aria-hidden="true" />
									</button>
								</div>
								{#if previewErr}
									<p role="alert" class="px-3 py-3 text-[12px] text-[#e08a78]">{previewErr}</p>
								{:else if preview}
									<pre class="max-h-72 overflow-auto whitespace-pre-wrap px-3 py-2.5 font-mono text-[11px] leading-relaxed text-[#bcb6a6]">{preview[promptKey]}</pre>
								{/if}
							</div>
						{/if}
					</div>
				</div>
			{/if}
		</div>

		<!-- footer -->
		<div class="shrink-0 border-t border-[#26313a] px-4 py-3 sm:px-6 sm:py-4">
			{#if error}
				<p role="alert" class="mb-3 rounded-lg border border-[#e2674c]/40 bg-[#e2674c]/10 px-3 py-2 text-[12px] text-[#e08a78]">{error}</p>
			{/if}
			<div class="grid grid-cols-2 gap-2 sm:flex sm:flex-wrap sm:items-center">
				{#if statusText}
					<span class="col-span-2 text-[11px] sm:mr-auto {dirty ? 'text-[#d9a441]' : 'text-[#8a8576]'}">{statusText}</span>
				{:else}
					<span class="hidden sm:mr-auto sm:block"></span>
				{/if}
				<button
					type="button"
					onclick={onclose}
					disabled={!!saving}
					class="min-h-10 justify-self-start rounded-lg px-3 py-1.5 text-[12px] text-[#bcb6a6] transition hover:text-[#f2ecdd] disabled:opacity-40 sm:min-h-9"
				>
					Отмена
				</button>
				<button
					type="button"
					onclick={() => save(false)}
					disabled={!!saving || loading || !cfg}
					class="min-h-10 rounded-lg bg-[#a9bb95] px-3.5 py-1.5 text-[12px] font-medium text-[#0b0f13] transition hover:bg-[#bccfa8] disabled:opacity-50 sm:min-h-9"
				>
					{saving === 'save' ? 'Сохраняю…' : 'Сохранить'}
				</button>
				<button
					type="button"
					onclick={() => save(true)}
					disabled={!!saving || loading || !cfg}
					title="Сохранить настройки и заново собрать итоги выбранного дня"
					class="col-span-2 min-h-10 rounded-lg border border-[#26313a] px-3 py-1.5 text-[12px] text-[#f2ecdd] transition hover:border-[#a9bb95]/50 disabled:opacity-50 sm:col-span-1 sm:min-h-9"
				>
					{saving === 'rebuild' ? 'Сохраняю…' : 'Сохранить и пересобрать'}
				</button>
			</div>
		</div>
	</div>
</div>
