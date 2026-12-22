"""A small pool of long-running exiftool processes for metadata reads.

Starting exiftool costs ~100-200 ms (it is a Perl program). The UI reads
metadata constantly: grid thumbnails, the metadata panel, undo snapshots and
preview values. Each pooled process runs ``exiftool -stay_open True -@ -``
and takes one request at a time: arguments one per line on stdin, then
``-execute<N>``; the reply is everything on stdout up to ``{ready<N>}``.

Arguments travel one per line, so an argument containing a newline cannot be
sent (ExifToolError). Pass absolute file paths: a relative name such as
``-n.jpg`` would read as an option.

The scripts keep running exiftool themselves; this is for the UI process.
"""

import atexit
import itertools
import json
import logging
import os
import queue
import select
import shutil
import signal
import subprocess
import threading
import time

logger = logging.getLogger(__name__)


class ExifToolError(Exception):
    pass


def parse_json(text, exact=False):
    """Parse exiftool -json output; with ``exact``, numbers stay as their text."""
    if exact:
        return json.loads(text, parse_float=str, parse_int=str)
    return json.loads(text)


# A -stay_open exiftool keeps running when its parent dies (it waits on its
# closed stdin). On Linux, `setpriv --pdeathsig KILL` makes the kernel kill
# it with the app. That signal follows the *thread* that started the child,
# so processes are started from one long-lived thread, not request threads.
_SETPRIV = shutil.which("setpriv")
_spawn_queue = queue.Queue()
_spawner_lock = threading.Lock()
_spawner = None


def _spawner_loop():
    while True:
        argv, box, done = _spawn_queue.get()
        try:
            box.append(subprocess.Popen(
                argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                start_new_session=True))
        except Exception as exc:  # noqa: BLE001 - handed back to the caller
            box.append(exc)
        done.set()


def _popen_tied_to_app(argv):
    """Popen ``argv`` so that the child dies with this process (where the OS allows)."""
    global _spawner
    if _SETPRIV:
        argv = [_SETPRIV, "--pdeathsig", "KILL", "--"] + list(argv)
    with _spawner_lock:
        if _spawner is None or not _spawner.is_alive():
            _spawner = threading.Thread(target=_spawner_loop, name="exiftool-spawner", daemon=True)
            _spawner.start()
    box, done = [], threading.Event()
    _spawn_queue.put((argv, box, done))
    done.wait()
    if isinstance(box[0], Exception):
        raise box[0]
    return box[0]


class _Process:
    """One ``-stay_open`` exiftool; not thread-safe (the pool hands it to one caller)."""

    def __init__(self, exe):
        self.proc = _popen_tied_to_app([exe, "-stay_open", "True", "-@", "-"])
        self._fd = self.proc.stdout.fileno()
        # exiftool's warnings go to stderr between replies; drain them so the
        # pipe never fills up and blocks the process.
        threading.Thread(target=self._drain_stderr, daemon=True).start()

    def _drain_stderr(self):
        try:
            for line in self.proc.stderr:
                logger.debug("exiftool: %s", line.decode("utf-8", "replace").rstrip())
        except (OSError, ValueError):
            pass

    def alive(self):
        return self.proc.poll() is None

    def request(self, args, number, timeout):
        payload = "".join(a + "\n" for a in args) + "-execute%d\n" % number
        marker = b"{ready%d}" % number
        try:
            self.proc.stdin.write(payload.encode("utf-8", "surrogateescape"))
            self.proc.stdin.flush()
        except (BrokenPipeError, OSError) as exc:
            raise ExifToolError("exiftool exited: %s" % exc)
        buf = bytearray()
        deadline = time.monotonic() + timeout
        while True:
            end = buf.find(marker)
            if end != -1:
                return bytes(buf[:end])
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise ExifToolError("exiftool timed out after %.0f s" % timeout)
            ready, _, _ = select.select([self._fd], [], [], remaining)
            if not ready:
                continue
            chunk = os.read(self._fd, 1 << 16)
            if not chunk:
                raise ExifToolError("exiftool exited unexpectedly")
            buf += chunk

    def close(self, grace=2.0):
        if self.alive():
            try:
                self.proc.stdin.write(b"-stay_open\nFalse\n")
                self.proc.stdin.flush()
                self.proc.wait(timeout=grace)
            except (OSError, subprocess.TimeoutExpired):
                self.kill()
        for stream in (self.proc.stdin, self.proc.stdout):
            try:
                stream.close()
            except OSError:
                pass

    def kill(self):
        try:
            os.killpg(self.proc.pid, signal.SIGKILL)
        except OSError:
            pass
        try:
            self.proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            pass


class ExifToolService:
    def __init__(self, pool_size=None, exe="exiftool"):
        if pool_size is None:
            pool_size = int(os.environ.get("PHOTOSHELL_EXIFTOOL_POOL", "2") or 2)
        self.exe = exe
        self.pool_size = max(1, pool_size)
        self._slots = queue.Queue()
        for _ in range(self.pool_size):
            self._slots.put(None)          # started lazily
        self._numbers = itertools.count(1)
        self._closed = False

    def run(self, args, timeout=30.0):
        """Run one exiftool command; return its stdout bytes."""
        args = [str(a) for a in args]
        if any("\n" in a or "\r" in a for a in args):
            raise ExifToolError("argument contains a line break")
        if self._closed:
            raise ExifToolError("service closed")
        slot = self._slots.get()
        try:
            if slot is None or not slot.alive():
                if slot is not None:
                    slot.close(grace=0)
                slot = _Process(self.exe)
            return slot.request(args, next(self._numbers), timeout)
        except ExifToolError:
            if slot is not None:
                slot.kill()
                slot.close(grace=0)
            slot = None                    # respawned on next use
            raise
        except OSError as exc:
            slot = None
            raise ExifToolError(str(exc))
        finally:
            if self._closed and slot is not None:
                slot.close()               # closed while this request ran
                slot = None
            self._slots.put(slot)

    def json(self, files, args, timeout=60.0, exact=False):
        """``exiftool -json ARGS FILES`` parsed; [] when there are no files or no output.

        exiftool prints number-like text as bare JSON numbers, so ``1.50``
        would come back as 1.5. With ``exact``, numbers stay the text exiftool
        printed (for snapshots that are written back).
        """
        files = [str(f) for f in files]
        if not files:
            return []
        out = self.run(["-json"] + list(args) + files, timeout=timeout)
        text = out.decode("utf-8", "replace").strip()
        if not text:
            return []
        try:
            return parse_json(text, exact)
        except ValueError as exc:
            raise ExifToolError("exiftool returned invalid JSON: %s" % exc)

    def close(self):
        self._closed = True
        while True:
            try:
                slot = self._slots.get_nowait()
            except queue.Empty:
                break
            if slot is not None:
                slot.close()


_service = None
_service_lock = threading.Lock()


def get_service():
    """The process-wide service (started on first use, closed at exit)."""
    global _service
    with _service_lock:
        if _service is None:
            _service = ExifToolService()
        return _service


def reset():
    """Close and forget the process-wide service (tests; config changes)."""
    global _service
    with _service_lock:
        svc, _service = _service, None
    if svc is not None:
        svc.close()


atexit.register(reset)
