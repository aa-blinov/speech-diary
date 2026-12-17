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
	type LlmStatus = {
		key_set: boolean;
		key_source: string;
		model: string;
		selected_model: string;
		models: string[];
		default_models: string[];
		base: string;
	};

	let { day, onclose }: { day: string; onclose: () => void } = $props();

	let cfg = $state<Config | null>(null);
	let defaults = $state<Config | null>(null);
	let coreKeys = $state<Set<string>>(new Set());
	let tab = $state<'structure' | 'prompts' | 'llm'>('structure');
	let llm = $state<LlmStatus | null>(null);
	let llmModel = $state('');
	let llmKey = $state('');
	let llmModels = $state<string[]>([]);
	let llmModelsLoaded = $state(false);
	let llmModelsBusy = $state(false);
	let llmModelsErr = $state('');
	let llmCheckBusy = $state(false);
	let llmCheckOk = $state('');
	let llmCheckErr = $state('');
	let llmClearKey = $state(false);
	let savedLlm = $state<{ model: string; key_set: boolean; source: string }>({
		model: '',
		key_set: false,
		source: ''
	});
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
	let narrow = $state(false);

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

	const llmDirty = $derived(
		llmModel !== savedLlm.model || !!llmKey.trim() || llmClearKey
	);
	const dirty = $derived(!!cfg && (JSON.stringify(cfg) !== savedSnapshot || llmDirty));
	const statusText = $derived(notice || (dirty ? 'Есть несохранённые изменения' : ''));
	const activePrompt = $derived(PROMPT_TABS.find((p) => p.key === promptKey) ?? PROMPT_TABS[0]);
	const modelOptions = $derived(
		Array.from(new Set([...(llmModels ?? []), ...(llm?.models ?? []), llmModel].filter(Boolean)))
	);

	function keySourceLabel(source?: string) {
		if (source === 'settings') return 'сохранён в настройках';
		if (source === 'config') return 'из config.local.json';
		if (source === 'env') return 'из переменной окружения';
		if (source === 'auth') return 'из входа OpenCode';
		return 'не задан';
	}

	async function loadModels() {
		if (llmModelsBusy) return;
		llmModelsBusy = true;
		llmModelsErr = '';
		try {
			const body: Record<string, string> = {};
			if (llmKey.trim()) body.key = llmKey.trim();
			const r = await fetch('/api/llm/models', {
				method: 'POST',
				headers: { 'Content-Type': 'application/json' },
				body: JSON.stringify(body)
			});
			const res = await r.json().catch(() => ({}));
			if (!r.ok || !res.ok) throw new Error(res.error || 'Не удалось получить модели');
			llmModels = Array.isArray(res.models) ? res.models : [];
			llmModelsLoaded = true;
			if (!llmModel) llmModel = llm?.model || llmModels[0] || '';
		} catch (e) {
			llmModelsErr = e instanceof Error ? e.message : 'Не удалось получить модели';
		} finally {
			llmModelsBusy = false;
		}
	}

	async function checkLlm() {
		if (llmCheckBusy) return;
		llmCheckBusy = true;
		llmCheckOk = '';
		llmCheckErr = '';
		try {
			const body: Record<string, string> = {};
			if (llmModel) body.model = llmModel;
			if (llmKey.trim()) body.key = llmKey.trim();
			const r = await fetch('/api/llm/check', {
				method: 'POST',
				headers: { 'Content-Type': 'application/json' },
				body: JSON.stringify(body)
			});
			const res = await r.json().catch(() => ({}));
			if (!r.ok || !res.ok) throw new Error(res.error || 'Проверка не прошла');
			if (res.llm) llm = res.llm;
			llmCheckOk = `Модель ${res.model} ответила за ${res.sec} с`;
		} catch (e) {
			llmCheckErr = e instanceof Error ? e.message : 'Проверка не прошла';
		} finally {
			llmCheckBusy = false;
		}
	}

	async function removeSavedToken() {
		llmModelsErr = '';
		llmCheckOk = '';
		llmCheckErr = '';
		error = '';
		try {
			const r = await fetch('/api/settings', {
				method: 'POST',
				headers: { 'Content-Type': 'application/json' },
				body: JSON.stringify({ llm: { key: '' } })
			});
			const res = await r.json().catch(() => ({}));
			if (!r.ok || !res.ok) throw new Error(res.error || 'Не удалось убрать токен');
			if (res.llm) llm = res.llm;
			llmKey = '';
			llmClearKey = false;
			if (llm) {
				savedLlm = { model: llm.model, key_set: llm.key_set, source: llm.key_source };
			}
			notice = 'Сохранённый токен убран';
		} catch (e) {
			error = e instanceof Error ? e.message : 'Не удалось убрать токен';
		}
	}

	function openTab(next: 'structure' | 'prompts' | 'llm') {
		tab = next;
		if (next === 'llm' && !llmModelsLoaded && !llmModelsBusy && llm?.key_set) {
			void loadModels();
		}
	}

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
		llm = d.llm ?? null;
		llmModel = llm?.model ?? '';
		llmModels = llm?.models ?? [];
		savedLlm = { model: llm?.model ?? '', key_set: !!llm?.key_set, source: llm?.key_source ?? 'none' };
		llmKey = '';
		llmClearKey = false;
		llmModelsErr = '';
		llmCheckOk = '';
		llmCheckErr = '';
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
	});

	// separate from the async onMount above: only a sync effect can return a cleanup
	$effect(() => {
		const onResize = () => {
			syncNarrow();
			if (!narrow && sel === null && cfg) sel = 0;
		};
		window.addEventListener('resize', onResize);
		return () => window.removeEventListener('resize', onResize);
	});

	// the page behind must not scroll under the dialog (a phone shows it full-screen)
	$effect(() => {
		const prev = document.body.style.overflow;
		document.body.style.overflow = 'hidden';
		return () => {
			document.body.style.overflow = prev;
		};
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
			const payload: Record<string, unknown> = { config: buildPayload() };
			if (llmDirty) {
				const llmReq: Record<string, string> = {};
				if (llmModel !== savedLlm.model) llmReq.model = llmModel;
				if (llmKey.trim()) llmReq.key = llmKey.trim();
				else if (llmClearKey) llmReq.key = '';
				payload.llm = llmReq;
			}
			const r = await fetch('/api/settings', {
				method: 'POST',
				headers: { 'Content-Type': 'application/json' },
				body: JSON.stringify(payload)
			});
			const res = await r.json().catch(() => ({}));
			if (!r.ok || !res.ok) throw new Error(res.error || 'Не удалось сохранить настройки');
			cfg = JSON.parse(JSON.stringify(res.config));
			savedSnapshot = JSON.stringify(cfg);
			preview = res.preview ?? preview;
			if (res.llm) {
				llm = res.llm;
				llmModel = res.llm.model;
				savedLlm = { model: res.llm.model, key_set: !!res.llm.key_set, source: res.llm.key_source };
				llmKey = '';
				llmClearKey = false;
			}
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
	class="anim-fade fixed inset-0 z-50 flex items-start justify-center bg-black/70 sm:p-6"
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
		class="flex h-dvh w-full max-w-4xl flex-col bg-surface text-paper shadow-[0_24px_60px_-12px_rgba(0,0,0,0.7)] outline-none sm:h-[min(760px,calc(100dvh-3rem))] sm:rounded-2xl sm:border sm:border-line"
	>
		<!-- header -->
		<div class="flex shrink-0 items-start gap-3 px-4 pb-2 pt-3 sm:px-6 sm:pb-3 sm:pt-5">
			<div class="min-w-0 flex-1">
				<h2 class="font-serif text-[19px] font-medium tracking-[-0.01em]">Настройки итогов</h2>
				<p class="mt-0.5 text-[13px] leading-snug text-muted">Что вытаскивать из дня и какими словами просить это у модели.</p>
			</div>
			<button
				type="button"
				onclick={onclose}
				disabled={!!saving}
				aria-label="Закрыть настройки"
				class="icon-btn -mr-1.5"
			>
				<X size={17} aria-hidden="true" />
			</button>
		</div>

		<!-- main tabs -->
		<div class="no-scrollbar flex shrink-0 gap-5 overflow-x-auto border-b border-line px-4 text-[14px] sm:gap-6 sm:px-6" role="tablist" aria-label="Разделы настроек">
			<button
				type="button"
				role="tab"
				aria-selected={tab === 'structure'}
				onclick={() => openTab('structure')}
				class="-mb-px inline-flex min-h-11 shrink-0 items-center whitespace-nowrap border-b-2 px-0.5 font-medium transition-colors sm:min-h-10 {tab === 'structure' ? 'border-ember text-paper' : 'border-transparent text-muted hover:text-paper'}"
			>
				Структура и вывод
			</button>
			<button
				type="button"
				role="tab"
				aria-selected={tab === 'prompts'}
				onclick={() => openTab('prompts')}
				class="-mb-px inline-flex min-h-11 shrink-0 items-center whitespace-nowrap border-b-2 px-0.5 font-medium transition-colors sm:min-h-10 {tab === 'prompts' ? 'border-ember text-paper' : 'border-transparent text-muted hover:text-paper'}"
			>
				Промпты
			</button>
			<button
				type="button"
				role="tab"
				aria-selected={tab === 'llm'}
				onclick={() => openTab('llm')}
				class="-mb-px inline-flex min-h-11 shrink-0 items-center whitespace-nowrap border-b-2 px-0.5 font-medium transition-colors sm:min-h-10 {tab === 'llm' ? 'border-ember text-paper' : 'border-transparent text-muted hover:text-paper'}"
			>
				Модель и токен
			</button>
		</div>

		<!-- body -->
		<div class="min-h-0 flex-1 overflow-hidden">
			{#if loading}
				<div class="flex items-center justify-center gap-2 px-6 py-16 text-[14px] text-muted">
					<LoaderCircle size={15} class="animate-spin" aria-hidden="true" /> Загружаю настройки…
				</div>
			{:else if cfg && tab === 'structure'}
				<div class="grid h-full min-h-0 grid-rows-[minmax(0,1fr)] sm:grid-cols-[280px_minmax(0,1fr)]">
					<!-- section list -->
					<aside class="flex min-h-0 flex-col border-line max-sm:h-full sm:border-r {narrow && sel !== null ? 'hidden' : ''}">
						<div class="min-h-0 flex-1 overflow-y-auto px-3 py-3 sm:px-4">
							<div class="mb-2 flex items-baseline justify-between px-1">
								<span class="text-[13px] font-semibold text-muted">Разделы</span>
								<span class="text-[12px] tabular-nums text-faint">{cfg.fields.length}</span>
							</div>
							<ul class="space-y-0.5">
								{#each cfg.fields as f, i}
									<li>
										<div
											class="flex items-center gap-1 rounded-xl transition-colors {sel === i ? 'bg-raised shadow-[inset_0_0_0_1px_var(--color-line)]' : 'hover:bg-raised/60'}"
										>
											<button
												type="button"
												onclick={() => selectField(i)}
												aria-current={sel === i ? 'true' : undefined}
												class="flex min-h-12 min-w-0 flex-1 items-center rounded-xl px-3 py-1.5 text-left"
											>
												<span class="min-w-0 flex-1">
													<span class="block truncate text-[14px] {f.enabled ? 'text-paper' : 'text-faint'}">
														{f.label || 'Без названия'}
													</span>
													<span class="mt-0.5 block truncate text-[12px] text-faint">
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
												class="relative mr-2 h-5 w-9 shrink-0 rounded-full border transition-colors disabled:cursor-not-allowed disabled:opacity-60 {f.enabled ? 'border-sage/60 bg-sage/30' : 'border-line bg-raised'}"
											>
												<span
													class="absolute left-0.5 top-0.5 size-3.5 rounded-full transition-transform {f.enabled ? 'translate-x-4 bg-sage-hi' : 'translate-x-0 bg-[#6b6558]'}"
												></span>
											</button>
										</div>
									</li>
								{/each}
							</ul>
						</div>
						<div class="shrink-0 space-y-1 border-t border-line p-3 sm:p-4">
							<button
								type="button"
								onclick={addField}
								class="btn btn-outline w-full border-dashed"
							>
								<Plus size={14} aria-hidden="true" /> Добавить раздел
							</button>
							<button
								type="button"
								onclick={resetFields}
								class="btn btn-sm btn-ghost w-full"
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
											class="btn btn-sm btn-ghost -ml-3 mb-2"
										>
											<ChevronLeft size={15} aria-hidden="true" /> Все разделы
										</button>
									{/if}

									<div class="flex items-start justify-between gap-3">
										<div class="min-w-0">
											<div class="flex flex-wrap items-center gap-2">
												<h3 class="truncate text-[15px] text-paper">{f.label || 'Без названия'}</h3>
												<span class="rounded-full border border-line px-2 py-0.5 text-[11px] text-muted">
													{kindLabel(f.kind)}
												</span>
												{#if !isCore(f)}
													<span class="rounded-full bg-sage/15 px-2 py-0.5 text-[11px] text-sage-hi">свой</span>
												{/if}
											</div>
											<p class="mt-1 text-[12px] text-faint">
												ключ в JSON: <code class="text-paper-2">{f.key}</code>
											</p>
										</div>
										<div class="flex shrink-0 items-center gap-0.5">
											<button
												type="button"
												onclick={() => moveField(sel as number, -1)}
												disabled={sel === 0}
												aria-label="Поднять раздел выше"
												title="Выше"
												class="icon-btn"
											>
												<ArrowUp size={16} aria-hidden="true" />
											</button>
											<button
												type="button"
												onclick={() => moveField(sel as number, 1)}
												disabled={sel === cfg.fields.length - 1}
												aria-label="Опустить раздел ниже"
												title="Ниже"
												class="icon-btn"
											>
												<ArrowDown size={16} aria-hidden="true" />
											</button>
										</div>
									</div>

									<div class="mt-5 space-y-5">
										<div>
											<label for="f-label" class="block text-[13px] text-paper-2">Название</label>
											<input
												id="f-label"
												type="text"
												bind:value={f.label}
												maxlength="40"
												class="field mt-1.5"
											/>
										</div>

										{#if !isCore(f)}
											<div>
												<label for="f-key" class="block text-[13px] text-paper-2">Ключ в JSON</label>
												<input
													id="f-key"
													type="text"
													bind:value={f.key}
													maxlength="32"
													spellcheck="false"
													autocomplete="off"
													class="field mt-1.5 font-mono"
												/>
												<p class="mt-1.5 text-[12px] text-faint">Латиница, цифры и подчёркивание, например gratitude.</p>
											</div>
										{/if}

										<div>
											<label for="f-hint" class="block text-[13px] text-paper-2">Подсказка для модели</label>
											<textarea
												id="f-hint"
												bind:value={f.hint}
												rows="3"
												maxlength="400"
												class="field mt-1.5 resize-y"
											></textarea>
											<p class="mt-1.5 text-[12px] text-faint">Что именно вытаскивать из дневника. Попадает в промпт рядом с ключом раздела.</p>
										</div>

										<div class="grid gap-5 sm:grid-cols-2">
											<div>
												<span class="block text-[13px] text-paper-2">Где показывать</span>
												<div class="mt-1.5 inline-flex rounded-lg border border-line bg-night p-0.5" role="group" aria-label="Где показывать раздел">
													<button
														type="button"
														onclick={() => (f.place = 'main')}
														aria-pressed={f.place === 'main'}
														class="min-h-9 rounded-md px-3 text-[13px] transition {f.place === 'main' ? 'bg-sage/20 text-sage-hi' : 'text-muted hover:text-paper'} max-sm:min-h-10"
													>
														Основной
													</button>
													<button
														type="button"
														onclick={() => (f.place = 'extra')}
														aria-pressed={f.place === 'extra'}
														class="min-h-9 rounded-md px-3 text-[13px] transition {f.place === 'extra' ? 'bg-sage/20 text-sage-hi' : 'text-muted hover:text-paper'} max-sm:min-h-10"
													>
														Прочее
													</button>
												</div>
												<p class="mt-1.5 text-[12px] text-faint">Основной блок виден сразу, «прочее» — под раскрывающимся списком.</p>
											</div>

											{#if f.kind === 'list'}
												<div>
													<label for="f-max" class="block text-[13px] text-paper-2">Максимум пунктов</label>
													<div class="mt-1.5 inline-flex items-center rounded-lg border border-line bg-night">
														<button
															type="button"
															onclick={() => stepMax(f, -1)}
															disabled={f.max <= 1}
															aria-label="Уменьшить максимум"
															class="grid size-9 place-items-center rounded-l-lg text-paper-2 transition hover:text-paper disabled:opacity-30 max-sm:size-10"
														>
															<Minus size={14} aria-hidden="true" />
														</button>
														<input
															id="f-max"
															type="number"
															min="1"
															max="12"
															bind:value={f.max}
															class="h-9 w-11 border-x border-line bg-transparent text-center text-[14px] tabular-nums text-paper focus:outline-none max-sm:h-10 [appearance:textfield] [&::-webkit-inner-spin-button]:appearance-none [&::-webkit-outer-spin-button]:appearance-none"
														/>
														<button
															type="button"
															onclick={() => stepMax(f, 1)}
															disabled={f.max >= 12}
															aria-label="Увеличить максимум"
															class="grid size-9 place-items-center rounded-r-lg text-paper-2 transition hover:text-paper disabled:opacity-30 max-sm:size-10"
														>
															<Plus size={14} aria-hidden="true" />
														</button>
													</div>
													<p class="mt-1.5 text-[12px] text-faint">Сколько пунктов оставить в ответе модели.</p>
												</div>
											{/if}
										</div>

										{#if f.key === 'summary'}
											<p class="rounded-lg bg-raised/70 px-3 py-2.5 text-[13px] leading-relaxed text-muted">
												Обязательный раздел: сводка есть в каждом дне, отключить её нельзя.
											</p>
										{:else if f.key === 'tasks'}
											<p class="rounded-lg bg-raised/70 px-3 py-2.5 text-[13px] leading-relaxed text-muted">
												Пункты этого раздела показываются с чекбоксами: отметка хранится в базе и переживает перезагрузку.
											</p>
										{:else if f.kind === 'mood'}
											<p class="rounded-lg bg-raised/70 px-3 py-2.5 text-[13px] leading-relaxed text-muted">
												Модель возвращает настроение одним словом и энергию от 1 до 5; подсказка задаёт формулировку.
											</p>
										{:else if f.kind === 'text'}
											<p class="rounded-lg bg-raised/70 px-3 py-2.5 text-[13px] leading-relaxed text-muted">
												Одна строка текста; у цитаты кавычки по краям убираются автоматически.
											</p>
										{/if}

										{#if !isCore(f)}
											<div class="flex flex-wrap items-center justify-between gap-3 border-t border-line pt-4">
												<p class="text-[12px] text-faint">Удаление применится после сохранения.</p>
												<button
													type="button"
													onclick={() => removeField(sel as number)}
													class="btn btn-danger"
												>
													<Trash2 size={14} aria-hidden="true" /> Удалить раздел
												</button>
											</div>
										{/if}
									</div>
								</div>
							{/each}
						{:else}
							<p class="py-16 text-center text-[14px] text-muted">Выбери раздел слева, чтобы его настроить.</p>
						{/if}
					</div>
				</div>
			{:else if cfg && tab === 'prompts'}
				<div class="h-full min-h-0 overflow-y-auto px-4 py-4 sm:px-6 sm:py-5">
					<div class="mx-auto max-w-2xl">
						<div class="inline-flex flex-wrap gap-1 rounded-lg border border-line bg-night p-1" role="tablist" aria-label="Какой промпт редактировать">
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
									class="min-h-9 rounded-md px-3 text-[13px] transition max-sm:min-h-10 {promptKey === p.key ? 'bg-raised text-paper' : 'text-muted hover:text-paper'}"
								>
									{p.label}
								</button>
							{/each}
						</div>

						<p class="mt-3 text-[13px] leading-relaxed text-muted">{activePrompt.desc}</p>

						<div class="mt-3 flex flex-wrap items-center justify-between gap-2">
							<p class="text-[12px] leading-relaxed text-faint">
								Вставки
								<code class="rounded bg-raised/70 px-1 py-0.5 text-paper-2">{'{fields}'}</code>
								и
								<code class="rounded bg-raised/70 px-1 py-0.5 text-paper-2">{'{schema}'}</code>
								подставляются из структуры.
							</p>
							<div class="flex flex-wrap gap-1.5">
								<button
									type="button"
									onclick={() => insertToken('{fields}')}
									class="chip font-mono"
								>
									+ {'{fields}'}
								</button>
								<button
									type="button"
									onclick={() => insertToken('{schema}')}
									class="chip font-mono"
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
							class="field mt-2 resize-y font-mono text-[13px]"
						></textarea>
						<div class="mt-1.5 flex items-center justify-between gap-3 text-[12px] text-faint">
							<span>Без {'{fields}'} и {'{schema}'} сохранение не пройдёт.</span>
							<span class="tabular-nums">{(cfg.prompts[promptKey] ?? '').length} / 8000</span>
						</div>

						<div class="mt-3 flex flex-wrap items-center gap-2">
							<button
								type="button"
								onclick={loadPreview}
								disabled={previewBusy}
								class="btn btn-outline"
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
								class="btn btn-ghost"
							>
								<RotateCcw size={13} aria-hidden="true" /> Вернуть стандартный
							</button>
						</div>

						{#if showPreview}
							<div class="mt-3 rounded-lg border border-line bg-night">
								<div class="flex items-center justify-between border-b border-line px-3 py-2">
									<span class="text-[13px] font-semibold text-muted">Итоговый запрос · {activePrompt.label}</span>
									<button
										type="button"
										onclick={() => (showPreview = false)}
										aria-label="Скрыть предпросмотр"
										class="icon-btn icon-btn-sm -my-1 -mr-1.5"
									>
										<X size={14} aria-hidden="true" />
									</button>
								</div>
								{#if previewErr}
									<p role="alert" class="px-3 py-3 text-[13px] text-rose">{previewErr}</p>
								{:else if preview}
									<pre class="max-h-72 overflow-auto whitespace-pre-wrap px-3 py-2.5 font-mono text-[12px] leading-relaxed text-paper-2">{preview[promptKey]}</pre>
								{/if}
							</div>
						{/if}
					</div>
				</div>
			{:else if cfg && tab === 'llm'}
				<div class="h-full overflow-y-auto px-4 py-4 sm:px-6">
					<div class="max-w-2xl space-y-6">
						<section>
							<h3 class="text-[14px] font-medium text-paper">Токен OpenCode Go</h3>
							<p class="mt-1 text-[13px] leading-relaxed text-muted">
								Сейчас: {llm?.key_set ? `токен ${keySourceLabel(llm?.key_source)}` : 'токен не задан'}. Токен хранится в
								diary.db и не показывается после сохранения; пустое поле оставляет текущий.
							</p>
							<label class="mt-3 block text-[13px] font-semibold text-muted" for="llm-key">Новый токен</label>
							<input
								id="llm-key"
								type="password"
								autocomplete="off"
								spellcheck="false"
								bind:value={llmKey}
								oninput={() => {
									llmClearKey = false;
									llmCheckOk = '';
									llmCheckErr = '';
								}}
								placeholder={llm?.key_set ? 'вставь новый токен, чтобы заменить' : 'вставь токен из opencode.ai/console'}
								class="field mt-1.5"
							/>
							<div class="mt-2.5 flex flex-wrap items-center gap-2">
								<button
									type="button"
									onclick={loadModels}
									disabled={llmModelsBusy}
									class="btn btn-sage"
								>
									{#if llmModelsBusy}<LoaderCircle size={14} class="animate-spin" aria-hidden="true" /> Получаю…{:else}Получить модели{/if}
								</button>
								{#if llm?.key_source === 'settings'}
									<button
										type="button"
										onclick={removeSavedToken}
										disabled={llmModelsBusy}
										class="btn btn-outline"
									>
										Убрать сохранённый токен
									</button>
								{/if}
							</div>
							{#if llmModelsErr}
								<p role="alert" class="notice notice-error mt-2">{llmModelsErr}</p>
							{/if}
							{#if llmModelsLoaded}
								<p class="mt-2 text-[12px] text-faint">Gateway вернул моделей: {llmModels.length}</p>
							{/if}
						</section>

						<section>
							<label class="block text-[14px] font-medium text-paper" for="llm-model">Модель для итогов</label>
							<p class="mt-1 text-[13px] leading-relaxed text-muted">
								Выбранная модель пробуется первой; если она не ответит или вернёт пустой ответ, сработают резервные.
							</p>
							<select
								id="llm-model"
								bind:value={llmModel}
								onchange={() => {
									llmCheckOk = '';
									llmCheckErr = '';
								}}
								class="field mt-2"
							>
								{#each modelOptions as m (m)}
									<option value={m}>{m}</option>
								{/each}
							</select>
							<div class="mt-2.5 flex flex-wrap items-center gap-2">
								<button
									type="button"
									onclick={checkLlm}
									disabled={llmCheckBusy || llmModelsBusy}
									class="btn btn-sage"
								>
									{#if llmCheckBusy}<LoaderCircle size={14} class="animate-spin" aria-hidden="true" /> Проверяю…{:else}Проверить LLM{/if}
								</button>
								{#if llmCheckOk}
									<span class="text-[13px] text-sage">{llmCheckOk}</span>
								{/if}
							</div>
							{#if llmCheckErr}
								<p role="alert" class="notice notice-error mt-2">{llmCheckErr}</p>
							{/if}
							<p class="mt-2 text-[12px] leading-relaxed text-faint">
								Резервная цепочка: {(llm?.default_models ?? []).filter((m) => m !== llmModel).join(', ') || '—'}
							</p>
						</section>
					</div>
				</div>
			{/if}
		</div>

		<!-- footer -->
		<div class="shrink-0 border-t border-line px-4 pb-[max(0.75rem,env(safe-area-inset-bottom))] pt-3 sm:px-6 sm:py-4">
			{#if error}
				<p role="alert" class="notice notice-error mb-3">{error}</p>
			{/if}
			<div class="grid grid-cols-2 gap-2 sm:flex sm:flex-wrap sm:items-center">
				{#if statusText}
					<span class="col-span-2 flex items-center gap-2 text-[13px] sm:mr-auto {dirty ? 'text-amber' : 'text-muted'}" role="status">{#if dirty && !notice}<span class="size-1.5 rounded-full bg-amber" aria-hidden="true"></span>{/if}{statusText}</span>
				{:else}
					<span class="hidden sm:mr-auto sm:block"></span>
				{/if}
				<button
					type="button"
					onclick={onclose}
					disabled={!!saving}
					class="btn btn-ghost max-sm:order-2"
				>
					Отмена
				</button>
				<button
					type="button"
					onclick={() => save(false)}
					disabled={!!saving || loading || !cfg}
					class="btn btn-primary max-sm:order-3"
				>
					{saving === 'save' ? 'Сохраняю…' : 'Сохранить'}
				</button>
				<button
					type="button"
					onclick={() => save(true)}
					disabled={!!saving || loading || !cfg}
					title="Сохранить настройки и заново собрать итоги выбранного дня"
					class="btn btn-outline max-sm:order-1 max-sm:col-span-2"
				>
					{saving === 'rebuild' ? 'Сохраняю…' : 'Сохранить и пересобрать'}
				</button>
			</div>
		</div>
	</div>
</div>
