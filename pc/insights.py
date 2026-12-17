"""Day insights through the OpenCode Go gateway, on free models with retries.

Two ways to build:

- **full**: the whole day is split into chunks, each extracted, then reduced.
  Used for the first build of a day, after a long gap, or on demand.
- **incremental**: the previous result is the base, and only the phrases that
  arrived since it was built are sent. So a later summary does not lose the
  morning: it updates the state instead of re-deriving it.

Every successful build is stored as a version, so earlier summaries can be
flipped through in the dashboard.

The structure (which fields to extract, their hints, order, limits and whether
they show in the main block or under "прочее") and the three prompt templates
are stored in `diary.db` and can be changed in the dashboard settings. The
templates use `{fields}` and `{schema}`, which are filled from the structure.

Usage:
    python insights.py 2026-12-14          # build (or update) the day
    python insights.py 2026-12-14 --full   # ignore the base, rebuild from scratch
    python insights.py --queue             # update every stale day in one batch
    python insights.py --probe             # check the key and every model
"""
import argparse
import datetime as dt
import hashlib
import json
import os
import random
import re
import sys
import time
import urllib.error
import urllib.request
import uuid

import config
import searchindex
import speaker
import store
import textsearch

LOCK = config.ROOT / "insights.lock"
CHUNK_CHARS = 9000
MAX_CHUNKS = 6
INCR_MAX_LINES = 800
INCR_MAX_CHARS = 24000
USER_AGENT = "opencode/2.5.1"
SETTINGS_KEY = "insights_config"
MAX_FIELDS = 30
MAX_PROMPT_CHARS = 8000
KEY_RE = re.compile(r"^[a-z][a-z0-9_]{1,31}$")

MOOD_ENERGY = (1, 5)


class LlmError(Exception):
    def __init__(self, status, body, retry_after=None):
        super().__init__(f"HTTP {status}: {body[:200]}")
        self.status = status
        self.body = body
        self.retry_after = retry_after


def clean_item(s, limit=200):
    s = re.sub(r"\s+", " ", str(s)).strip(" -•\t")
    return s[:limit]


# ---------------------------------------------------------------------------
# Structure and prompts (editable from the dashboard)

DEFAULT_FIELDS = [
    {"key": "summary", "label": "Сводка", "kind": "text", "max": 0,
     "place": "main", "enabled": True, "checkboxes": False,
     "hint": "2-3 предложения о том, чем был занят день, без перечисления всего."},
    {"key": "topics", "label": "Темы", "kind": "list", "max": 6,
     "place": "main", "enabled": True, "checkboxes": False,
     "hint": "3-5 коротких тем."},
    {"key": "mood", "label": "Настроение", "kind": "mood", "max": 0,
     "place": "main", "enabled": True, "checkboxes": False,
     "hint": "{label: одно слово о состоянии дня, energy: 1-5}."},
    {"key": "quote", "label": "Цитата дня", "kind": "text", "max": 0,
     "place": "main", "enabled": True, "checkboxes": False,
     "hint": "одна самая живая или смешная фраза дня, дословно."},
    {"key": "tasks", "label": "Задачи", "kind": "list", "max": 5,
     "place": "main", "enabled": True, "checkboxes": True,
     "hint": "только действия, которые человек собирается сделать. Не включай "
             "вопросы, обрывки, чужие просьбы и то, что уже сделано."},
    {"key": "promises", "label": "Обещания", "kind": "list", "max": 5,
     "place": "main", "enabled": True, "checkboxes": False,
     "hint": "только то, что человек обещал сделать сам («я сделаю», «позвоню»)."},
    {"key": "decisions", "label": "Решения", "kind": "list", "max": 5,
     "place": "main", "enabled": True, "checkboxes": False,
     "hint": "только то, что действительно решили."},
    {"key": "ideas", "label": "Идеи", "kind": "list", "max": 5,
     "place": "main", "enabled": True, "checkboxes": False,
     "hint": "только предложения и задумки, которые обсуждали."},
    {"key": "curious", "label": "Необычное", "kind": "list", "max": 5,
     "place": "main", "enabled": True, "checkboxes": False,
     "hint": "необычное, смешное, странное или удивительное, что человек сказал "
             "или заметил. Не выдумывай, только реальные вещи по смыслу."},
    {"key": "people", "label": "Люди", "kind": "list", "max": 5,
     "place": "extra", "enabled": True, "checkboxes": False,
     "hint": "имена людей, о которых говорили (только имена, без описаний)."},
    {"key": "places", "label": "Места", "kind": "list", "max": 5,
     "place": "extra", "enabled": True, "checkboxes": False,
     "hint": "города, места, заведения, адреса."},
    {"key": "money", "label": "Деньги", "kind": "list", "max": 5,
     "place": "extra", "enabled": True, "checkboxes": False,
     "hint": "суммы, покупки, оплаты, подписки, долги — с числом, если оно было."},
    {"key": "health", "label": "Здоровье", "kind": "list", "max": 5,
     "place": "extra", "enabled": True, "checkboxes": False,
     "hint": "сон, самочувствие, симптомы, врачи, спорт."},
    {"key": "open", "label": "Открытые вопросы", "kind": "list", "max": 5,
     "place": "extra", "enabled": True, "checkboxes": False,
     "hint": "вопросы, которые остались нерешёнными («надо уточнить», «непонятно»)."},
]

DEFAULT_PROMPTS = {
    "system": (
        "Ты разбираешь личный дневник речи. Тебе дают расшифровку за день, "
        "иногда с ошибками распознавания и чужими репликами.\n"
        "Верни строго JSON без markdown и пояснений, по-русски, коротко. "
        "Не выдумывай факты: если чего-то нет — пустой массив или пустая строка.\n"
        "Правила:\n{fields}\n"
        "В каждом списке не больше указанного числа пунктов, каждый — одна короткая фраза.\n"
        "Схема: {schema}"
    ),
    "incremental": (
        "Ты ведёшь итоги дня по мере поступления речи. На вход приходит JSON: "
        "\"current\" — текущие итоги дня, \"new\" — новые фразы с метками времени.\n"
        "Обнови итоги, а не пересказывай заново: сохрани всё, что ещё актуально, "
        "добавь новое, убери дубли и отменённое. Старые пункты не выбрасывай без причины.\n"
        "Верни строго JSON той же схемы, без markdown, по-русски, коротко.\n"
        "Поля:\n{fields}\n"
        "Схема: {schema}\n"
        "Если в схеме есть summary, quote и mood, обновляй их по всему дню, "
        "а не только по новым фразам."
    ),
    "merge": (
        "Ниже — выжимки из нескольких частей одного дня. Сведи их в один JSON по "
        "той же схеме.\n"
        "Поля:\n{fields}\n"
        "Схема: {schema}\n"
        "Убери повторы и обрывки, в каждом списке оставь не больше указанного числа "
        "самых важных пунктов, ничего не добавляй."
    ),
}

DEFAULT_KEYS = {f["key"] for f in DEFAULT_FIELDS}


def default_config():
    return {
        "fields": [dict(f) for f in DEFAULT_FIELDS],
        "prompts": dict(DEFAULT_PROMPTS),
    }


def validate_config(cfg):
    """Normalise a settings payload or raise ValueError with a readable reason."""
    if not isinstance(cfg, dict):
        raise ValueError("Настройки должны быть JSON-объектом")
    fields_in = cfg.get("fields")
    prompts_in = cfg.get("prompts")
    if not isinstance(fields_in, list) or not fields_in:
        raise ValueError("Нужен хотя бы один раздел")
    if len(fields_in) > MAX_FIELDS:
        raise ValueError(f"Слишком много разделов: максимум {MAX_FIELDS}")
    if not isinstance(prompts_in, dict):
        raise ValueError("Промпты должны быть объектом")

    by_key = {f["key"]: f for f in DEFAULT_FIELDS}
    fields, seen = [], set()
    for i, raw in enumerate(fields_in, 1):
        if not isinstance(raw, dict):
            raise ValueError(f"Раздел {i}: неверный формат")
        key = str(raw.get("key") or "").strip().lower()
        if key in seen:
            raise ValueError(f"Раздел {i}: ключ {key} уже занят")
        base = by_key.get(key)
        if base is None:
            if not KEY_RE.match(key):
                raise ValueError(f"Раздел {i}: ключ только латиницей, цифрами и _, например my_section")
            kind = raw.get("kind") if raw.get("kind") in ("list", "text") else "list"
        else:
            kind = base["kind"]
        if key == "summary" and raw.get("enabled") is False:
            raise ValueError("Сводку нельзя отключить")
        label = clean_item(raw.get("label") or (base or {}).get("label", ""), 40)
        if not label:
            raise ValueError(f"Раздел {i}: нужно название")
        hint = clean_item(raw.get("hint") or (base or {}).get("hint", ""), 400)
        if not hint:
            raise ValueError(f"Раздел {key}: нужна подсказка для модели")
        enabled = raw.get("enabled") is not False
        place = "extra" if raw.get("place") == "extra" else "main"
        if kind == "list":
            try:
                mx = int(raw.get("max", 5))
            except (TypeError, ValueError):
                raise ValueError(f"Раздел {key}: максимум пунктов должен быть числом")
            if mx < 1 or mx > 12:
                raise ValueError(f"Раздел {key}: максимум пунктов от 1 до 12")
        else:
            mx = 0
        seen.add(key)
        fields.append({
            "key": key, "label": label, "kind": kind, "hint": hint, "max": mx,
            "enabled": enabled, "place": place, "checkboxes": key == "tasks",
        })
    if "summary" not in seen:
        raise ValueError("Раздел summary обязателен: без него нет сводки")

    prompts = {}
    for name, default in DEFAULT_PROMPTS.items():
        text = prompts_in.get(name)
        text = default if text is None or not str(text).strip() else str(text)
        text = text.replace("\r\n", "\n").strip()
        if len(text) > MAX_PROMPT_CHARS:
            raise ValueError(f"Промпт «{name}» слишком длинный: максимум {MAX_PROMPT_CHARS} символов")
        if "{fields}" not in text and "{schema}" not in text:
            raise ValueError(
                f"В промпте «{name}» нет ни {{fields}}, ни {{schema}}: структура не попадёт в запрос"
            )
        prompts[name] = text
    return {"fields": fields, "prompts": prompts}


def get_config():
    raw = store.get_setting(SETTINGS_KEY)
    if not raw:
        return default_config()
    try:
        return validate_config(json.loads(raw))
    except Exception:
        return default_config()


def save_config(cfg):
    norm = validate_config(cfg)
    if norm == default_config():
        # default structure follows future code updates instead of freezing a copy
        store.delete_setting(SETTINGS_KEY)
    else:
        store.set_setting(SETTINGS_KEY, json.dumps(norm, ensure_ascii=False))
    return norm


def reset_config():
    store.delete_setting(SETTINGS_KEY)
    return default_config()


def enabled_fields(cfg):
    return [f for f in cfg["fields"] if f.get("enabled", True)]


def fields_text(fields):
    lines = []
    for f in fields:
        extra = ""
        if f["kind"] == "list":
            extra = f" Не больше {f['max']} пунктов."
        elif f["kind"] == "text":
            extra = " Одна строка." if f["key"] != "summary" else ""
        lines.append(f"- {f['key']} ({f['label']}): {f['hint']}{extra}")
    return "\n".join(lines)


def schema_text(fields):
    obj = {}
    for f in fields:
        if f["kind"] == "list":
            obj[f["key"]] = ["..."]
        elif f["kind"] == "mood":
            obj[f["key"]] = {"label": "...", "energy": 3}
        else:
            obj[f["key"]] = "..."
    return json.dumps(obj, ensure_ascii=False)


def prompts_for(cfg):
    fields = enabled_fields(cfg)
    values = {"{fields}": fields_text(fields), "{schema}": schema_text(fields)}
    out = {}
    for name, default in DEFAULT_PROMPTS.items():
        text = (cfg.get("prompts") or {}).get(name) or default
        for token, value in values.items():
            text = text.replace(token, value)
        out[name] = text
    return out


def config_hash(cfg=None):
    cfg = cfg or get_config()
    blob = json.dumps(cfg, ensure_ascii=False, sort_keys=True)
    return hashlib.sha1(blob.encode()).hexdigest()[:12]


# ---------------------------------------------------------------------------
# LLM transport

def _auth_file_key():
    path = os.path.expanduser("~/.local/share/opencode/auth.json")
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        return ((data.get("opencode-go") or {}).get("key")
                or (data.get("opencode") or {}).get("key") or "")
    except Exception:
        return ""


def api_key():
    """OpenCode Go token: dashboard setting first, then config/env/auth store."""
    try:
        saved = (store.get_setting("llm_key") or "").strip()
        if saved:
            return saved
    except Exception:
        pass
    if config.LLM_KEY:
        return config.LLM_KEY
    env = os.environ.get("OPENCODE_GO_KEY")
    if env:
        return env
    return _auth_file_key()


def key_source():
    try:
        if (store.get_setting("llm_key") or "").strip():
            return "settings"
    except Exception:
        pass
    if config.LLM_KEY:
        return "config"
    if os.environ.get("OPENCODE_GO_KEY"):
        return "env"
    if _auth_file_key():
        return "auth"
    return "none"


def selected_model():
    try:
        return (store.get_setting("llm_model") or "").strip()
    except Exception:
        return ""


def llm_models():
    """Selected model first, then the built-in fallback chain."""
    primary = selected_model()
    base = [m for m in config.LLM_MODELS if m]
    if primary:
        return [primary] + [m for m in base if m != primary]
    return base


def llm_status():
    """Non-secret LLM settings for the dashboard (never returns the token)."""
    models = llm_models()
    return {
        "key_set": bool(api_key()),
        "key_source": key_source(),
        "model": selected_model() or (models[0] if models else ""),
        "selected_model": selected_model(),
        "models": models,
        "default_models": list(config.LLM_MODELS),
        "base": config.LLM_BASE,
    }


MODEL_RE = re.compile(r"^[A-Za-z0-9._:/-]{1,120}$")


def set_llm_settings(key=None, model=None):
    """Save/clear the dashboard token and primary model (None = leave as is)."""
    changed_model = False
    if key is not None:
        key = str(key).strip()
        if len(key) > 500:
            raise ValueError("токен слишком длинный")
        if key:
            store.set_setting("llm_key", key)
        else:
            store.delete_setting("llm_key")
    if model is not None:
        model = str(model).strip()
        if model:
            if not MODEL_RE.match(model):
                raise ValueError("недопустимое имя модели")
            if model != selected_model():
                changed_model = True
            store.set_setting("llm_model", model)
        else:
            if selected_model():
                changed_model = True
            store.delete_setting("llm_model")
    if changed_model:
        try:
            store.delete_setting(RANKING_KEY)
        except Exception:
            pass
    return llm_status()


def fetch_models(key=None, timeout=20):
    """Ask the gateway for model ids available to this token."""
    token = (str(key).strip() if key is not None else "") or api_key()
    if not token:
        raise ValueError("нет токена OpenCode Go")
    req = urllib.request.Request(
        config.LLM_BASE.rstrip("/") + "/models",
        headers={
            "Authorization": "Bearer " + token,
            "User-Agent": USER_AGENT,
            "x-opencode-client": "cli",
            "x-opencode-session": "ses_" + uuid.uuid4().hex[:24],
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.load(r)
    except urllib.error.HTTPError as e:
        try:
            body = e.read().decode("utf-8", "replace")
        except Exception:
            body = ""
        raise LlmError(e.code, body)
    except Exception as e:
        raise LlmError(0, str(e))
    ids = []
    for item in data.get("data") or []:
        mid = item.get("id") if isinstance(item, dict) else None
        if mid and mid not in ids:
            ids.append(str(mid))
    return ids


def check_llm(model=None, key=None):
    """Send a tiny JSON request to check the token and the selected model."""
    token = (str(key).strip() if key is not None else "") or api_key()
    if not token:
        raise ValueError("нет токена OpenCode Go")
    models = llm_models()
    name = (str(model).strip() if model else "") or (models[0] if models else "")
    if not name:
        raise ValueError("не выбрана модель")
    if not MODEL_RE.match(name):
        raise ValueError("недопустимое имя модели")
    session = "ses_" + uuid.uuid4().hex[:24]
    log = []
    t0 = time.time()
    text, used = ask(
        [{"role": "user", "content": "Ответь строго JSON без пояснений: {\"ok\":true}"}],
        token, session, [name], log, json_mode=True, rounds=1, validate=parse_json,
    )
    data = parse_json(text)
    return {
        "model": used,
        "sec": round(time.time() - t0, 1),
        "ok_json": bool(data.get("ok")),
        "answer": text.strip()[:120],
    }


def request(model, messages, key, session, timeout, max_tokens=None, json_mode=True):
    payload = {
        "model": model,
        "messages": messages,
        "temperature": 0.2,
        "max_tokens": max_tokens or config.LLM_MAX_TOKENS,
    }
    if json_mode:
        payload["response_format"] = {"type": "json_object"}
    body = json.dumps(payload).encode()
    req = urllib.request.Request(
        config.LLM_BASE.rstrip("/") + "/chat/completions",
        data=body,
        headers={
            "Authorization": "Bearer " + key,
            "Content-Type": "application/json",
            "User-Agent": USER_AGENT,
            "x-opencode-client": "cli",
            "x-opencode-session": session,
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        retry_after = None
        try:
            raw = e.headers.get("Retry-After") if e.headers else None
            retry_after = float(raw) if raw else None
        except Exception:
            retry_after = None
        raise LlmError(e.code, e.read().decode("utf-8", "replace"), retry_after)
    except Exception as e:
        raise LlmError(0, str(e))


RANKING_KEY = "llm_ranking"


def _ranking():
    try:
        raw = store.get_setting(RANKING_KEY)
        data = json.loads(raw) if raw else {}
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _mark_model(model, ok):
    """Remember which model last answered, so the next call starts with it."""
    try:
        rank = _ranking()
        item = rank.get(model) if isinstance(rank.get(model), dict) else {}
        item["ok" if ok else "fail"] = time.time()
        if ok:
            item["ok_count"] = int(item.get("ok_count") or 0) + 1
        else:
            item["fail_count"] = int(item.get("fail_count") or 0) + 1
        rank[model] = item
        store.set_setting(RANKING_KEY, json.dumps(rank))
    except Exception:
        pass


def ordered_models(models):
    """Config order, but recently successful models first and failing ones last."""
    models = [m for m in models if m]
    rank = _ranking()

    def key(pair):
        i, model = pair
        item = rank.get(model) if isinstance(rank.get(model), dict) else {}
        ok = float(item.get("ok") or 0)
        fail = float(item.get("fail") or 0)
        if ok > fail:
            return (0, -ok, i)      # currently healthy: newest success first
        if not item:
            return (1, 0, i)        # no history: keep config order in the middle
        return (2, 0, i)            # last attempt failed: try after fresh models

    ordered = [model for _i, model in sorted(enumerate(models), key=key)]
    primary = selected_model()
    if primary and primary in ordered:
        ordered = [primary] + [m for m in ordered if m != primary]
    return ordered


def ask(messages, key, session, models, log, max_tokens=None, json_mode=True, rounds=2,
        validate=None):
    """Fallback-first model chain. Returns (text, model).

    Models are tried in adaptive order (last successful model first, recently
    failing ones last). Within a round each model gets one try and a failure
    (429, 5xx, timeout, empty answer, bad answer) moves on to the next model
    immediately instead of sleeping through the slowest model's backoff. When
    `validate` is given, a non-empty answer must pass it (for example JSON
    parsing) before the model counts as successful. Between rounds we wait
    once, honouring a Retry-After when the gateway sent one, plus jitter.
    401/403 means the key itself is bad, so the chain stops at once.
    """
    last = None
    models = ordered_models(models)
    dead = set()
    for round_i in range(max(1, int(rounds))):
        retry_after = None
        for model in models:
            if model in dead:
                continue
            t0 = time.time()
            try:
                try:
                    data = request(model, messages, key, session, config.LLM_TIMEOUT, max_tokens,
                                   json_mode=json_mode)
                except LlmError as e:
                    # some models reject response_format=json_object; ask them in plain mode
                    if (json_mode and e.status == 400
                            and ("json_object" in e.body or "response_format" in e.body)):
                        data = request(model, messages, key, session, config.LLM_TIMEOUT,
                                       max_tokens, json_mode=False)
                    else:
                        raise
                text = data["choices"][0]["message"]["content"] or ""
                if not text.strip():
                    # free models can burn the whole budget on reasoning
                    log.append({"model": model, "ok": False, "status": 0,
                                "sec": round(time.time() - t0, 1), "body": "empty answer"})
                    _mark_model(model, False)
                    last = LlmError(0, "empty answer")
                    continue
                if validate is not None:
                    try:
                        validate(text)
                    except Exception as e:
                        log.append({"model": model, "ok": False, "status": 0,
                                    "sec": round(time.time() - t0, 1),
                                    "body": "bad answer: " + str(e)[:200]})
                        _mark_model(model, False)
                        last = LlmError(0, "bad answer: " + str(e)[:200])
                        continue
                log.append({"model": model, "ok": True, "sec": round(time.time() - t0, 1)})
                _mark_model(model, True)
                return text, model
            except LlmError as e:
                log.append({"model": model, "ok": False, "status": e.status,
                            "sec": round(time.time() - t0, 1), "body": e.body[:300]})
                last = e
                if e.status in (401, 403):
                    raise
                _mark_model(model, False)
                if 400 <= e.status < 500 and e.status not in (408, 409, 425, 429):
                    # deprecated/unknown model or bad request: retrying it is pointless
                    dead.add(model)
                    continue
                if e.status == 429:
                    delay = e.retry_after if e.retry_after is not None else 5 + random.random() * 5
                    retry_after = delay if retry_after is None else max(retry_after, delay)
        if round_i < max(1, int(rounds)) - 1:
            base = 2.0 + random.random() * 2.0
            wait = min(max(base, retry_after or 0.0), 90.0) + random.random()
            time.sleep(wait)
    raise last or LlmError(0, "no model answered")


def parse_json(text):
    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end <= start:
        raise ValueError("no json object in answer")
    raw = text[start:end + 1]
    raw = re.sub(r",\s*([}\]])", r"\1", raw)
    return json.loads(raw)


# ---------------------------------------------------------------------------
# Day text and chunks

NAME_RE = re.compile(r"^(\d{8})-(\d{6})\.opus$")


def _day_rows(date):
    path = config.TRANS / (date + ".jsonl")
    if not path.exists():
        return []
    rows = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(r, dict):
                rows.append(r)
    return rows


def _voice_offset(r):
    """Offset of a row inside its chunk, matching web.mark_off / voice_marks keys."""
    m = NAME_RE.match(r.get("file") or "")
    if not m or not r.get("start"):
        return None
    try:
        fs = dt.datetime.strptime(m.group(1) + m.group(2), "%Y%m%d%H%M%S")
        return round((dt.datetime.fromisoformat(r["start"]) - fs).total_seconds(), 3)
    except Exception:
        return None


def my_voice_only(rows, marks=None, profile=None, threshold=None):
    """Keep only the diarist's phrases when a voice profile exists.

    Explicit "не я" marks are always excluded, explicit "это я" marks always
    kept; other rows need `sim >= threshold` (config llm_voice_threshold,
    default 0.45, the same default as the dashboard's voice filter). Rows
    without a score (too short to embed) stay; without a profile nothing is
    filtered. Hidden rows are skipped.
    """
    if not rows:
        return []
    if not config.LLM_ONLY_MY:
        return [r for r in rows if not r.get("hidden")]
    if profile is None:
        profile = speaker.load_profile()
    if profile is None:
        return [r for r in rows if not r.get("hidden")]
    thr = config.LLM_VOICE_THRESHOLD if threshold is None else threshold
    if marks is None:
        files = sorted({r.get("file") for r in rows if r.get("file")})
        try:
            marks = store.get_marks(files) if files else {}
        except Exception:
            marks = {}
    out = []
    for r in rows:
        if r.get("hidden"):
            continue
        off = _voice_offset(r)
        mark = marks.get((r.get("file"), off)) if off is not None else None
        if mark == "neg":
            continue
        if mark == "me":
            out.append(r)
            continue
        sim = r.get("sim")
        if sim is not None and sim < thr:
            continue
        out.append(r)
    return out


def day_lines(date, mine_only=None):
    """`HH:MM text` lines for the LLM; hidden and (by default) non-me rows excluded."""
    rows = [r for r in _day_rows(date) if not r.get("hidden")]
    if mine_only is None:
        mine_only = True
    if mine_only:
        rows = my_voice_only(rows)
    lines = []
    for r in rows:
        text = (r.get("text") or "").strip()
        if not text:
            continue
        hhmm = (r.get("start") or "")[11:16]
        lines.append(f"{hhmm} {text}")
    return lines


def split_chunks(text, size=CHUNK_CHARS, cap=MAX_CHUNKS):
    lines = text.splitlines()
    chunks, current, used = [], [], 0
    for line in lines:
        if used + len(line) + 1 > size and current:
            chunks.append("\n".join(current))
            current, used = [], 0
        current.append(line)
        used += len(line) + 1
    if current:
        chunks.append("\n".join(current))
    if len(chunks) > cap:
        step = len(chunks) / cap
        chunks = [chunks[int(i * step)] for i in range(cap)]
    return chunks


# Fillers that carry no summary signal: dropping them and gluing a short reply
# ("Давай." / "Сейчас.") to its neighbour cuts the text sent to the model by
# about a quarter without touching the raw transcripts, digests or covered
# line counts.
FILLER_WORDS = {
    "ок", "окей", "оке", "угу", "угусь", "ага", "мм", "м-м", "м", "э", "ээ", "а",
    "о", "ну", "хм", "хмм", "да", "нет",
}
_LINE_RE = re.compile(r"^(\d{1,2}:\d{2}(?::\d{2})?)\s+(.*)$")
_FILLER_STRIP = re.compile(r"[\s.,!?;:…—–\-–\"'«»()]+")


def _is_filler(text):
    s = _FILLER_STRIP.sub("", text.lower().replace("ё", "е"))
    if not s:
        return True
    if s in FILLER_WORDS:
        return True
    # stretched fillers: "ммм", "эээ", "ааа", "ооо"
    return len(set(s)) == 1 and s[0] in "мэаоуых"


def _ts_seconds(ts):
    parts = [int(x) for x in ts.split(":")]
    return parts[0] * 3600 + parts[1] * 60 + (parts[2] if len(parts) > 2 else 0)


def compact_lines(lines, short_words=2, merge_gap=120, max_words=25):
    """Compact `HH:MM text` lines for the LLM payload.

    Drops pure fillers, skips an immediate duplicate, and glues a very short
    reply (<= short_words) to its neighbour when they are within merge_gap
    seconds, keeping the earlier timestamp. Raw lines stay untouched for
    digest/covered bookkeeping.
    """
    items = []
    for raw in lines:
        m = _LINE_RE.match((raw or "").strip())
        if not m:
            continue
        ts, text = m.group(1), m.group(2).strip()
        if not text or _is_filler(text):
            continue
        wc = len(textsearch.WORD_RE.findall(text.lower()))
        items.append([_ts_seconds(ts), ts, text, wc])
    merged = []
    for item in items:
        if merged:
            prev = merged[-1]
            gap = item[0] - prev[0]
            if gap < 0:
                gap += 86400
            if (gap <= merge_gap
                    and (prev[3] <= short_words or item[3] <= short_words)
                    and prev[3] + item[3] <= max_words):
                if item[2].lower() != prev[2].lower():
                    prev[2] = (prev[2].rstrip() + " " + item[2]).strip()
                    prev[3] += item[3]
                continue
        merged.append(list(item))
    return [f"{ts} {text}" for _sec, ts, text, _wc in merged]


# ---------------------------------------------------------------------------
# Field-aware merge and clean-up

def _as_list(value):
    if isinstance(value, str):
        return [value]
    return value if isinstance(value, list) else []


def _text_value(value):
    if isinstance(value, (str, int, float)):
        return clean_item(value)
    return ""


def merge_local(parts, cfg):
    fields = enabled_fields(cfg)
    out = {}
    for f in fields:
        if f["kind"] == "list":
            out[f["key"]] = []
        elif f["kind"] == "mood":
            out[f["key"]] = {}
        else:
            out[f["key"]] = ""
    labels, energies = [], []
    for p in parts:
        if not isinstance(p, dict):
            continue
        for f in fields:
            key, kind = f["key"], f["kind"]
            val = p.get(key)
            if kind == "list":
                for item in _as_list(val):
                    if not isinstance(item, (str, int, float)):
                        continue
                    s = clean_item(item)
                    if s and s not in out[key]:
                        out[key].append(s)
            elif kind == "mood":
                mood = val if isinstance(val, dict) else {}
                if mood.get("label"):
                    labels.append(clean_item(mood["label"], 40))
                if isinstance(mood.get("energy"), (int, float)):
                    energies.append(int(mood["energy"]))
            else:
                s = _text_value(val)
                if not s:
                    continue
                if key == "quote":
                    if not out[key]:
                        out[key] = s[:200]
                elif key == "summary":
                    out[key] = (out[key] + " " + s).strip()[:900]
                else:
                    if not out[key]:
                        out[key] = s[:400]
                    elif s not in out[key] and len(out[key]) + len(s) + 1 <= 400:
                        out[key] = out[key] + " " + s
    if "mood" in out and (labels or energies):
        label = max(set(labels), key=labels.count) if labels else ""
        energy = round(sum(energies) / len(energies)) if energies else None
        out["mood"] = {"label": label, "energy": energy}
    return out


def fill_missing(merged, local, cfg):
    """Keep the model's merge, but never lose a field the parts did contain."""
    if not isinstance(merged, dict):
        return local
    out = dict(merged)
    for f in enabled_fields(cfg):
        key, kind = f["key"], f["kind"]
        if kind == "list":
            if not _as_list(out.get(key)):
                out[key] = local.get(key, [])
        elif kind == "mood":
            if not (isinstance(out.get(key), dict) and out[key].get("label")):
                out[key] = local.get(key) or {}
        else:
            val = out.get(key)
            if not (isinstance(val, (str, int, float)) and clean_item(val)):
                out[key] = local.get(key, "")
    return out


def reduce_parts(parts, key, session, models, log, cfg):
    if len(parts) == 1:
        return parts[0]
    fields = enabled_fields(cfg)
    trimmed = []
    for p in parts:
        item = {}
        for f in fields:
            k, kind = f["key"], f["kind"]
            if kind == "list":
                item[k] = [clean_item(x, 160) for x in _as_list(p.get(k))[:8]]
            elif kind == "mood":
                item[k] = p.get(k) if isinstance(p.get(k), dict) else {}
            else:
                item[k] = clean_item(p.get(k, ""), 300)
        trimmed.append(item)
    local = merge_local(trimmed, cfg)
    packed = json.dumps(trimmed, ensure_ascii=False)
    if len(packed) <= INCR_MAX_CHARS:
        try:
            merge_prompt = prompts_for(cfg)["merge"]
            text, _ = ask(
                [{"role": "system", "content": merge_prompt},
                 {"role": "user", "content": packed}],
                key, session, models, log, validate=parse_json,
            )
            return fill_missing(parse_json(text), local, cfg)
        except Exception as e:
            log.append({"merge": "failed", "error": str(e)[:200]})
    return local


def _clean(data, cfg):
    if not isinstance(data, dict):
        data = {}
    cleaned = {}
    short_ok = {"topics", "people", "places"}
    for f in enabled_fields(cfg):
        key, kind = f["key"], f["kind"]
        if kind == "list":
            seen, items = set(), []
            for item in _as_list(data.get(key)):
                if not isinstance(item, (str, int, float)):
                    continue
                s = clean_item(item)
                low = s.lower()
                if not s or low in seen:
                    continue
                if key in DEFAULT_KEYS and key not in short_ok:
                    if len(s) < 10 or re.match(r"^(да|нет|ок|окей|угу|ага)[,!.]?\s", low):
                        continue
                elif len(s) < 2:
                    continue
                seen.add(low)
                items.append(s)
            limit = int(f.get("max") or 5)
            cleaned[key] = items[:max(1, limit)]
        elif kind == "mood":
            mood = data.get(key) if isinstance(data.get(key), dict) else {}
            label = clean_item(mood.get("label", ""), 40)
            try:
                energy = int(mood.get("energy"))
            except (TypeError, ValueError):
                energy = None
            if energy is not None:
                energy = min(MOOD_ENERGY[1], max(MOOD_ENERGY[0], energy))
            cleaned[key] = {"label": label, "energy": energy}
        else:
            limit = 900 if key == "summary" else 220 if key == "quote" else 400
            val = clean_item(data.get(key, ""), limit) if isinstance(data.get(key), (str, int, float)) else ""
            if key == "quote":
                val = val.strip(" «»\"'")
            cleaned[key] = val
    return cleaned


# ---------------------------------------------------------------------------
# Locks, digest and build

def acquire_lock():
    try:
        fd = os.open(LOCK, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        os.write(fd, str(os.getpid()).encode())
        os.close(fd)
        return True
    except FileExistsError:
        try:
            owner = int((LOCK.read_text(encoding="utf-8").strip() or "0"))
        except Exception:
            owner = 0
        try:
            age = time.time() - os.path.getmtime(LOCK)
        except OSError:
            age = 1e9
        if owner and config.pid_alive(owner):
            return False
        if not owner and age < 7200:
            return False
        try:
            os.remove(LOCK)
            return acquire_lock()
        except OSError:
            return False
    except OSError:
        return True


def release_lock():
    try:
        os.remove(LOCK)
    except OSError:
        pass


def digest_of(text, cfg=None):
    """Text + model chain + structure/prompt hash: changing settings forces a rebuild."""
    return hashlib.sha1(
        (text + "|" + ",".join(llm_models()) + "|" + config_hash(cfg)).encode()
    ).hexdigest()


def needs(date, force=False):
    """Digest when the day is worth rebuilding, None when it can wait."""
    lines = day_lines(date)
    if len("\n".join(lines)) < 400:
        return None
    digest = digest_of("\n".join(lines))
    cache = store.get_insight(date) or {}
    if not force:
        if cache.get("hash") == digest and cache.get("status") == "ok":
            return None
        if cache.get("status") in ("ok", "error", "empty"):
            age = time.time() - float(cache.get("at") or 0)
            if age < config.LLM_REFRESH_HOURS * 3600:
                return None
    return digest


def build(date, force=False, full=False):
    if not acquire_lock():
        return {"status": "busy", "date": date}
    try:
        return _build(date, force, full)
    finally:
        release_lock()


def _build(date, force=False, full=False):
    lines = day_lines(date)
    text = "\n".join(lines)
    if len(text) < 400:
        return {"status": "empty", "date": date}

    cfg = get_config()
    prompts = prompts_for(cfg)
    fields = enabled_fields(cfg)
    digest = digest_of(text, cfg)
    cached = store.get_insight(date) or {}
    if not force and cached.get("hash") == digest and cached.get("status") == "ok":
        return cached
    model_lines = compact_lines(lines)
    if not model_lines:
        model_lines = lines
    model_text = "\n".join(model_lines)

    key = api_key()
    if not key:
        store.put_insight(date, digest, "error", None, None, [{"error": "no key"}])
        return {"status": "error", "date": date, "errors": [{"error": "no key"}]}

    covered_now = len(lines)
    covered_prev = int(cached.get("covered") or 0) if cached.get("status") == "ok" else 0
    cached_data = cached.get("data") if isinstance(cached.get("data"), dict) else {}
    # a new section or a changed field set needs a clean full build
    schema_ok = {f["key"] for f in fields}.issubset(set(cached_data.keys()))
    can_incremental = (
        not full
        and cached.get("status") == "ok"
        and bool(cached_data)
        and schema_ok
        and 0 < covered_prev < covered_now
        and covered_now - covered_prev <= INCR_MAX_LINES
    )

    session = "ses_" + uuid.uuid4().hex[:24]
    log = []
    model = None
    kind = "full" if not can_incremental else "incremental"
    chunks = [] if can_incremental else split_chunks(model_text)
    build_id = store.start_build(date, len(chunks) if chunks else 1)
    store.put_insight(date, digest, "running", None, None, [], covered=covered_prev, kind=kind)

    try:
        data = None
        if can_incremental:
            new_raw = lines[covered_prev:]
            new_part = "\n".join(compact_lines(new_raw) or new_raw)
            payload = json.dumps({"current": cached.get("data"), "new": new_part}, ensure_ascii=False)
            try:
                answer, model = ask(
                    [{"role": "system", "content": prompts["incremental"]},
                     {"role": "user", "content": payload}],
                    key, session, llm_models(), log, validate=parse_json,
                )
                data = parse_json(answer)
            except Exception as e:
                log.append({"incremental": "failed, falling back to full", "error": str(e)[:200]})
                can_incremental = False
                kind = "full"
                data = None

        if data is None:
            chunks = chunks or split_chunks(model_text)
            parts = []
            for i, chunk in enumerate(chunks):
                messages = [{"role": "system", "content": prompts["system"]},
                            {"role": "user", "content": chunk}]
                # ask() already skips models with empty or malformed answers
                answer, model = ask(messages, key, session, llm_models(), log,
                                    validate=parse_json)
                part = parse_json(answer)
                parts.append(part)
                if i < len(chunks) - 1:
                    time.sleep(config.LLM_DELAY)
            data = reduce_parts(parts, key, session, llm_models(), log, cfg)

        cleaned = _clean(data, cfg)
        store.put_insight(date, digest, "ok", model, cleaned, log[-6:],
                          covered=covered_now, kind=kind)
        store.add_version(date, time.time(), model, digest, cleaned,
                          covered=covered_now, kind=kind)
        store.finish_build(build_id, "ok", model)
        return {"status": "ok", "date": date, "model": model, "data": cleaned,
                "at": time.time(), "errors": log[-6:], "covered": covered_now, "kind": kind}
    except LlmError as e:
        errors = [{"status": e.status, "body": e.body[:300]}]
        store.put_insight(date, digest, "error", model, None, errors,
                          covered=covered_prev, kind=kind)
        store.finish_build(build_id, "error", model, f"{e.status}: {e.body[:200]}")
        return {"status": "error", "date": date, "model": model, "data": None,
                "at": time.time(), "errors": errors}
    except Exception as e:
        errors = [{"error": str(e)[:300]}]
        store.put_insight(date, digest, "error", model, None, errors,
                          covered=covered_prev, kind=kind)
        store.finish_build(build_id, "error", model, str(e)[:300])
        return {"status": "error", "date": date, "model": model, "data": None,
                "at": time.time(), "errors": errors}


QUESTION_STOP = {
    "когда", "что", "как", "где", "кто", "почему", "зачем", "какой", "какая",
    "какое", "какие", "куда", "откуда", "сколько", "ли", "же", "бы", "в", "во",
    "на", "по", "про", "о", "об", "и", "а", "но", "я", "ты", "он", "она", "оно",
    "мы", "вы", "они", "меня", "мне", "мой", "моя", "мои", "моё", "это", "тот",
    "та", "те", "там", "тут", "был", "была", "было", "были", "будет", "буду",
    "есть", "уже", "ещё", "еще", "для", "от", "до", "из", "с", "со", "к", "ко",
    "за", "над", "под", "при", "нет", "да", "или", "если", "чтобы", "собираюсь",
    "собираться", "говорил", "говорила", "говорили", "сказал", "сказала",
}


def answer_question(question):
    """Answer a question over the archive from matching phrases and day summaries.

    Retrieval is local: question words are stemmed (stop words dropped) and
    every phrase is scored by how many of those stems it contains; the best
    phrases plus recent day summaries go to the model. Without a model the
    matching phrases are returned as an extractive fallback.
    """
    stems = []
    for w in textsearch.WORD_RE.findall(textsearch.norm(question)):
        if w in QUESTION_STOP:
            continue
        s = textsearch.stem(w)
        if len(s) >= 3 and s not in stems:
            stems.append(s)
    if not stems:
        stems = textsearch.query_stems(question)
    scored = []
    candidates = None
    try:
        candidates = searchindex.search_any(stems, limit=1500)
    except Exception:
        candidates = None
    profile = speaker.load_profile()
    if candidates is not None:
        # the FTS index also contains other voices: keep only the diarist's rows
        allowed = {}
        for d in {c[0] for c in candidates}:
            allowed[d] = {(r.get("start") or "", (r.get("text") or "").strip())
                          for r in my_voice_only(_day_rows(d), profile=profile)}
        for date, start_ts, text in candidates:
            if (start_ts, text.strip()) not in allowed.get(date, set()):
                continue
            score = textsearch.match_score(text, stems)
            if score > 0:
                scored.append((score, date, start_ts, text))
    else:
        for path in sorted(config.TRANS.glob("*.jsonl"), reverse=True):
            date = path.stem
            try:
                rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()
                        if line.strip()]
            except Exception:
                continue
            for r in my_voice_only(rows, profile=profile):
                text = (r.get("text") or "").strip()
                if not text:
                    continue
                score = textsearch.match_score(text, stems)
                if score > 0:
                    scored.append((score, date, r.get("start") or "", text))
    # most relevant first; within the same score newer phrases first
    scored.sort(key=lambda x: (x[0], x[1], x[2]), reverse=True)
    sources = [{"date": d, "t": ts[11:19], "text": text[:240]}
               for _score, d, ts, text in scored[:60]]

    summaries = [(d, (data.get("summary") or "").strip())
                 for d, data in store.insights_ok() if (data.get("summary") or "").strip()][-7:]
    parts = [f"[сводка {d}] {s[:400]}" for d, s in summaries]
    parts += [f"[{s['date']} {s['t']}] {s['text']}" for s in sources[:40]]
    context = "\n".join(parts)[:24000]

    if sources:
        fallback = "Не получилось спросить модель, вот что нашлось по словам:\n" + "\n".join(
            f"{s['date']} {s['t']} — {s['text']}" for s in sources[:8]
        )
    else:
        fallback = "Ничего не нашлось в архиве по этому вопросу."
    key = api_key()
    if not key or not context:
        return {"answer": fallback, "sources": sources[:8], "usedLlm": False}
    system = (
        "Ты отвечаешь на вопрос по личному дневнику речи. Ниже фрагменты расшифровок с датами "
        "и временем и краткие сводки дней. Отвечай по-русски, коротко и по делу, опираясь только "
        "на эти фрагменты. Если ответа в них нет, скажи об этом прямо. Указывай дату, когда это "
        "важно. Не выдумывай факты."
    )
    user = f"Вопрос: {question}\n\nФрагменты дневника:\n{context}"
    session = "ses_" + uuid.uuid4().hex[:24]
    log = []
    try:
        answer, _model = ask(
            [{"role": "system", "content": system}, {"role": "user", "content": user}],
            key, session, llm_models(), log, json_mode=False,
        )
        answer = answer.strip()
        if not answer:
            raise LlmError(0, "empty answer")
        # models like to wrap headings in markdown; the chat shows plain text
        answer = re.sub(r"\*\*(.+?)\*\*", r"\1", answer)
        answer = re.sub(r"(?m)^#{1,6}\s*", "", answer)
        return {"answer": answer, "sources": sources[:8], "usedLlm": True}
    except Exception as e:
        log.append({"ask": "failed", "error": str(e)[:200]})
        return {"answer": fallback, "sources": sources[:8], "usedLlm": False,
                "error": str(e)[:200]}


def probe():
    key = api_key()
    if not key:
        print("no key: set llm_key in config.local.json or OPENCODE_GO_KEY")
        return 1
    session = "ses_" + uuid.uuid4().hex[:24]
    log = []
    for model in llm_models():
        try:
            text, _ = ask([{"role": "user", "content": "Ответь JSON {\"ok\":true}"}],
                          key, session, [model], log)
            print(f"{model}: ok -> {text[:60]}")
        except LlmError as e:
            print(f"{model}: {e}")
    return 0


def queue():
    """Rebuild every day that needs it, with pauses: one batch, not a burst."""
    if not acquire_lock():
        print("already running")
        return 1
    try:
        days = sorted(p.stem for p in config.TRANS.glob("*.jsonl"))[-config.LLM_DAYS:]
        results = []
        for i, day in enumerate(days):
            if needs(day) is None:
                results.append({"date": day, "status": "skip"})
                continue
            result = _build(day)
            results.append({"date": day, "status": result.get("status"),
                            "kind": result.get("kind")})
            if i < len(days) - 1:
                time.sleep(config.LLM_DELAY * 3)
        print(json.dumps(results, ensure_ascii=False))
        return 0
    finally:
        release_lock()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("date", nargs="?")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--full", action="store_true", help="ignore the base, rebuild from the whole day")
    ap.add_argument("--probe", action="store_true")
    ap.add_argument("--queue", action="store_true", help="rebuild every stale day in one batch")
    args = ap.parse_args()

    if args.probe:
        sys.exit(probe())

    migrated = store.migrate_json()
    if migrated:
        print(f"migrated {migrated} insight files into diary.db")
    store.seed_versions()

    if args.queue:
        sys.exit(queue())

    date = args.date or dt.date.today().isoformat()
    result = build(date, args.force, args.full)
    print(json.dumps({"status": result.get("status"), "model": result.get("model"),
                      "kind": result.get("kind")}, ensure_ascii=False))


if __name__ == "__main__":
    main()
