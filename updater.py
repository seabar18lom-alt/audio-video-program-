"""Self-updater for Lyrics Sync Maker - no git required.

The app is shipped as a ZIP download and is often run on a PC without git.
This module checks the GitHub API for the newest commit on ``main``, downloads
the branch ZIP, and replaces only the program's own code files.  Everything the
user made is left alone:

* ``.venv/`` (installed packages), ``.git/`` and ``.app_version`` are never
  touched.
* Only code files are written: root ``*.py`` / ``*.bat`` / ``requirements-*.txt``
  / ``README*`` / ``CHANGELOG*`` / ``TEST_RESULTS*``, plus ``lyricsync/*.py`` and
  ``tests/*.py``.  Project files, images, videos, ``ffmpeg/`` and any other user
  file are not in that list, so they are never replaced or deleted.
* ``requirements-ui.txt`` / ``requirements-ai.txt`` are re-installed only when
  their content hash changed since the last update.

Every failure (offline, GitHub rate limit, timeout, broken ZIP, locked file)
ends with the old version left in place so ``main.py`` can still start.  Batch
files that are currently running (``run.bat`` / ``update.bat``) are saved as
``<name>.new`` and applied by the next update that is started by another file.

The module uses the Python standard library only and runs on Python 3.11.

Usage:
    python updater.py                 # verbose check and update
    python updater.py --quick --quiet # short check used by run.bat
    python updater.py --record        # store current SHA + requirements hashes
    python updater.py --help
"""

from __future__ import annotations

import argparse
import fnmatch
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
import time
import urllib.error
import urllib.request
import zipfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

REPO = "seabar18lom-alt/audio-video-program-"
BRANCH = "main"
DEFAULT_API_URL = "https://api.github.com/repos/%s/commits/%s" % (REPO, BRANCH)
DEFAULT_ZIP_URL = "https://github.com/%s/archive/refs/heads/%s.zip" % (REPO, BRANCH)
USER_AGENT = "LyricsSyncMaker-Updater/1.0"

VERSION_FILE = ".app_version"
LOG_FILE = "update.log"
REQUIREMENTS_FILES = ("requirements-ui.txt", "requirements-ai.txt")

# Root files that belong to the program.  Anything not listed here is user data.
ROOT_FILES = {"main.py", "diagnose.py", "updater.py", ".gitattributes"}
ROOT_PATTERNS = ("*.bat", "requirements-*.txt", "README*", "CHANGELOG*", "TEST_RESULTS*")
CODE_DIRS = ("lyricsync", "tests")

# Guards against a hostile or broken archive.
MAX_ZIP_BYTES = 80 * 1024 * 1024
MAX_UNPACKED_BYTES = 200 * 1024 * 1024
SHA_RE = re.compile(r"^[0-9a-fA-F]{7,64}$")

_QUIET = False
_LOG_DIR = None


class UpdateError(Exception):
    """A recoverable update failure: the old version stays in place."""


def log(message, quiet=False):
    """Print to the console and append to update.log."""
    line = "%s %s" % (datetime.now().strftime("%Y-%m-%d %H:%M:%S"), message)
    if not (_QUIET and quiet):
        try:
            print(message)
        except Exception:
            pass
    try:
        path = (_LOG_DIR or Path(__file__).resolve().parent) / LOG_FILE
        if path.exists() and path.stat().st_size > 512 * 1024:
            path.unlink()
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(line + "\n")
    except Exception:
        pass


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def _now():
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def read_version(app_dir):
    path = app_dir / VERSION_FILE
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def write_version(app_dir, data):
    path = app_dir / VERSION_FILE
    tmp = app_dir / (VERSION_FILE + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def _request(url, timeout):
    return urllib.request.urlopen(
        urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/vnd.github+json"}),
        timeout=timeout,
    )


def check_latest_sha(api_url, timeout):
    """Return (sha, reason).  sha is None when GitHub cannot be asked."""
    try:
        with _request(api_url, timeout) as response:
            status = getattr(response, "status", 200)
            if status != 200:
                return None, "GitHub returned HTTP %s" % status
            payload = json.loads(response.read(2 * 1024 * 1024).decode("utf-8", "replace"))
    except urllib.error.HTTPError as exc:
        if exc.code in (403, 429):
            return None, "GitHub rate limit or access denied (HTTP %s)" % exc.code
        return None, "GitHub returned HTTP %s" % exc.code
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
        return None, "network unavailable (%s)" % exc
    sha = payload.get("sha") if isinstance(payload, dict) else None
    if not isinstance(sha, str) or not SHA_RE.match(sha):
        return None, "GitHub answer had no usable commit SHA"
    return sha, ""


def download_zip(zip_url, destination, timeout, deadline):
    """Download the branch ZIP into destination.  Returns the byte count."""
    total = 0
    try:
        with _request(zip_url, timeout) as response:
            with open(destination, "wb") as handle:
                while True:
                    if deadline is not None and time.monotonic() > deadline:
                        raise TimeoutError("download deadline reached")
                    chunk = response.read(64 * 1024)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > MAX_ZIP_BYTES:
                        raise UpdateError("archive is larger than %d bytes" % MAX_ZIP_BYTES)
                    handle.write(chunk)
    except urllib.error.HTTPError as exc:
        raise UpdateError("ZIP download returned HTTP %s" % exc.code)
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise UpdateError("ZIP download failed (%s)" % exc)
    if total == 0:
        raise UpdateError("ZIP download was empty")
    return total


def _safe_relpath(rel):
    if not rel or rel.startswith("/") or "\\" in rel or ":" in rel:
        return False
    parts = rel.split("/")
    return all(part not in ("", ".", "..") for part in parts)


def is_code_path(rel):
    """True only for files the updater is allowed to replace."""
    if not _safe_relpath(rel):
        return False
    parts = rel.split("/")
    if "__pycache__" in parts:
        return False
    if len(parts) == 1:
        name = parts[0]
        if name in ROOT_FILES:
            return True
        return any(fnmatch.fnmatch(name, pattern) for pattern in ROOT_PATTERNS)
    if parts[0] in CODE_DIRS:
        return parts[-1].endswith(".py")
    return False


def inspect_zip(zip_path):
    """Validate the archive and return {relative path: member name} for code files."""
    try:
        with zipfile.ZipFile(zip_path) as archive:
            bad = archive.testzip()
            if bad is not None:
                raise UpdateError("archive is corrupt (%s)" % bad)
            names = [info.filename for info in archive.infolist() if not info.filename.endswith("/")]
            roots = {name.split("/")[0] for name in names if name}
            if len(roots) != 1:
                raise UpdateError("archive has an unexpected layout")
            root = roots.pop()
            if not root or not _safe_relpath(root):
                raise UpdateError("archive root folder is invalid")

            members = {}
            total = 0
            for info in archive.infolist():
                if info.filename.endswith("/"):
                    continue
                if (info.external_attr >> 16) & 0o170000 == 0o120000:
                    raise UpdateError("archive contains a symbolic link")
                parts = info.filename.split("/")
                if len(parts) < 2:
                    continue
                rel = "/".join(parts[1:])
                total += info.file_size
                if total > MAX_UNPACKED_BYTES:
                    raise UpdateError("archive is larger than %d bytes unpacked" % MAX_UNPACKED_BYTES)
                if not _safe_relpath(rel):
                    raise UpdateError("archive contains an unsafe path")
                if is_code_path(rel):
                    members[rel] = info.filename
            if "main.py" not in members:
                raise UpdateError("archive does not contain main.py")
            return members
    except zipfile.BadZipFile as exc:
        raise UpdateError("archive is corrupt (%s)" % exc)


def _atomic_write(target, data):
    tmp = target.parent / (".~%s.%d.tmp" % (target.name, os.getpid()))
    try:
        with open(tmp, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, target)
    finally:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass


def apply_pending_batches(app_dir, quiet=True):
    """Install '<name>.bat.new' files saved by an earlier run when possible."""
    for pending in sorted(app_dir.glob("*.bat.new")):
        target = app_dir / pending.name[:-4]
        if target.name not in KNOWN_BATCHES:
            continue
        try:
            os.replace(pending, target)
            log("Applied pending batch update: %s" % target.name, quiet=quiet)
        except OSError:
            # Still running (run.bat) or locked: try again next time.
            continue


KNOWN_BATCHES = {
    "run.bat",
    "update.bat",
    "setup_and_run.bat",
    "install_ui.bat",
    "install_ai.bat",
    "diagnose.bat",
    "run_tests.bat",
    "run_using_v01.bat",
}


def _run_pip(python_exe, requirements_name, app_dir):
    import subprocess

    log("Installing changed dependencies: %s" % requirements_name)
    env = dict(os.environ)
    env["PYTHONUTF8"] = "1"
    command = [python_exe, "-m", "pip", "install", "--disable-pip-version-check", "-r", requirements_name]
    if not _QUIET:
        subprocess.run(command, cwd=str(app_dir), env=env, check=True)
        return
    result = subprocess.run(
        command,
        cwd=str(app_dir),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    if result.returncode != 0:
        tail = " | ".join((result.stdout or "").strip().splitlines()[-3:])
        raise UpdateError("pip install failed for %s: %s" % (requirements_name, tail))


def _rollback(written):
    """Restore files written in this run.  written = [(target, backup or None)]."""
    for target, backup in reversed(written):
        try:
            if backup is None:
                if target.exists():
                    target.unlink()
            else:
                shutil.copy2(backup, target)
        except OSError:
            log("Could not restore %s" % target.name)


def apply_update(app_dir, zip_path, skip_batches):
    """Replace code files from zip_path.  Returns (sha-less) metadata on success.

    Raises UpdateError after restoring every file when anything fails.
    """
    members = inspect_zip(zip_path)
    backup_dir = Path(tempfile.mkdtemp(prefix="lyricsync-update-"))
    written = []
    pending = []
    try:
        with zipfile.ZipFile(zip_path) as archive:
            for rel in sorted(members):
                target = app_dir / rel
                if target.exists() and target.is_dir():
                    continue
                data = archive.read(members[rel])
                current = None
                if target.exists():
                    try:
                        current = target.read_bytes()
                    except OSError:
                        current = None
                if current == data:
                    continue

                # Never rewrite the batch file that is executing this update.
                if target.suffix.lower() == ".bat" and rel in skip_batches:
                    _atomic_write(target.with_name(target.name + ".new"), data)
                    pending.append(target.name)
                    continue

                backup = None
                if target.exists():
                    backup = backup_dir / rel
                    backup.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(target, backup)
                target.parent.mkdir(parents=True, exist_ok=True)
                try:
                    _atomic_write(target, data)
                except OSError as exc:
                    if target.suffix.lower() == ".bat":
                        # Another copy of the app may hold the file open.
                        _atomic_write(target.with_name(target.name + ".new"), data)
                        pending.append(target.name)
                        log("Saved %s.new (file is in use; applied next time)" % target.name)
                        continue
                    raise UpdateError("could not write %s (%s)" % (rel, exc))
                written.append((target, backup))

            changed = []
            hashes = {}
            for name in REQUIREMENTS_FILES:
                if name not in members:
                    continue
                data = archive.read(members[name])
                hashes[name] = sha256_bytes(data)
                previous = (read_version(app_dir).get("requirements") or {}).get(name)
                if name == "requirements-ai.txt" and not (app_dir / ".venv" / "ai-installed.ok").exists():
                    continue
                if previous != hashes[name]:
                    changed.append(name)

        # Dependencies first: if this fails, roll back so old code and old
        # package set stay consistent.
        for name in changed:
            try:
                _run_pip(sys.executable, name, app_dir)
            except Exception as exc:
                raise UpdateError("dependency install failed for %s (%s)" % (name, exc))

        return hashes, pending
    except Exception as exc:
        _rollback(written)
        for name in pending:
            try:
                (app_dir / (name + ".new")).unlink()
            except OSError:
                pass
        if isinstance(exc, UpdateError):
            raise
        raise UpdateError(str(exc))
    finally:
        shutil.rmtree(backup_dir, ignore_errors=True)


def record_state(app_dir):
    """Store requirements hashes without changing any file.

    The commit SHA is deliberately not touched: the ZIP a user installed from
    may be older than the newest commit, and recording the newest SHA here
    would make the first automatic update skip the files the user just got.
    """
    version = read_version(app_dir)
    hashes = {}
    for name in REQUIREMENTS_FILES:
        path = app_dir / name
        try:
            hashes[name] = sha256_bytes(path.read_bytes())
        except OSError:
            continue
    version["requirements"] = hashes
    version["recorded_at"] = _now()
    write_version(app_dir, version)
    log("Recorded the installed dependency state.", quiet=True)


def main(argv=None):
    global _QUIET, _LOG_DIR
    parser = argparse.ArgumentParser(description="Update Lyrics Sync Maker without git.")
    parser.add_argument("--app-dir", default=str(Path(__file__).resolve().parent),
                        help="folder that contains main.py (default: this file's folder)")
    parser.add_argument("--api-url", default=DEFAULT_API_URL)
    parser.add_argument("--zip-url", default=DEFAULT_ZIP_URL)
    parser.add_argument("--quick", action="store_true", help="short timeouts, used at startup")
    parser.add_argument("--quiet", action="store_true", help="only print important lines")
    parser.add_argument("--record", action="store_true",
                        help="only record the installed dependency hashes")
    parser.add_argument("--skip-bat", action="append", default=[],
                        help="batch file that is currently running and must not be replaced")
    parser.add_argument("--api-timeout", type=float, default=None)
    parser.add_argument("--download-timeout", type=float, default=None)
    args = parser.parse_args(argv)

    _QUIET = args.quiet
    app_dir = Path(args.app_dir).resolve()
    _LOG_DIR = app_dir
    api_timeout = args.api_timeout if args.api_timeout is not None else (3.0 if args.quick else 6.0)
    download_timeout = args.download_timeout if args.download_timeout is not None else (10.0 if args.quick else 30.0)
    deadline = time.monotonic() + (25.0 if args.quick else 180.0)

    if not (app_dir / "main.py").exists():
        log("Update skipped: main.py not found in %s" % app_dir)
        return 1

    if args.record:
        try:
            record_state(app_dir)
            return 0
        except Exception as exc:
            log("Recording the version failed: %s" % exc)
            return 1

    try:
        apply_pending_batches(app_dir)
    except OSError as exc:
        log("Pending batch update skipped (%s)" % exc, quiet=True)

    version = read_version(app_dir)
    sha, reason = check_latest_sha(args.api_url, api_timeout)
    if not sha:
        log("Update check skipped (%s). Starting the current version." % reason, quiet=True)
        return 0
    if version.get("sha") == sha:
        log("Already up to date (%s)." % sha[:8], quiet=True)
        return 0

    log("A newer version is available (%s). Updating..." % sha[:8], quiet=False)
    temp_dir = Path(tempfile.mkdtemp(prefix="lyricsync-zip-"))
    zip_path = temp_dir / "main.zip"
    try:
        download_zip(args.zip_url, zip_path, download_timeout, deadline)
        hashes, pending = apply_update(app_dir, zip_path, set(args.skip_bat))
    except UpdateError as exc:
        log("Update skipped (%s). Starting the current version." % exc, quiet=True)
        return 0
    except Exception as exc:
        log("Update skipped (%s). Starting the current version." % exc, quiet=True)
        return 0
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)

    new_version = read_version(app_dir)
    new_version.update({
        "sha": sha,
        "updated_at": _now(),
        "requirements": hashes,
    })
    try:
        write_version(app_dir, new_version)
    except OSError as exc:
        log("The update was applied but its version stamp failed (%s)." % exc)
        return 0

    message = "Update complete (%s)." % sha[:8]
    if pending:
        message += " %s will be updated by the next manual update." % ", ".join(sorted(pending))
    log(message)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
