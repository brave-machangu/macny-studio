"""Safe, cancellable FFmpeg/ffprobe/tesseract execution (argument lists, never a shell)."""

import asyncio
import contextlib
import json
import os
import shutil
import signal
from dataclasses import dataclass
from pathlib import Path


class ProcessCancelled(Exception):
    pass


class ProcessFailed(RuntimeError):
    def __init__(self, tool: str, code: int, stderr: str) -> None:
        super().__init__(f"{tool} exited with {code}: {stderr[-400:]}")
        self.code = code
        self.stderr = stderr


@dataclass
class ProcessHandle:
    """Mutable holder so a canceller can reach the live process."""

    process: asyncio.subprocess.Process | None = None


async def _terminate(proc: asyncio.subprocess.Process) -> None:
    if proc.returncode is not None:
        return
    try:
        os.killpg(proc.pid, signal.SIGTERM)
    except ProcessLookupError:
        return
    try:
        await asyncio.wait_for(proc.wait(), 3)
    except TimeoutError:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(proc.pid, signal.SIGKILL)
        await proc.wait()


async def run(
    argv: list[str],
    *,
    cancel: asyncio.Event | None = None,
    handle: ProcessHandle | None = None,
    timeout: float = 600.0,
    env: dict[str, str] | None = None,
) -> tuple[bytes, bytes]:
    """Run a process in its own session; kill the whole group on cancel or timeout."""
    proc = await asyncio.create_subprocess_exec(
        *argv,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        start_new_session=True,
        env={**os.environ, **env} if env else None,
    )
    if handle is not None:
        handle.process = proc
    comm = asyncio.ensure_future(proc.communicate())
    waiters = {comm}
    cancel_wait = asyncio.ensure_future(cancel.wait()) if cancel is not None else None
    if cancel_wait:
        waiters.add(cancel_wait)
    try:
        done, _ = await asyncio.wait(waiters, timeout=timeout, return_when=asyncio.FIRST_COMPLETED)
        if comm not in done:
            await _terminate(proc)
            comm.cancel()
            if cancel_wait in done:
                raise ProcessCancelled()
            raise ProcessFailed(Path(argv[0]).name, -1, f"timed out after {timeout}s")
        stdout, stderr = comm.result()
    except asyncio.CancelledError:
        await _terminate(proc)
        raise
    finally:
        if cancel_wait:
            cancel_wait.cancel()
        if handle is not None:
            handle.process = None
    if proc.returncode != 0:
        raise ProcessFailed(Path(argv[0]).name, proc.returncode, stderr.decode(errors="replace"))
    return stdout, stderr


def tool(name: str) -> str:
    path = shutil.which(name)
    if not path:
        raise FileNotFoundError(f"{name} not found on PATH")
    return path


async def ffmpeg_version(binary: str = "ffmpeg") -> str:
    out, _ = await run([binary, "-hide_banner", "-version"], timeout=10)
    return out.decode().splitlines()[0]


@dataclass(frozen=True)
class ProbeResult:
    codec: str
    profile: str | None
    pix_fmt: str
    width: int
    height: int
    fps: float
    duration: float
    frames: int | None
    has_audio: bool
    audio_codec: str | None
    format_name: str
    size_bytes: int

    def as_dict(self) -> dict:
        return dict(self.__dict__)


async def probe(path: Path, binary: str = "ffprobe") -> ProbeResult:
    out, _ = await run(
        [
            binary,
            "-v",
            "error",
            "-print_format",
            "json",
            "-show_streams",
            "-show_format",
            str(path),
        ],
        timeout=30,
    )
    data = json.loads(out)
    video = next(s for s in data["streams"] if s["codec_type"] == "video")
    audio = next((s for s in data["streams"] if s["codec_type"] == "audio"), None)
    num, den = (int(x) for x in video["r_frame_rate"].split("/"))
    frames = video.get("nb_frames")
    return ProbeResult(
        codec=video["codec_name"],
        profile=video.get("profile"),
        pix_fmt=video["pix_fmt"],
        width=int(video["width"]),
        height=int(video["height"]),
        fps=round(num / den, 3),
        duration=round(float(data["format"].get("duration", 0.0)), 3),  # absent for images
        frames=int(frames) if frames else None,
        has_audio=audio is not None,
        audio_codec=audio["codec_name"] if audio else None,
        format_name=data["format"]["format_name"],
        size_bytes=int(data["format"]["size"]),
    )


async def is_faststart(path: Path) -> bool:
    """True if the 'moov' atom precedes 'mdat' (progressive playback)."""
    with path.open("rb") as fh:
        head = fh.read(1 << 16)
    moov, mdat = head.find(b"moov"), head.find(b"mdat")
    return moov != -1 and (mdat == -1 or moov < mdat)


async def extract_frames(
    video: Path,
    timestamps: list[float],
    out_dir: Path,
    binary: str = "ffmpeg",
    *,
    parallel: int = 1,
    cancel: asyncio.Event | None = None,
) -> list[Path]:
    """Extract one PNG per timestamp (accurate seek). Returns the paths in timestamp order.

    ``parallel`` bounds how many single-frame FFmpeg processes run at once.
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    gate = asyncio.Semaphore(max(1, parallel))

    async def one(i: int, ts: float) -> Path:
        dest = out_dir / f"frame_{i:02d}_{ts:07.3f}.png"
        async with gate:
            await run(
                [
                    binary,
                    "-hide_banner",
                    "-nostdin",
                    "-loglevel",
                    "error",
                    "-y",
                    "-ss",
                    f"{ts:.3f}",
                    "-i",
                    str(video),
                    "-frames:v",
                    "1",
                    str(dest),
                ],
                cancel=cancel,
                timeout=60,
            )
        return dest

    return list(await asyncio.gather(*(one(i, ts) for i, ts in enumerate(timestamps))))


async def decode_errors(
    video: Path, binary: str = "ffmpeg", cancel: asyncio.Event | None = None
) -> str | None:
    """Decode every frame (no output). Returns the error text, or None if the video is clean.

    ffprobe only reads container metadata: a truncated faststart MP4 still probes as valid.
    """
    try:
        _, err = await run(
            [
                binary,
                "-hide_banner",
                "-nostdin",
                "-v",
                "error",
                "-xerror",
                "-i",
                str(video),
                "-f",
                "null",
                "-",
            ],
            cancel=cancel,
            timeout=120,
        )
    except ProcessFailed as exc:
        return _tail(exc.stderr) or f"exit {exc.code}"
    return _tail(err.decode(errors="replace")) or None


def _tail(text: str, lines: int = 3) -> str:
    return " | ".join(line.strip() for line in text.strip().splitlines()[-lines:])[:300]
