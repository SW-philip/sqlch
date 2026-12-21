"""Samples of what is playing, for the visualizer: pw-record on the default
sink's monitor, mono float32, kept in a ring buffer. Capturing the sink
rather than mpv also covers playback handed off to other players.

Runs only while something reads it; stop() ends the child process."""

import os
import subprocess
import tempfile
import threading

import numpy as np

RATE = 44100
RING = 8192


def pw_record_cmd() -> list[str]:
    return [os.environ.get("SQLCH_PW_RECORD", "pw-record"), "--raw",
            # -P values are SPA-JSON: a value with a space would need quotes.
            "-P", "stream.capture.sink=true", "-P", "node.name=sqlch-visualizer",
            "--rate", str(RATE), "--channels", "1", "--format", "f32",
            "--latency", "256", "-"]


class AudioTap:
    def __init__(self, cmd=None, rate: int = RATE):
        self._cmd = cmd or pw_record_cmd()
        self.rate = rate
        self._ring = np.zeros(RING, dtype=np.float32)
        self._lock = threading.Lock()
        self._proc = None
        self._thread = None
        self.error = None

    @property
    def running(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def start(self):
        if self.running:
            return
        self.error = None
        # A file, not a pipe: nobody drains stderr while it runs.
        self._stderr = tempfile.TemporaryFile()
        try:
            self._proc = subprocess.Popen(
                self._cmd, stdout=subprocess.PIPE, stderr=self._stderr,
                stdin=subprocess.DEVNULL)
        except OSError as e:
            self._proc = None
            self.error = f"{self._cmd[0]}: {e.strerror or e}"
            return
        self._thread = threading.Thread(target=self._read, args=(self._proc, self._stderr),
                                        daemon=True)
        self._thread.start()

    def stop(self):
        proc, self._proc = self._proc, None
        if proc is not None:
            proc.terminate()
            try:
                proc.wait(timeout=1)
            except subprocess.TimeoutExpired:
                proc.kill()
        with self._lock:
            self._ring[:] = 0.0

    def _read(self, proc, stderr):
        # 512 frames of float32 per read: ~12 ms at 44.1 kHz.
        chunk = 512 * 4
        pending = b""
        while True:
            data = proc.stdout.read1(chunk) if hasattr(proc.stdout, "read1") \
                else proc.stdout.read(chunk)
            if not data:
                break
            pending += data
            usable = len(pending) - len(pending) % 4
            if usable:
                self.push(np.frombuffer(pending[:usable], dtype=np.float32))
                pending = pending[usable:]
        if proc is self._proc and proc.wait() != 0:
            stderr.seek(0)
            reason = stderr.read(4096).decode(errors="replace").strip()
            reason = reason.splitlines()[0] if reason else f"exit {proc.returncode}"
            self.error = f"audio capture stopped: {reason}"

    def push(self, samples: np.ndarray):
        samples = samples[-RING:]
        n = len(samples)
        with self._lock:
            self._ring[:-n] = self._ring[n:]
            self._ring[-n:] = samples

    def latest(self, n: int) -> np.ndarray:
        with self._lock:
            return self._ring[-n:].copy()
