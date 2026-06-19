"""Memory-bus tier probe (the SAME_HOST signal) — Python wrapper.

This is the robust co-residency *floor*: a sender hammers an atomic operation
that spans a cache-line boundary, asserting a host-wide bus lock; a receiver
measures its own memory-access latency. If sender and receiver are on the same
physical host, the receiver slows down regardless of which core/socket each
runs on (Wu et al. 2012; the handshake reused by Varadarajan et al. 2015 and
Inci et al. 2016). It needs no shared memory, no shared cache, no same-core.

This wrapper builds/locates the native probe (`native/membus/membus_probe`) and
runs it in `sender` or `receiver` mode. Cross-instance use runs the receiver on
host A and the sender on host B (orchestrate over SSH — see ROADMAP). The local
self-test runs both on one machine to validate the probe + stats pipeline end
to end without any cloud.

IMPORTANT CAVEAT: modern Intel/AMD parts ship split-lock detection (#AC /
bus-lock trap, `split_lock_detect`) that can SIGBUS or rate-limit the sender.
The probe reports if it was throttled; treat a null SAME_HOST verdict as
"inconclusive on this hardware," not "not co-resident." See native/membus/README.
"""

from __future__ import annotations

import platform
import shutil
import subprocess
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[3]
_PROBE_SRC_DIR = _REPO_ROOT / "native" / "membus"
_PROBE_BIN = _PROBE_SRC_DIR / "membus_probe"


class ProbeUnavailable(RuntimeError):
    pass


def buslock_supported() -> bool:
    """True on ISAs where the sender can escalate a split lock to a host-wide
    bus lock (x86 only). Mirrors the HAVE_BUSLOCK macro in membus_probe.c. On
    other ISAs the sender falls back to a weak aligned atomic, so a negative
    same-host result is inconclusive rather than meaningful."""
    return platform.machine().lower() in {"x86_64", "amd64", "i386", "i686", "x86"}


def ensure_probe() -> Path:
    """Build the native probe on demand. Returns its path or raises."""
    if _PROBE_BIN.exists():
        return _PROBE_BIN
    if not _PROBE_SRC_DIR.exists():
        raise ProbeUnavailable(f"probe source dir missing: {_PROBE_SRC_DIR}")
    make = shutil.which("make")
    if not make:
        raise ProbeUnavailable("`make` not found; build native/membus/membus_probe manually.")
    proc = subprocess.run([make, "-C", str(_PROBE_SRC_DIR)], capture_output=True, text=True)
    if proc.returncode != 0 or not _PROBE_BIN.exists():
        raise ProbeUnavailable(f"probe build failed:\n{proc.stderr}")
    return _PROBE_BIN


def _run(mode: str, *, duration_ms: int, buffer_kb: int = 16384) -> list[float]:
    """Run the probe and parse one latency sample per CSV line (ns/op)."""
    probe = ensure_probe()
    try:
        proc = subprocess.run(
            [str(probe), mode, str(duration_ms), str(buffer_kb)],
            capture_output=True,
            text=True,
            timeout=duration_ms / 1000.0 + 30,
        )
    except subprocess.TimeoutExpired as e:
        raise ProbeUnavailable(f"probe '{mode}' timed out (hung?)") from e
    if proc.returncode != 0:
        raise ProbeUnavailable(f"probe '{mode}' exited {proc.returncode}: {proc.stderr.strip()}")
    samples: list[float] = []
    for line in proc.stdout.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        try:
            samples.append(float(line.split(",")[0]))
        except ValueError:
            continue
    return samples


def measure_baseline(duration_ms: int = 2000) -> list[float]:
    """Receiver latency with no co-located sender (quiescent baseline)."""
    return _run("receiver", duration_ms=duration_ms)


def measure_contended_local(duration_ms: int = 2000) -> list[float]:
    """Local self-test: receiver latency while a co-located sender hammers the
    bus. On one machine the two are trivially 'same host', so a working probe
    must show contended >> baseline — this validates the whole pipeline."""
    probe = ensure_probe()
    sender = subprocess.Popen(
        [str(probe), "sender", str(duration_ms + 1000), "16384"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        return _run("receiver", duration_ms=duration_ms)
    finally:
        sender.terminate()
        try:
            sender.wait(timeout=5)
        except subprocess.TimeoutExpired:
            sender.kill()
