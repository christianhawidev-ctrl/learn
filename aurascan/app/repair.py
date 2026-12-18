"""AuraScan database rescue.

    python -m app.repair            (or double-click REPAIR-DATABASE.bat)
    python -m app.repair --auto     (no questions: picks the recommended choice)
    python -m app.repair --check    (only check, change nothing)

What it does, step by step (nothing is ever deleted):
  1. Makes sure AuraScan is not running (a running AuraScan would keep damaging the file).
  2. Copies data/facerec.db (+ facerec.db-wal, facerec.db-shm) into data/repair-backup-<date-time>/.
  3. Checks the database. A very common cause is a facerec.db-wal file that belongs to a different copy of the
     database (for example after "git pull", copying the folder or a cloud-sync program while AuraScan ran).
     It tries the database with and without that file.
  4. Rescues every readable row into a brand-new clean database, table by table (row by row where a page
     is damaged), and counts what was rescued.
  5. Compares it with the newest healthy automatic backup (data/backups/aurascan-*.zip) and uses whichever
     has more of your people, faces and records. You can choose.
  6. Puts the clean database in place and checks it again.
"""
from __future__ import annotations

import argparse
import os
import shutil
import socket
import sqlite3
import sys
import tempfile
import time
import zipfile
from datetime import datetime
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
KEY_TABLES = ("people", "faces", "attendance", "events", "users", "settings")


def say(msg=""):
    try:
        print(msg, flush=True)
    except Exception:
        print(msg.encode("ascii", "replace").decode(), flush=True)


def data_dir() -> Path:
    return Path(os.environ.get("AURASCAN_DATA") or BASE / "data")


# --------------------------------------------------------------------------- checks
def check(path: Path, wal=True, quick=True):
    """(ok, message). Use on COPIES: opening a database can finish (apply) its journal."""
    if not path.exists():
        return False, "file missing"
    try:
        con = sqlite3.connect(str(path), timeout=5)
        try:
            rows = con.execute("PRAGMA quick_check" if quick else "PRAGMA integrity_check").fetchmany(5)
            msg = "; ".join(r[0] for r in rows)
            con.execute("SELECT COUNT(*) FROM sqlite_master").fetchone()
            return msg == "ok", msg
        finally:
            con.close()
    except sqlite3.DatabaseError as e:
        return False, str(e)


def counts(path: Path):
    out = {}
    try:
        con = sqlite3.connect(str(path), timeout=5)
        for t in KEY_TABLES:
            try:
                out[t] = con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
            except Exception:
                out[t] = None
        newest = None
        for t, col in (("events", "ts"), ("attendance", "check_in"), ("audit", "ts")):
            try:
                v = con.execute(f"SELECT MAX({col}) FROM {t} WHERE typeof({col})='text'").fetchone()[0]
                if v and isinstance(v, str) and v[:1].isdigit() and (newest is None or v > newest):
                    newest = v
            except Exception:
                pass
        out["newest"] = newest
        con.close()
    except Exception:
        pass
    return out


def _port_open(port):
    s = socket.socket()
    s.settimeout(0.5)
    try:
        return s.connect_ex(("127.0.0.1", int(port))) == 0
    except Exception:
        return False
    finally:
        s.close()


def is_running(data: Path):
    """True if AuraScan seems to be running. Never writes to the database: a write (or an exclusive lock) would make
    SQLite fold a mismatched journal file into facerec.db and damage the very file we want to rescue."""
    ports = {int(os.environ.get("AURASCAN_PORT", 8000) or 8000)}
    try:                                               # the launcher notes its port while it runs
        info = (data / "aurascan.running").read_text(encoding="utf-8").split()
        if info:
            ports.add(int(info[-1]))
    except Exception:
        pass
    if any(_port_open(p) for p in ports):
        return True
    db = data / "facerec.db"
    if db.exists():
        if os.name == "nt":                            # Windows: a file another program has open cannot be renamed
            probe = db.with_name("facerec.db.running-check")
            try:
                os.rename(db, probe)
            except PermissionError:
                return True
            except OSError:
                pass
            else:
                for _ in range(20):
                    try:
                        os.rename(probe, db)
                        break
                    except OSError:
                        time.sleep(0.25)
        try:                                           # read-only: a locked database (rollback-journal mode) is busy
            con = sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True, timeout=1)
            try:
                con.execute("SELECT COUNT(*) FROM sqlite_master").fetchone()
            finally:
                con.close()
        except sqlite3.OperationalError as e:
            if "locked" in str(e).lower() or "busy" in str(e).lower():
                return True
        except sqlite3.DatabaseError:
            pass
    return False


# --------------------------------------------------------------------------- rescue
def salvage(src: Path, dst: Path, log=say):
    """Copy every readable row from src into a fresh database dst. Returns (rescued, lost) per table."""
    if dst.exists():
        dst.unlink()
    s = sqlite3.connect(str(src), timeout=5)
    s.text_factory = lambda b: b.decode("utf-8", "replace")   # text stays text (bad bytes become �); blobs stay blobs
    d = sqlite3.connect(str(dst))
    d.text_factory = bytes
    schema = []
    try:
        schema = s.execute("SELECT type, name, tbl_name, sql FROM sqlite_master WHERE sql IS NOT NULL").fetchall()
    except sqlite3.DatabaseError as e:
        log(f"   The list of tables itself is damaged ({e}).")
        s.close(); d.close()  # noqa: E702
        return None
    dec = lambda b: b.decode("utf-8", "replace") if isinstance(b, bytes) else b  # noqa: E731
    tables = [(dec(n), dec(q)) for t, n, tn, q in schema if dec(t) == "table" and not dec(n).startswith("sqlite_")]
    others = [(dec(t), dec(n), dec(q)) for t, n, tn, q in schema if dec(t) in ("index", "trigger", "view") and not dec(n).startswith("sqlite_")]
    d.execute("PRAGMA foreign_keys=OFF")
    report = {}
    for name, sql in tables:
        try:
            d.execute(sql)
        except Exception as e:
            log(f"   ! could not recreate table {name}: {e}")
            continue
        cols = [dec(r[1]) for r in d.execute(f'PRAGMA table_info("{name}")')]
        qcols = ", ".join(f'"{c}"' for c in cols)
        ins = f'INSERT OR IGNORE INTO "{name}" ({qcols}) VALUES ({", ".join("?" * len(cols))})'
        good = lost = 0
        try:                                    # fast path: the whole table reads fine
            rows = s.execute(f'SELECT {qcols} FROM "{name}"').fetchall()
            d.executemany(ins, rows)
            good = len(rows)
        except sqlite3.DatabaseError:
            d.execute(f'DELETE FROM "{name}"')
            try:
                hi = s.execute(f'SELECT MAX(rowid) FROM "{name}"').fetchone()[0] or 0
            except sqlite3.DatabaseError:
                hi = 0
            if not hi:                          # no rowid range: walk the table until it breaks
                try:
                    for r in s.execute(f'SELECT {qcols} FROM "{name}"'):
                        d.execute(ins, r)
                        good += 1
                except sqlite3.DatabaseError:
                    lost += 1
            else:
                step = 200
                for a in range(0, hi + 1, step):
                    try:
                        rows = s.execute(f'SELECT {qcols} FROM "{name}" WHERE rowid BETWEEN ? AND ?', (a, a + step - 1)).fetchall()
                        d.executemany(ins, rows)
                        good += len(rows)
                    except sqlite3.DatabaseError:
                        for rid in range(a, a + step):      # damaged page: one row at a time
                            try:
                                r = s.execute(f'SELECT {qcols} FROM "{name}" WHERE rowid=?', (rid,)).fetchone()
                                if r:
                                    d.execute(ins, r)
                                    good += 1
                            except sqlite3.DatabaseError:
                                lost += 1
        report[name] = (good, lost)
        d.commit()
    for t, n, sql in others:
        try:
            d.execute(sql)
        except Exception:
            pass                               # e.g. a UNIQUE index that the rescued rows no longer satisfy
    d.commit()
    s.close()
    d.execute("VACUUM")
    d.close()
    return report


def newest_backup(data: Path, tmp: Path):
    """The newest automatic/manual backup whose database is healthy: (zip path, extracted db path, created)."""
    bdir = data / "backups"
    if not bdir.exists():
        return None
    for z in sorted(bdir.glob("aurascan-*.zip"), key=lambda p: p.stat().st_mtime, reverse=True)[:15]:
        try:
            with zipfile.ZipFile(z) as zf:
                if "facerec.db" not in zf.namelist():
                    continue
                out = tmp / f"bk-{z.stem}.db"
                with zf.open("facerec.db") as fsrc, open(out, "wb") as fdst:
                    shutil.copyfileobj(fsrc, fdst)
            ok, _ = check(out)
            if ok:
                return z, out, datetime.fromtimestamp(z.stat().st_mtime).strftime("%Y-%m-%d %H:%M")
        except Exception:
            continue
    return None


def score(c):
    return ((c.get("faces") or 0) * 3 + (c.get("people") or 0) * 3 + (c.get("attendance") or 0) + (c.get("events") or 0) // 4,
            c.get("newest") or "")


def fmt(c):
    return (f"people {c.get('people') if c.get('people') is not None else '?'} · face prints {c.get('faces') if c.get('faces') is not None else '?'} · "
            f"attendance {c.get('attendance') if c.get('attendance') is not None else '?'} · sightings {c.get('events') if c.get('events') is not None else '?'}"
            f" · newest record {c.get('newest') or '?'}")


def repair(auto=False, only_check=False, interactive=None) -> bool:
    data = data_dir()
    db = data / "facerec.db"
    wal, shm = data / "facerec.db-wal", data / "facerec.db-shm"
    if interactive is None:
        interactive = (not auto) and sys.stdin is not None and sys.stdin.isatty()
    line = "=" * 64
    say(f"\n  {line}\n   AuraScan database rescue\n  {line}\n   Data folder: {data}")
    if not db.exists():
        say("   There is no database yet (data\\facerec.db). Nothing to repair: just start AuraScan.")
        return True
    if is_running(data):
        say("\n   AuraScan is still running. Close its black window first (or press Ctrl+C in it), then run this again.")
        say("   (If it is closed: another program may have the file open - OneDrive/Google Drive sync, DB Browser,")
        say("    or a second AuraScan window. Close it, or restart the computer, then run this again.)")
        return False
    ok, msg = check_original(data)
    if ok:
        say("\n   ✓ The database is healthy. Nothing needed repairing.")
        return True
    say(f"\n   The database is damaged: {msg}")
    if only_check:
        return False

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    keep = data / f"repair-backup-{stamp}"
    keep.mkdir(parents=True, exist_ok=True)
    for f in (db, wal, shm):
        if f.exists():
            shutil.copy2(f, keep / f.name)
    say(f"   1/4  A copy of the damaged files is kept in: {keep}")

    with tempfile.TemporaryDirectory(dir=str(data)) as td:
        tdp = Path(td)
        cands = []                                    # (label, path, counts)
        # A: the database together with its -wal file (newest data)
        a = tdp / "with-wal.db"
        shutil.copy2(db, a)
        if wal.exists():
            shutil.copy2(wal, tdp / "with-wal.db-wal")
        # B: the database WITHOUT the -wal file (if the -wal belongs to another copy, this is the healthy one)
        b = tdp / "no-wal.db"
        shutil.copy2(db, b)
        say("   2/4  Checking the database with and without its journal file …")
        has_wal = wal.exists() and wal.stat().st_size > 0
        pairs = (("the database with its journal (newest data)", a), ("the database without its journal", b)) if has_wal \
            else (("the database", a),)
        for label, path in pairs:
            okk, m = check(path)
            if okk:
                cands.append((label + " - healthy as it is", path, counts(path)))
                say(f"        ✓ {label}: healthy")
            else:
                say(f"        ✗ {label}: {m}")
        if not cands:
            say("   3/4  Rescuing every readable row into a new clean database …")
            for label, path in ((("rescued (with journal)", a), ("rescued (without journal)", b)) if has_wal else (("rescued", a),)):
                out = tdp / f"rescued-{path.stem}.db"
                try:
                    rep = salvage(path, out, log=say)
                except sqlite3.DatabaseError as e:
                    say(f"        ✗ {label}: {e}")
                    rep = None
                if rep is None:
                    continue
                okk, m = check(out)
                if not okk:
                    say(f"        ✗ {label}: the result is not clean ({m})")
                    continue
                lost = sum(v[1] for v in rep.values())
                cands.append((label + (f", {lost} damaged rows could not be read" if lost else ", every readable row copied"), out, counts(out)))
                say(f"        ✓ {label}: " + ", ".join(f"{t} {rep[t][0]}" for t in ("people", "faces", "attendance", "events") if t in rep)
                    + (f" ({lost} damaged rows lost)" if lost else ""))
                if not lost:
                    break
        else:
            say("   3/4  No row rescue needed.")
        bk = newest_backup(data, tdp)
        if bk:
            cands.append((f"the automatic backup of {bk[2]} ({bk[0].name})", bk[1], counts(bk[1])))
        if not cands:
            say("\n   ✗ Nothing could be rescued and there is no healthy backup.\n"
                f"     Your damaged files are safe in {keep}. Send that folder to support.")
            return False
        best = max(range(len(cands)), key=lambda i: score(cands[i][2]))
        say("\n   4/4  Choices:")
        for i, (label, _, c) in enumerate(cands):
            say(f"     {i + 1}. {label}{'   <- recommended' if i == best else ''}\n        {fmt(c)}")
        pick = best
        if interactive and len(cands) > 1:
            try:
                ans = input(f"\n   Type the number to use and press Enter (just Enter = {best + 1}): ").strip()
                if ans.isdigit() and 1 <= int(ans) <= len(cands):
                    pick = int(ans) - 1
            except EOFError:
                pass
        label, path, c = cands[pick]
        # put it in place
        for f in (wal, shm):
            if f.exists():
                f.unlink()
        tmpdst = data / "facerec.db.repaired"
        con = sqlite3.connect(str(path))
        out = sqlite3.connect(str(tmpdst))
        with out:
            con.backup(out)
        con.close()
        out.execute("PRAGMA journal_mode=WAL")
        out.close()
        os.replace(tmpdst, db)
        for f in (wal, shm):
            if f.exists() and f.stat().st_size == 0:
                try:
                    f.unlink()
                except Exception:
                    pass
    ok, msg = check(db, quick=False)
    if not ok:
        say(f"\n   ✗ The final check failed ({msg}). Your original files are safe in {keep}.")
        return False
    say(f"\n   ✓ Repaired, using {label}.\n     {fmt(counts(db))}\n"
        f"     The damaged original stays in {keep} (delete it later when all is well).\n"
        f"  {line}\n   You can now start AuraScan again.\n  {line}\n")
    return True


def check_original(data: Path):
    """Check data/facerec.db (and that its journal belongs to it) without changing anything."""
    ok, msg = _check_original(data)
    if ok:
        mm = journal_mismatch(data)
        if mm:
            return False, mm
    return ok, msg


def journal_mismatch(data: Path):
    """A journal (facerec.db-wal) copied from ANOTHER copy of AuraScan can make the database look healthy but nearly
    empty. Compare the database with and without its journal; a big unexplained loss means the journal does not belong."""
    db, wal = data / "facerec.db", data / "facerec.db-wal"
    try:
        if not wal.exists() or wal.stat().st_size == 0:
            return ""
        with tempfile.TemporaryDirectory(dir=str(data)) as td:
            a, b = Path(td) / "a.db", Path(td) / "b.db"
            shutil.copy2(db, a); shutil.copy2(wal, Path(td) / "a.db-wal")  # noqa: E702
            shutil.copy2(db, b)
            if not check(b)[0]:
                return ""                              # without the journal it is no better: nothing to compare
            ca, cb = counts(a), counts(b)
        for t in ("people", "faces", "users", "settings"):
            if cb.get(t) is not None and ca.get(t) is None:
                return f"the journal file (facerec.db-wal) does not belong to this database: table '{t}' disappears with it"
        for t in ("people", "faces"):
            x, y = ca.get(t) or 0, cb.get(t) or 0
            if y - x > 10 and x < y * 0.5:
                return (f"the journal file (facerec.db-wal) does not belong to this database: "
                        f"{t} drop from {y} to {x} with it")
    except Exception:
        return ""
    return ""


def _check_original(data: Path):
    """Check data/facerec.db without changing it: read-only first (fast, writes nothing), else on a copy."""
    db, wal = data / "facerec.db", data / "facerec.db-wal"
    try:
        con = sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True, timeout=5)
        try:
            rows = con.execute("PRAGMA quick_check").fetchmany(5)
            msg = "; ".join(r[0] for r in rows)
            return msg == "ok", msg
        finally:
            con.close()
    except sqlite3.OperationalError as e:
        if "malformed" in str(e).lower():
            return False, str(e)
    except sqlite3.DatabaseError as e:                 # "malformed", "not a database", ...
        return False, str(e)
    with tempfile.TemporaryDirectory(dir=str(data)) as td:          # could not open read-only: check a copy
        probe = Path(td) / "facerec.db"
        shutil.copy2(db, probe)
        if wal.exists():
            shutil.copy2(wal, Path(td) / "facerec.db-wal")
        return check(probe)


def startup_check(data: Path) -> bool:
    """Called by the launcher before AuraScan starts. Returns False if AuraScan should not start."""
    db = data / "facerec.db"
    if not db.exists():
        return True
    try:
        ok, msg = check_original(data)
    except OSError:
        return True                    # cannot copy (disk full / locked): let AuraScan try as before
    if ok:
        return True
    line = "=" * 64
    say(f"\n  {line}\n   AuraScan's database is damaged ({msg}).\n"
        f"   This usually happens when the data folder was copied, synced or changed by git\n"
        f"   while AuraScan was running. It can almost always be rescued.\n  {line}")
    if sys.stdin is not None and sys.stdin.isatty():
        try:
            ans = input("   Repair it now? A copy of the damaged file is kept first. [Y/n] ").strip().lower()
        except EOFError:
            ans = "n"
        if ans in ("", "y", "yes", "ndiyo", "ndio"):
            return repair(auto=False, interactive=True)
    say("   Double-click REPAIR-DATABASE.bat (or run: python -m app.repair), then start AuraScan again.\n")
    return False


def main():
    ap = argparse.ArgumentParser(prog="python -m app.repair", description="Rescue a damaged AuraScan database")
    ap.add_argument("--auto", action="store_true", help="no questions: use the recommended choice")
    ap.add_argument("--check", action="store_true", help="only check, change nothing")
    a = ap.parse_args()
    ok = repair(auto=a.auto, only_check=a.check)
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
