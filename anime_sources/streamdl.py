# ============================================================================
#  AnimeDL — Stream downloader for the multi-source engine
# ============================================================================
#  Runs N_m3u8DL-RE (or falls back to ffmpeg) on resolved stream URLs with
#  provider-specific headers, reports progress through the same queue format
#  the anime core's upload pipeline already understands:
#
#      {'status': str}
#      {'percent': '62%', 'speed': …, 'downloaded': …, 'total': …, 'type': 'sub'}
#      {'finished': True, 'filename': path, 'title': str}
#      {'error': str}
# ============================================================================

import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from functools import lru_cache
from pathlib import Path

from animedl.core.progress import parse_progress_line

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36")


@lru_cache(maxsize=4)
def _binary_version(binary: str) -> tuple:
    """(major, minor) of a downloader binary, or () when undetectable.
    Cached once per process — one --version spawn per binary."""
    try:
        out = subprocess.run([binary, "--version"], capture_output=True,
                             text=True, timeout=15).stdout
        m = re.search(r"(\d+)\.(\d+)", out)
        return (int(m.group(1)), int(m.group(2))) if m else ()
    except Exception:
        return ()


def _find_binary() -> str:
    """Locate a usable downloader binary.

    is_file() alone is NOT enough — a binary that lost its exec bit (zip
    extraction, some Docker COPY paths) passes is_file() but every spawn
    dies with PermissionError, which used to break ALL downloads. We now
    verify executability, try to chmod the repo binary back to life, and
    only then fall through to PATH (N_m3u8DL-RE → ffmpeg).
    """
    candidates = [
        Path("binary") / "N_m3u8DL-RE",
        Path("binary") / "N_m3u8DL-RE.exe",
        Path("/usr/local/bin/N_m3u8DL-RE"),
    ]
    for p in candidates:
        if not p.is_file():
            continue
        if os.access(p, os.X_OK):
            # ABSOLUTE: the downloader child runs with cwd=task_dir, a
            # relative path would resolve against the task dir and vanish
            return str(p.resolve())
        try:  # best-effort repair — deploy pipelines sometimes drop the bit
            p.chmod(p.stat().st_mode | 0o111)
            if os.access(p, os.X_OK):
                return str(p.resolve())
        except OSError:
            pass
    found = shutil.which("N_m3u8DL-RE") or shutil.which("ffmpeg")
    if not found:
        raise FileNotFoundError("Neither N_m3u8DL-RE nor ffmpeg found")
    return found


class InsufficientDiskSpace(RuntimeError):
    """Raised before a download that cannot possibly fit on disk."""


def check_disk_space(required_mb: float = 0, path: Path = None) -> tuple:
    """(free_mb, ok) for the download volume.

    The anime download path used to have NO disk check at all — the leech path
    had one, so an anime batch could fill the volume and take the whole bot
    down mid-transfer. Returns free space so callers can report it.
    """
    import shutil as _sh
    import config as _cfg
    target = Path(path or getattr(_cfg, "WORK_PATH", task_dir_fallback()))
    try:
        free_mb = _sh.disk_usage(str(target)).free / (1024 * 1024)
    except Exception:
        return float("inf"), True        # cannot measure — do not block work
    floor = float(getattr(_cfg, "WATCHDOG_MIN_FREE_MB", 1024) or 0)
    need = max(floor, float(required_mb or 0))
    return free_mb, free_mb >= need


def task_dir_fallback() -> Path:
    return Path(tempfile.gettempdir())


def _size(path, default: int = 0) -> int:
    """File size in bytes, 0 when it cannot be stat'd.

    Used to reject empty outputs: a 0-byte container after an exit-0 merge is a
    failed download, not an episode.
    """
    try:
        return path.stat().st_size
    except OSError:
        return default


def _ffmpeg_header_args(header_args) -> list:
    """Convert downloader ``-H`` arguments to one ffmpeg headers option.

    ffmpeg treats a repeated ``-headers`` option as one value; combining the
    lines ensures Referer and User-Agent are both sent on the fallback request.
    """
    lines = [
        header_args[index + 1] + "\r\n"
        for index in range(0, len(header_args) - 1, 2)
        if header_args[index] == "-H"
    ]
    return ["-headers", "".join(lines)] if lines else []


def download_stream(stream_url: str, headers: dict, task_dir: Path, save_name: str,
                    title: str, progress_queue, dl_type: str = "sub",
                    quality: str = "auto") -> str:
    """Download one stream (m3u8/mp4) and return the final file path."""
    # The engine child runs with cwd=task_dir, so every path handed to it must
    # be absolute.  A relative download folder (the default "anime_downloads")
    # used to be resolved twice and the output was never found.
    task_dir = Path(task_dir).absolute()
    task_dir.mkdir(parents=True, exist_ok=True)

    # Refuse to start when the volume is already critically full: failing fast
    # with a clear message beats a mid-transfer ENOSPC that corrupts the task.
    free_mb, ok = check_disk_space(path=task_dir)
    if not ok:
        msg = (f"Not enough disk space to download: {free_mb:.0f} MB free. "
               f"Clean up old downloads and retry.")
        try:
            progress_queue.put({"error": msg})
        except Exception:
            pass
        raise InsufficientDiskSpace(msg)
    binary = _find_binary()
    is_re = "N_m3u8DL-RE" in binary

    # N_m3u8DL-RE shells out to ffmpeg for the final merge. When ffmpeg
    # isn't on PATH (minimal images), hand the child an env whose PATH
    # includes the imageio-ffmpeg static binary's directory if available.
    env = None
    try:
        from anime_sources.subtitles import find_ffmpeg
        ff = find_ffmpeg()
        if ff and os.path.dirname(ff):
            env = dict(os.environ)
            env["PATH"] = os.path.dirname(ff) + os.pathsep + env.get("PATH", "")
    except Exception:  # noqa: BLE001
        env = None

    header_args = []
    all_headers = {"User-Agent": UA, **(headers or {})}
    for k, v in all_headers.items():
        if v:
            header_args += ["-H", f"{k}: {v}"]
    ff_header_args = _ffmpeg_header_args(header_args)
    wanted_quality = str(quality) if quality not in (None, "") else "auto"

    if is_re:
        # Speed: the binary defaults to 2 download threads — raise to 16,
        # retry segments harder, skip interactive prompts (a prompt would
        # hang the pipeline), and pull audio/video/sub tracks concurrently.
        # v0.6+ also knows --disable-update-check (a headless bot must not
        # phone home before every download); older builds don't have it.
        cmd = [binary, stream_url,
               "--save-dir", str(task_dir),
               "--save-name", save_name,
               *header_args,
               "--thread-count", "16",
               "--download-retry-count", "5",
               "-mt",
               "--no-log"]
        if wanted_quality.isdigit():
            cmd += ["-sv", f"res='{wanted_quality}':for=best"]
        else:
            cmd.append("--auto-select")
        if _binary_version(binary) >= (0, 6):
            cmd.append("--disable-update-check")
        # The binary shells out to ffmpeg for the final merge and exits
        # (code 8) when it can't find an executable literally named ffmpeg —
        # hand it the located static binary explicitly.
        try:
            from anime_sources.subtitles import find_ffmpeg
            _ff = find_ffmpeg()
        except Exception:  # noqa: BLE001
            _ff = None
        if _ff:
            cmd += ["--ffmpeg-binary-path", _ff]
    else:  # ffmpeg fallback
        try:
            from anime_sources.subtitles import find_ffmpeg
            ffmpeg_bin = find_ffmpeg() or "ffmpeg"
        except Exception:  # noqa: BLE001
            ffmpeg_bin = "ffmpeg"
        cmd = [ffmpeg_bin, "-y", *ff_header_args, "-i", stream_url,
               "-c", "copy", str(task_dir / f"{save_name}.mkv")]

    progress_queue.put({"status": f"📥 Downloading: {title}"})
    started = time.time()

    def _run_download_command(command):
        """Run one child and mirror its output into the shared progress queue."""
        from animedl.core import cancel as _cancel
        _token = _cancel.current()
        _cancel.check(_token)
        proc = subprocess.Popen(
            command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
            errors="ignore", env=env, cwd=str(task_dir)
        )

        # Stall watchdog: a hung stream (dead CDN, stuck handshake) used to sit
        # forever holding one of the few global download slots. No output for
        # five minutes kills the child so the normal fallback can run.
        _dl_proc = proc
        last_line = [time.time()]
        STALE_AFTER = 300

        def _stall_watchdog():
            while _dl_proc.poll() is None:
                # User pressed Cancel: stop the engine child immediately.
                if _cancel.is_cancelled(_token):
                    try:
                        _dl_proc.kill()
                    except OSError:
                        pass
                    return
                if time.time() - last_line[0] > STALE_AFTER:
                    try:
                        _dl_proc.kill()
                    except OSError:
                        pass
                    return
                time.sleep(1 if _token is not None else 10)

        threading.Thread(target=_stall_watchdog, daemon=True).start()
        output_tail = []
        for line in proc.stdout or []:
            line = line.strip()
            last_line[0] = time.time()
            output_tail.append(line)
            if len(output_tail) > 15:
                output_tail.pop(0)
            parsed = parse_progress_line(line)
            if parsed:
                progress_queue.put({
                    **parsed,
                    "type": dl_type,
                    "title": title,
                })
        code = proc.wait()
        _cancel.check(_token)
        return code, output_tail

    # Some binary builds ignore --save-dir and write relative to the CWD —
    # run the child INSIDE task_dir so the output always lands there.
    code, _out_tail = _run_download_command(cmd)

    if (code != 0 and is_re and wanted_quality.isdigit()
            and any("no stream found" in line.lower() for line in _out_tail)):
        # A resolved variant URL is already a media playlist.  The selector is
        # valid for a master playlist, but N_m3u8DL-RE rejects it on a direct
        # playlist with "No stream found".  Retry that case with auto-select
        # instead of sending an otherwise working episode to the ffmpeg path.
        retry_cmd = list(cmd)
        selector = retry_cmd.index("-sv")
        del retry_cmd[selector:selector + 2]
        if "--auto-select" not in retry_cmd:
            retry_cmd.append("--auto-select")
        retry_code, retry_tail = _run_download_command(retry_cmd)
        _out_tail = _out_tail + retry_tail
        code = retry_code

    if code != 0 and is_re:
        # retry once with ffmpeg if N_m3u8DL-RE failed
        _re_tail = list(_out_tail)   # keep the binary's own last words
        try:
            from anime_sources.subtitles import find_ffmpeg
            ff_retry = find_ffmpeg() or "ffmpeg"
        except Exception:  # noqa: BLE001
            ff_retry = "ffmpeg"
        # The retry must use ffmpeg's header syntax, not the downloader's -H.
        # _ffmpeg_header_args also combines multiple headers into one value.
        # Run through the same cancel-aware runner as the primary command: a
        # plain subprocess call here ignored Cancel and stalled silently.
        try:
            code, _retry_lines = _run_download_command(
                [ff_retry, "-y", *ff_header_args, "-i", stream_url, "-c", "copy",
                 str(task_dir / f"{save_name}.mkv")])
        except (OSError, subprocess.SubprocessError) as exc:
            # A missing fallback executable must not hide the original binary's
            # diagnostics (or turn a useful download error into FileNotFoundError).
            code = 127
            _cerr = [f"[ffmpeg-retry] {type(exc).__name__}: {exc}"]
        else:
            _cerr = [ln for ln in _retry_lines
                     if ln.strip() and not ln.strip().startswith("lib")]
        _out_tail = _re_tail + ["[ffmpeg-retry]"] + _cerr[-6:]

    def _fail(msg: str) -> RuntimeError:
        # PROD FIX: bare "exit 8" told us nothing — surface the binary's own
        # last words so the log actually diagnoses the failure.
        tail = " | ".join(_out_tail[-8:]) if _out_tail else "no output captured"
        return RuntimeError(f"{msg} — tail: {tail[:400]}")

    if code != 0:
        raise _fail(f"Download failed (exit {code})")

    # Locate the produced file: recursive (some builds nest
    # <name>/<track>/<seg>.ts dirs), only files created during THIS run,
    # merged containers preferred over raw segments.
    cutoff = started - 10
    containers, segments = [], []
    try:
        for p in task_dir.rglob("*"):
            if (p.is_file()
                    and p.suffix.lower() in (".mkv", ".mp4", ".ts", ".m4a")
                    and p.stat().st_mtime >= cutoff):
                (containers if p.suffix.lower() in (".mkv", ".mp4", ".m4a")
                 else segments).append(p)
    except OSError:
        pass
    # A zero-byte container is NOT a success. Some N_m3u8DL-RE builds exit 0
    # after a merge their internal ffmpeg silently failed, leaving a 0-byte
    # .mkv. That empty file used to be returned as the episode: the pipeline
    # uploaded an empty video and the .ts segments sitting next to it — a fully
    # recoverable download — were never looked at. The merge fallback below
    # already required a non-empty file; this path did not.
    containers = [c for c in containers if _size(c) > 0]
    if containers:
        containers.sort(key=lambda p: p.stat().st_mtime, reverse=True)
        return str(containers[0])

    # ── MERGE FALLBACK (PROD FIX v4.19.0): some N_m3u8DL-RE builds print
    # "ffmpeg merging... Done", exit 0 — and produce NOTHING because their
    # internal ffmpeg call failed silently. If raw .ts segments landed, the
    # episode is not lost: byte-concat them (MPEG-TS is concat-safe) and
    # remux to .mkv ourselves.
    segments = [seg for seg in segments if _size(seg) > 0]
    if segments:
        import shutil as _sh
        try:
            from anime_sources.subtitles import find_ffmpeg
            _ff = find_ffmpeg()
        except Exception:  # noqa: BLE001
            _ff = None
        segments.sort(key=lambda p: (
            (lambda m: (int(m.group(1)) if m else 0, p.name))(re.search(r"(\d+)", p.stem))
        ))
        concat_ts = task_dir / f"{save_name}.ts"
        try:
            with open(concat_ts, "wb") as _out:
                for seg in segments:
                    with open(seg, "rb") as _in:
                        _sh.copyfileobj(_in, _out, 1024 * 1024)
        except OSError:
            concat_ts = None
        if concat_ts and _ff:
            final_mkv = task_dir / f"{save_name}.mkv"
            _rm = subprocess.run(
                [_ff, "-y", "-i", str(concat_ts), "-c", "copy",
                 "-avoid_negative_ts", "make_zero", str(final_mkv)],
                capture_output=True, text=True, timeout=600,
            )
            if _rm.returncode == 0 and final_mkv.exists() and final_mkv.stat().st_size > 0:
                return str(final_mkv)
        if concat_ts and concat_ts.exists() and concat_ts.stat().st_size > 0:
            return str(concat_ts)   # raw TS still plays in VLC/MX Player
    raise _fail("Download finished but no output file found")

