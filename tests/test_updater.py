"""Tests for updater.py - the git-free one-click updater.

Network calls are mocked with a localhost HTTP server (no GitHub traffic).
pip is never executed: updater._run_pip is replaced by a recorder.
"""

import hashlib
import io
import json
import os
import sys
import threading
import time
import unittest
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

import updater  # noqa: E402

NEW_SHA = "a" * 40
OLD_SHA = "b" * 40


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def do_GET(self):
        route = self.server.routes.get(self.path)
        if route is None:
            self.send_response(404)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        body, content_type, delay = route
        if delay:
            time.sleep(delay)
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        try:
            self.wfile.write(body)
        except OSError:
            pass

    def log_message(self, *args):
        pass


class _Server:
    def __init__(self, routes):
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self.httpd.daemon_threads = True
        self.httpd.routes = routes
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    def __enter__(self):
        self.thread.start()
        return "http://127.0.0.1:%d" % self.httpd.server_address[1]

    def __exit__(self, *exc):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=5)


def make_zip(files):
    """Build a GitHub-style branch ZIP in memory."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in files.items():
            if isinstance(data, str):
                data = data.encode("utf-8")
            archive.writestr("audio-video-program--main/" + name, data)
    return buffer.getvalue()


def api_body(sha=NEW_SHA):
    return json.dumps({"sha": sha, "commit": {"message": "test"}}).encode("utf-8")


class UpdaterTest(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "lyricsync").mkdir()
        (self.root / "lyricsync" / "__init__.py").write_text("old init\n")
        (self.root / "main.py").write_text("old main\n")
        (self.root / "requirements-ui.txt").write_text("PySide6>=6.7,<7\n")
        (self.root / "requirements-ai.txt").write_text("stable-ts>=2.19\n")
        (self.root / "run.bat").write_bytes(b"@echo off\r\nrem old\r\n")
        (self.root / ".venv" / "Scripts").mkdir(parents=True)
        (self.root / ".venv" / "Scripts" / "python.exe").write_bytes(b"fake python")
        (self.root / ".venv" / "ui-installed.ok").write_text("")
        (self.root / "song.json").write_text('{"title": "user project"}')
        (self.root / "output").mkdir()
        (self.root / "output" / "render.mp4").write_bytes(b"user video")
        (self.root / "projects").mkdir()
        (self.root / "projects" / "lyrics.lrc").write_text("[00:00]user lyric")
        (self.root / "projects" / "notes.bat").write_bytes(b"@echo off\r\nrem user\r\n")
        self.write_version(OLD_SHA, self.local_hashes())

        self.pip = mock.MagicMock()
        patcher = mock.patch.object(updater, "_run_pip", self.pip)
        patcher.start()
        self.addCleanup(patcher.stop)

    def tearDown(self):
        self.tmp.cleanup()

    # helpers -------------------------------------------------------------
    def local_hashes(self):
        return {
            name: hashlib.sha256((self.root / name).read_bytes()).hexdigest()
            for name in updater.REQUIREMENTS_FILES
        }

    def write_version(self, sha, hashes):
        (self.root / ".app_version").write_text(json.dumps({"sha": sha, "requirements": hashes}))

    def version(self):
        return json.loads((self.root / ".app_version").read_text())

    def run_updater(self, api_url, zip_url, *extra):
        return updater.main([
            "--app-dir", str(self.root),
            "--api-url", api_url,
            "--zip-url", zip_url,
            "--quiet",
            *extra,
        ])

    def serve(self, zip_bytes, sha=NEW_SHA, api_delay=0, zip_delay=0):
        routes = {
            "/api/commits/main": (api_body(sha), "application/json", api_delay),
            "/archive/main.zip": (zip_bytes, "application/zip", zip_delay),
        }
        return _Server(routes)

    # 1. normal: new version replaces code only ---------------------------
    def test_normal_update_replaces_code_and_keeps_user_files(self):
        zip_bytes = make_zip({
            "main.py": "new main\n",
            "lyricsync/__init__.py": "new init\n",
            "lyricsync/added.py": "print('new module')\n",
            "README.md": "new readme\n",
            "requirements-ui.txt": "PySide6>=6.7,<7\n",
        })
        with self.serve(zip_bytes) as base:
            code = self.run_updater(base + "/api/commits/main", base + "/archive/main.zip")

        self.assertEqual(code, 0)
        self.assertEqual((self.root / "main.py").read_text(), "new main\n")
        self.assertEqual((self.root / "lyricsync" / "__init__.py").read_text(), "new init\n")
        self.assertTrue((self.root / "lyricsync" / "added.py").exists())
        self.assertEqual((self.root / "README.md").read_text(), "new readme\n")

        # nothing the user made or installed changes
        self.assertEqual((self.root / "song.json").read_text(), '{"title": "user project"}')
        self.assertEqual((self.root / "output" / "render.mp4").read_bytes(), b"user video")
        self.assertEqual((self.root / "projects" / "lyrics.lrc").read_text(), "[00:00]user lyric")
        self.assertEqual((self.root / "projects" / "notes.bat").read_bytes(), b"@echo off\r\nrem user\r\n")
        self.assertEqual((self.root / ".venv" / "Scripts" / "python.exe").read_bytes(), b"fake python")
        self.assertEqual((self.root / "run.bat").read_bytes(), b"@echo off\r\nrem old\r\n")

        self.assertEqual(self.version()["sha"], NEW_SHA)
        self.pip.assert_not_called()

    # 2. normal: changed requirements run pip only for that file ----------
    def test_requirements_change_installs_only_changed_file(self):
        zip_bytes = make_zip({
            "main.py": "new main\n",
            "requirements-ui.txt": "PySide6>=6.8,<7\n",
            "requirements-ai.txt": "stable-ts>=2.20\n",
        })
        with self.serve(zip_bytes) as base:
            code = self.run_updater(base + "/api/commits/main", base + "/archive/main.zip")

        self.assertEqual(code, 0)
        self.pip.assert_called_once()
        args = self.pip.call_args.args
        self.assertEqual(args[1], "requirements-ui.txt")
        self.assertEqual(Path(args[2]), self.root)

        stored = self.version()["requirements"]
        self.assertEqual(stored["requirements-ui.txt"],
                         hashlib.sha256(b"PySide6>=6.8,<7\n").hexdigest())
        self.assertEqual(stored["requirements-ai.txt"],
                         hashlib.sha256(b"stable-ts>=2.20\n").hexdigest())

    def test_ai_requirements_install_only_when_ai_was_opted_in(self):
        (self.root / ".venv" / "ai-installed.ok").write_text("")
        zip_bytes = make_zip({
            "main.py": "new main\n",
            "requirements-ai.txt": "stable-ts>=2.20\n",
        })
        with self.serve(zip_bytes) as base:
            code = self.run_updater(base + "/api/commits/main", base + "/archive/main.zip")

        self.assertEqual(code, 0)
        self.pip.assert_called_once()
        self.assertEqual(self.pip.call_args.args[1], "requirements-ai.txt")

    def test_record_keeps_the_existing_sha_and_stores_hashes(self):
        updater.record_state(self.root)
        stored = self.version()
        self.assertEqual(stored["sha"], OLD_SHA)
        self.assertEqual(stored["requirements"], self.local_hashes())

    def test_first_update_without_version_file_installs_ui_requirements(self):
        (self.root / ".app_version").unlink()
        zip_bytes = make_zip({"main.py": "new main\n", "requirements-ui.txt": "PySide6>=6.7,<7\n"})
        with self.serve(zip_bytes) as base:
            code = self.run_updater(base + "/api/commits/main", base + "/archive/main.zip")

        self.assertEqual(code, 0)
        self.pip.assert_called_once()
        self.assertEqual(self.pip.call_args.args[1], "requirements-ui.txt")

    # 3. exception: offline / rate limit / timeout fall back ---------------
    def test_offline_and_rate_limited_keep_current_version(self):
        zip_bytes = make_zip({"main.py": "new main\n"})

        with self.subTest("offline"):
            code = self.run_updater("http://127.0.0.1:1/commits/main", "http://127.0.0.1:1/main.zip")
            self.assertEqual(code, 0)
            self.assertEqual((self.root / "main.py").read_text(), "old main\n")

        with self.subTest("rate limited 403"):
            routes = {"/api/commits/main": (b'{"message": "API rate limit"}', "application/json", 0)}
            with _Server(routes) as base:
                code = self.run_updater(base + "/api/commits/main", base + "/archive/main.zip")
            self.assertEqual(code, 0)
            self.assertEqual((self.root / "main.py").read_text(), "old main\n")

        with self.subTest("timeout"):
            server = self.serve(zip_bytes, api_delay=1.5)
            with server as base:
                code = self.run_updater(
                    base + "/api/commits/main", base + "/archive/main.zip", "--api-timeout", "0.2")
            self.assertEqual(code, 0)
            self.assertEqual((self.root / "main.py").read_text(), "old main\n")

        self.assertEqual(self.version()["sha"], OLD_SHA)

    # 4. exception: corrupt ZIP keeps old files and leaves no debris -------
    def test_corrupt_zip_leaves_everything_untouched(self):
        with self.serve(b"PK\x03\x04 this is not really a zip") as base:
            code = self.run_updater(base + "/api/commits/main", base + "/archive/main.zip")

        self.assertEqual(code, 0)
        self.assertEqual((self.root / "main.py").read_text(), "old main\n")
        self.assertEqual(self.version()["sha"], OLD_SHA)
        self.assertEqual(list(self.root.glob("*.new")), [])
        self.assertEqual(list(self.root.glob(".~*")), [])
        self.pip.assert_not_called()

    def test_unsafe_zip_path_is_rejected(self):
        zip_bytes = make_zip({"main.py": "new main\n", "../evil.txt": "escaped"})
        with self.serve(zip_bytes) as base:
            code = self.run_updater(base + "/api/commits/main", base + "/archive/main.zip")

        self.assertEqual(code, 0)
        self.assertFalse((self.root.parent / "evil.txt").exists())
        self.assertEqual((self.root / "main.py").read_text(), "old main\n")

    # 5. exception: locked files ------------------------------------------
    def test_locked_code_file_rolls_back_whole_update(self):
        zip_bytes = make_zip({
            "main.py": "new main\n",
            "lyricsync/__init__.py": "new init\n",
            "lyricsync/added.py": "print('new')\n",
        })
        real_replace = os.replace

        def flaky_replace(src, dst):
            if Path(dst).name == "main.py":
                raise PermissionError("locked by another process")
            return real_replace(src, dst)

        with self.serve(zip_bytes) as base, mock.patch.object(updater.os, "replace", side_effect=flaky_replace):
            code = self.run_updater(base + "/api/commits/main", base + "/archive/main.zip")

        self.assertEqual(code, 0)
        self.assertEqual((self.root / "main.py").read_text(), "old main\n")
        self.assertEqual((self.root / "lyricsync" / "__init__.py").read_text(), "old init\n")
        self.assertFalse((self.root / "lyricsync" / "added.py").exists())
        self.assertEqual(self.version()["sha"], OLD_SHA)

    def test_locked_batch_is_saved_as_new_for_next_update(self):
        zip_bytes = make_zip({"main.py": "new main\n", "run.bat": "@echo off\r\nrem new\r\n"})
        real_replace = os.replace

        def flaky_replace(src, dst):
            if Path(dst).name == "run.bat":
                raise PermissionError("batch file is running")
            return real_replace(src, dst)

        with self.serve(zip_bytes) as base, mock.patch.object(updater.os, "replace", side_effect=flaky_replace):
            code = self.run_updater(base + "/api/commits/main", base + "/archive/main.zip")

        self.assertEqual(code, 0)
        self.assertEqual((self.root / "main.py").read_text(), "new main\n")
        self.assertEqual((self.root / "run.bat").read_bytes(), b"@echo off\r\nrem old\r\n")
        self.assertEqual((self.root / "run.bat.new").read_bytes(), b"@echo off\r\nrem new\r\n")
        self.assertEqual(self.version()["sha"], NEW_SHA)

    def test_pending_batch_is_applied_by_a_later_run(self):
        (self.root / "run.bat.new").write_bytes(b"@echo off\r\nrem new\r\n")
        zip_bytes = make_zip({"main.py": "new main\n"})
        with self.serve(zip_bytes) as base:
            self.run_updater(base + "/api/commits/main", base + "/archive/main.zip")

        self.assertEqual((self.root / "run.bat").read_bytes(), b"@echo off\r\nrem new\r\n")
        self.assertFalse((self.root / "run.bat.new").exists())


class BatchFileTest(unittest.TestCase):
    """Every .bat must stay pure ASCII with CRLF, or cmd.exe on cp949 breaks."""

    def test_all_batch_files_are_ascii_and_crlf(self):
        batches = sorted(REPO_ROOT.glob("*.bat"))
        self.assertTrue(batches)
        for path in batches:
            with self.subTest(batch=path.name):
                data = path.read_bytes()
                self.assertTrue(all(byte < 128 for byte in data), "%s has non-ASCII bytes" % path.name)
                self.assertEqual(data.count(b"\n"), data.count(b"\r\n"), "%s has a bare LF" % path.name)
                self.assertEqual(data.count(b"\r"), data.count(b"\r\n"), "%s has a bare CR" % path.name)
                self.assertTrue(data.startswith(b"@echo off\r\n"), "%s must start with @echo off" % path.name)

    def test_one_click_entry_points_exist(self):
        setup = (REPO_ROOT / "setup_and_run.bat").read_text(encoding="ascii")
        runner = (REPO_ROOT / "run.bat").read_text(encoding="ascii")
        updater_bat = (REPO_ROOT / "update.bat").read_text(encoding="ascii")
        wrapper = (REPO_ROOT / "처음 설치 및 실행.bat").read_text(encoding="ascii")

        self.assertIn("Python.Python.3.11", setup)
        self.assertIn("Gyan.FFmpeg", setup)
        self.assertIn("updater.py --record", setup)
        self.assertIn("updater.py --quick", runner)
        self.assertIn("--skip-bat run.bat", runner)
        self.assertIn("updater.py", updater_bat)
        self.assertIn("setup_and_run.bat", wrapper)
        self.assertTrue((REPO_ROOT / "updater.py").exists())


if __name__ == "__main__":
    unittest.main()
