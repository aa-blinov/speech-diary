"""Day insights through the OpenCode Go gateway, on free models with retries.

Takes one day of transcript, extracts what matters (summary, topics, tasks,
promises, decisions, ideas) and caches the result next to the data. Free models
are small, so long days are split into chunks, extracted separately and reduced.

Usage:
    python insights.py 2026-12-14          # build (or reuse) the day
    python insights.py 2026-12-14 --force  # ignore the cache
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
import store

OUT_DIR = config.ROOT / "insights"
LOCK = config.ROOT / "insights.lock"
CHUNK_CHARS = 9000
MAX_CHUNKS = 6
USER_AGENT = "opencode/2.5.1"

SYSTEM = (
    "Ты разбираешь личный дневник речи. Тебе дают расшифровку за день, "
    "иногда с ошибками распознавания и чужими репликами.\n"
    "Верни строго JSON без markdown и пояснений, по-русски, коротко. "
    "Не выдумывай факты. Если чего-то нет — пустой массив.\n"
    "Правила списков:\n"
    "- summary: 2-3 предложения о том, чем был занят день, без перечисления всего.\n"
    "- topics: 3-5 коротких тем.\n"
    "- tasks: только действия, которые человек собирается сделать. Не включай "
    "вопросы, обрывки, чужие просьбы и то, что уже сделано.\n"
    "- promises: только то, что человек обещал сделать сам («я сделаю», «позвоню»).\n"
    "- decisions: только то, что действительно решили.\n"
    "- ideas: только предложения и задумки, которые обсуждали.\n"
    "В каждом списке не больше 5 пунктов, каждый — одна короткая фраза.\n"
    'Схема: {"summary": "...", "topics": ["..."], "tasks": ["..."], '
    '"promises": ["..."], "decisions": ["..."], "ideas": ["..."]}'
)

MERGE = (
    "Ниже — выжимки из нескольких частей одного дня. Сведи их в один JSON по "
    "той же схеме. Убери повторы и обрывки, в каждом списке оставь не больше 5 "
    "самых важных пунктов, ничего не добавляй."
)

FIELDS = ("topics", "tasks", "promises", "decisions", "ideas")


class LlmError(Exception):
    def __init__(self, status, body, retry_after=None):
        super().__init__(f"HTTP {status}: {body[:200]}")
        self.status = status
        self.body = body
        self.retry_after = retry_after


def api_key():
    if config.LLM_KEY:
        return config.LLM_KEY
    env = os.environ.get("OPENCODE_GO_KEY")
    if env:
        return env
    path = os.path.expanduser("~/.local/share/opencode/auth.json")
    try:
        with open(path, encoding="utf-8") as f:
            return (json.load(f).get("opencode-go") or {}).get("key") or ""
    except Exception:
        return ""


def request(model, messages, key, session, timeout):
    body = json.dumps({
        "model": model,
        "messages": messages,
        "temperature": 0.2,
        "max_tokens": config.LLM_MAX_TOKENS,
        "response_format": {"type": "json_object"},
    }).encode()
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


def ask(messages, key, session, models, log):
    """Try every model, then everything again with backoff. Returns (text, model)."""
    last = None
    for attempt in range(2):
        for model in models:
            try:
                t0 = time.time()
                data = request(model, messages, key, session, config.LLM_TIMEOUT)
                text = data["choices"][0]["message"]["content"] or ""
                if not text.strip():
                    # free models can burn the whole budget on reasoning
                    log.append({"model": model, "ok": False, "status": 0, "body": "empty answer"})
                    last = LlmError(0, "empty answer")
                    continue
                log.append({"model": model, "ok": True, "sec": round(time.time() - t0, 1)})
                return text, model
            except LlmError as e:
                log.append({"model": model, "ok": False, "status": e.status, "body": e.body[:300]})
                last = e
                if e.status in (401, 403):
                    raise
                if e.status == 429:
                    wait = min(e.retry_after or (5 + random.random() * 5), 120)
                    time.sleep(wait)
                elif e.status >= 500 or e.status == 0:
                    time.sleep(2 + random.random() * 2)
                else:
                    time.sleep(1 + random.random())
        time.sleep(3 + attempt * 5)
    raise last or LlmError(0, "no model answered")


def parse_json(text):
    """Models wrap JSON in prose or fences; take the outermost object."""
    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end <= start:
        raise ValueError("no json object in answer")
    raw = text[start:end + 1]
    raw = re.sub(r",\s*([}\]])", r"\1", raw)
    return json.loads(raw)


def clean_item(s, limit=200):
    s = re.sub(r"\s+", " ", str(s)).strip(" -•\t")
    return s[:limit]


def day_text(date):
    path = config.TRANS / (date + ".jsonl")
    if not path.exists():
        return ""
    lines = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                continue
            text = (r.get("text") or "").strip()
            if not text:
                continue
            hhmm = (r.get("start") or "")[11:16]
            lines.append(f"{hhmm} {text}")
    return "\n".join(lines)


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


def merge_local(parts):
    out = {"summary": "", "topics": [], "tasks": [], "promises": [], "decisions": [], "ideas": []}
    summaries = []
    for p in parts:
        if p.get("summary"):
            summaries.append(clean_item(p["summary"], 400))
        for field in FIELDS:
            for item in p.get(field) or []:
                s = clean_item(item)
                if s and s not in out[field]:
                    out[field].append(s)
    out["summary"] = " ".join(summaries)[:900]
    return out


def reduce_parts(parts, key, session, models, log):
    if len(parts) == 1:
        return parts[0]
    trimmed = []
    for p in parts:
        trimmed.append({
            "summary": clean_item(p.get("summary", ""), 300),
            **{f: [clean_item(x, 160) for x in (p.get(f) or [])[:6]] for f in FIELDS},
        })
    packed = json.dumps(trimmed, ensure_ascii=False)
    if len(packed) <= 24000:
        try:
            text, _ = ask(
                [{"role": "system", "content": MERGE},
                 {"role": "user", "content": packed}],
                key, session, models, log,
            )
            return parse_json(text)
        except Exception as e:
            log.append({"merge": "failed", "error": str(e)[:200]})
    return merge_local(trimmed)


def acquire_lock():
    try:
        fd = os.open(LOCK, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        os.write(fd, str(os.getpid()).encode())
        os.close(fd)
        return True
    except FileExistsError:
        try:
            if time.time() - os.path.getmtime(LOCK) > 7200:
                os.remove(LOCK)
                return acquire_lock()
        except OSError:
            pass
        return False
    except OSError:
        return True


def release_lock():
    try:
        os.remove(LOCK)
    except OSError:
        pass


def digest_of(text):
    return hashlib.sha1((text + "|" + ",".join(config.LLM_MODELS)).encode()).hexdigest()


def needs(date, force=False):
    """Digest when the day is worth rebuilding, None when it can wait."""
    text = day_text(date)
    if len(text) < 400:
        return None
    digest = digest_of(text)
    cache = store.get_insight(date) or {}
    if not force:
        if cache.get("hash") == digest and cache.get("status") == "ok":
            return None
        if cache.get("status") in ("ok", "error", "empty"):
            age = time.time() - float(cache.get("at") or 0)
            if age < config.LLM_REFRESH_HOURS * 3600:
                return None
    return digest


def build(date, force=False):
    if not acquire_lock():
        return {"status": "busy", "date": date}
    try:
        return _build(date, force)
    finally:
        release_lock()


def _build(date, force=False):
    text = day_text(date)
    if len(text) < 400:
        return {"status": "empty", "date": date}

    digest = digest_of(text)
    cached = store.get_insight(date) or {}
    if not force and cached.get("hash") == digest and cached.get("status") == "ok":
        return cached

    key = api_key()
    if not key:
        rec = {"date": date, "hash": digest, "status": "error", "model": None,
               "at": time.time(), "data": None, "errors": [{"error": "no key"}]}
        store.put_insight(date, digest, "error", None, None, rec["errors"])
        return rec

    chunks = split_chunks(text)
    build_id = store.start_build(date, len(chunks))
    started = time.time()
    store.put_insight(date, digest, "running", None, None, [])

    session = "ses_" + uuid.uuid4().hex[:24]
    log = []
    model = None
    try:
        parts = []
        for i, chunk in enumerate(chunks):
            part = None
            for attempt in range(2):
                try:
                    answer, model = ask(
                        [{"role": "system", "content": SYSTEM},
                         {"role": "user", "content": chunk}],
                        key, session, config.LLM_MODELS, log,
                    )
                    part = parse_json(answer)
                    break
                except Exception as e:
                    log.append({"chunk": i, "attempt": attempt, "error": str(e)[:200]})
                    time.sleep(config.LLM_DELAY)
            if part is None:
                raise LlmError(0, f"chunk {i} failed twice")
            parts.append(part)
            # free models dislike bursts: breathe between chunks
            if i < len(chunks) - 1:
                time.sleep(config.LLM_DELAY)
        data = reduce_parts(parts, key, session, config.LLM_MODELS, log)
        cleaned = {"summary": clean_item(data.get("summary", ""), 900)}
        for field in FIELDS:
            seen, items = set(), []
            for item in data.get(field) or []:
                s = clean_item(item)
                low = s.lower()
                if not s or low in seen:
                    continue
                # drop filler and fragments the model still lets through
                if len(s) < 10 or re.match(r"^(да|нет|ок|окей|угу|ага)[,!.]?\s", low):
                    continue
                seen.add(low)
                items.append(s)
            cleaned[field] = items[:6]
        store.put_insight(date, digest, "ok", model, cleaned, log[-6:])
        store.finish_build(build_id, "ok", model)
        return {"status": "ok", "date": date, "model": model, "data": cleaned,
                "at": time.time(), "errors": log[-6:]}
    except LlmError as e:
        errors = [{"status": e.status, "body": e.body[:300]}]
        store.put_insight(date, digest, "error", model, None, errors)
        store.finish_build(build_id, "error", model, f"{e.status}: {e.body[:200]}")
        return {"status": "error", "date": date, "model": model, "data": None,
                "at": time.time(), "errors": errors}
    except Exception as e:
        errors = [{"error": str(e)[:300]}]
        store.put_insight(date, digest, "error", model, None, errors)
        store.finish_build(build_id, "error", model, str(e)[:300])
        return {"status": "error", "date": date, "model": model, "data": None,
                "at": time.time(), "errors": errors}


def probe():
    key = api_key()
    if not key:
        print("no key: set llm_key in config.local.json or OPENCODE_GO_KEY")
        return 1
    session = "ses_" + uuid.uuid4().hex[:24]
    log = []
    for model in config.LLM_MODELS:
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
            digest = needs(day)
            if digest is None:
                results.append({"date": day, "status": "skip"})
                continue
            result = _build(day)
            results.append({"date": day, "status": result.get("status")})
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
    ap.add_argument("--probe", action="store_true")
    ap.add_argument("--queue", action="store_true", help="rebuild every stale day in one batch")
    args = ap.parse_args()

    if args.probe:
        sys.exit(probe())

    migrated = store.migrate_json()
    if migrated:
        print(f"migrated {migrated} insight files into diary.db")

    if args.queue:
        sys.exit(queue())

    date = args.date or dt.date.today().isoformat()
    result = build(date, args.force)
    print(json.dumps({"status": result.get("status"), "model": result.get("model")},
                     ensure_ascii=False))


if __name__ == "__main__":
    main()
