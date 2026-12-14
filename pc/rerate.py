"""Recompute voice similarity for transcripts that were saved without a profile.

The pipeline writes `sim` only when a voice profile exists. After the first
enrollment, older rows keep `sim: null`, so the dashboard shows dashes and the
"my voice only" filter hides everything. This script fills those values in.

Vectors come from `voicecache` (stored in diary.db), so changing a mark only
recomputes dot products; chunks are decoded/embedded once, for rows that are
not cached yet, into temporary files that are removed immediately.

Run manually:
    python rerate.py
"""
import glob
import json
import os
import time

import config
import speaker
import voicecache

STATE = config.ROOT / "rerate.state.json"
LOCK = config.ROOT / "rerate.lock"
PIPELINE_LOCK = config.ROOT / "pipeline.lock"
AGAIN = config.ROOT / "rerate.again"   # written by web.py: run one more pass


def write_state(running, done=0, total=0):
    data = {"running": running, "done": done, "total": total, "at": time.time()}
    tmp = str(STATE) + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f)
    config.replace_retry(tmp, STATE)
    if running:
        # the lock mtime is the heartbeat: web.py uses it to spot a dead worker
        try:
            os.utime(LOCK, None)
        except OSError:
            pass


def wait_for_pipeline(limit=120):
    """Do not rewrite transcripts while the pipeline is appending to them."""
    deadline = time.time() + limit
    while time.time() < deadline:
        if not os.path.exists(PIPELINE_LOCK):
            return True
        try:
            if time.time() - os.path.getmtime(PIPELINE_LOCK) > 7200:
                return True
        except OSError:
            return True
        time.sleep(1)
    return False


def row_key(r):
    return (r.get("file"), r.get("start"), r.get("end"))


def acquire_pipeline_lock(limit=300):
    """Short exclusive hold on the pipeline lock, so no rows are appended mid-merge."""
    deadline = time.time() + limit
    while time.time() < deadline:
        try:
            fd = os.open(PIPELINE_LOCK, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, str(os.getpid()).encode())
            os.close(fd)
            return True
        except FileExistsError:
            try:
                if time.time() - os.path.getmtime(PIPELINE_LOCK) > 7200:
                    os.remove(PIPELINE_LOCK)
                    continue
            except OSError:
                pass
            time.sleep(0.5)
        except OSError:
            return False
    return False


def release_pipeline_lock():
    try:
        os.remove(PIPELINE_LOCK)
    except OSError:
        pass


def apply_updates(path, updates):
    """Merge sim changes into the *current* day file under the pipeline lock.

    New rows appended by the watcher while we were decoding are kept: only the
    keys we computed are touched, never the whole snapshot.
    """
    if not updates:
        return 0
    if not acquire_pipeline_lock():
        raise TimeoutError("pipeline lock is busy")
    try:
        with open(path, encoding="utf-8") as f:
            rows = [json.loads(line) for line in f if line.strip()]
        changed = 0
        for r in rows:
            key = row_key(r)
            if key not in updates:
                continue
            sim = updates[key]
            cur = r.get("sim")
            if sim is None:
                if "sim" in r:
                    r.pop("sim", None)
                    changed += 1
            elif cur != sim:
                r["sim"] = sim
                changed += 1
        if not changed:
            return 0
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            for r in rows:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
        config.replace_retry(tmp, path)
        return changed
    finally:
        release_pipeline_lock()


def process_day(path, profile, on_progress):
    """Fill/cache missing vectors for this day, then apply dot products."""
    with open(path, encoding="utf-8") as f:
        rows = [json.loads(line) for line in f if line.strip()]
    if not rows:
        return 0

    keys = [voicecache.offsets(r.get("start"), r.get("end"), r.get("file")) for r in rows]
    have = voicecache.load([k for k in keys if k])
    missing = {}
    for idx, (r, key) in enumerate(zip(rows, keys)):
        if key and key not in have:
            missing.setdefault(r["file"], []).append((idx, key))
    counted = set()
    for name, group in missing.items():
        samples = voicecache.decode_chunk(name)
        fresh = []
        if samples is not None:
            for idx, key in group:
                seg = voicecache.slice_samples(samples, key[1], key[2])
                v = speaker.embed(seg) if seg is not None else None
                # cache misses too (too short / too quiet): never redo them
                have[key] = v
                fresh.append((key, v))
                counted.add(idx)
                on_progress()
            if fresh:
                voicecache.save_arrays(fresh)
        else:
            for idx, _key in group:
                counted.add(idx)
                on_progress()

    updates = {}
    for idx, (r, key) in enumerate(zip(rows, keys)):
        v = have.get(key) if key else None
        sim = speaker.similarity_to(profile, v)
        updates[row_key(r)] = None if sim is None else round(sim, 3)
        if idx not in counted:
            on_progress()
    return apply_updates(path, updates)


def clear_sims(days):
    """After a profile reset, no row may keep a stale score."""
    changed = 0
    for path in days:
        with open(path, encoding="utf-8") as f:
            rows = [json.loads(line) for line in f if line.strip()]
        if not any("sim" in r for r in rows):
            continue
        updates = {row_key(r): None for r in rows}
        changed += apply_updates(path, updates)
    return changed


def acquire_self_lock():
    for _ in range(2):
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
                age = time.time() - LOCK.stat().st_mtime
            except OSError:
                return False
            # dead owner (crash, reboot) is detected at once; a live one is
            # also expected to refresh the heartbeat on every progress tick
            if owner and config.pid_alive(owner) and age < 180:
                return False
            if not owner and age < 180:
                return False
            try:
                os.remove(LOCK)
            except OSError:
                return False
        except OSError:
            return False
    return False


def run_once():
    """One pass over every day; False when another worker already holds the lock."""
    if not acquire_self_lock():
        return False

    done = 0
    rows_total = 0
    try:
        # claim the work before any waiting so a second launch does not spawn
        write_state(True, 0, 0)
        if not wait_for_pipeline():
            write_state(False, 0, 0)
            return True

        days = sorted(glob.glob(str(config.TRANS / "*.jsonl")))
        profile = speaker.load_profile()
        if profile is None:
            clear_sims(days)
            write_state(False, 0, 0)
            return True

        for path in days:
            with open(path, encoding="utf-8") as f:
                rows_total += sum(1 for line in f if line.strip())

        write_state(True, 0, rows_total)

        def on_progress():
            nonlocal done
            done += 1
            if done % 25 == 0:
                write_state(True, done, rows_total)

        for path in days:
            process_day(path, profile, on_progress)
        write_state(False, done, rows_total)
    except Exception as e:
        # a failed state write must not hide the original error or leave
        # "running" forever with the lock already gone
        try:
            write_state(False, done, rows_total)
        except Exception as e2:
            print(f"rerate state write failed: {e2}", flush=True)
        print(f"rerate stopped: {e}", flush=True)
    finally:
        try:
            config.prune_cache()
        except Exception:
            pass
        try:
            os.remove(LOCK)
        except OSError:
            pass
    return True


def main():
    while True:
        if not run_once():
            return
        # a mark arrived while this pass was running: go once more with the
        # updated profile instead of leaving earlier rows with old scores
        if AGAIN.exists():
            try:
                AGAIN.unlink()
            except OSError:
                pass
            continue
        return


if __name__ == "__main__":
    main()
