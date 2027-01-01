"""One retained Windows English OCR engine for small, pre-cropped mission titles."""
from concurrent.futures import ThreadPoolExecutor, TimeoutError, wait
import subprocess
import threading

from prompt_ocr import HELPER, bmp_bytes


def _exchange(process, payload, width, height):
    process.stdin.write(len(payload).to_bytes(4, "little"))
    process.stdin.write(payload)
    process.stdin.flush()
    header = process.stdout.read(4)
    if len(header) != 4:
        raise OSError("English OCR helper did not return a complete title result")
    size = int.from_bytes(header, "little")
    if size > 256 * 1024:
        raise ValueError("Oversized OCR title result")
    reply = process.stdout.read(size)
    if len(reply) != size:
        raise OSError("Incomplete OCR title response")
    rows = []
    for line in reply.decode("utf-8").splitlines():
        left, top, text = line.split("\t", 2)
        x, y = int(left), int(top)
        text = " ".join(text.casefold().split())
        if not (0 <= x < width and 0 <= y < height and text):
            raise ValueError("Invalid OCR title row")
        rows.append((x, y, text))
    return rows


class MissionTitleOCR:
    """Start on the first read. Close the child on shutdown or a failed exchange."""

    def __init__(self):
        self._process = None
        self._io = None
        self._exchange = None
        self._retiring = False
        self._lock = threading.Lock()

    def read(self, image):
        payload = bmp_bytes(image)
        if len(payload) > 8 * 1024 * 1024:
            raise ValueError("Oversized mission title crop")
        with self._lock:
            if self._retiring:
                raise OSError("Previous mission title OCR cleanup is unconfirmed")
            try:
                if self._process is None:
                    self._process = subprocess.Popen(
                        [str(HELPER), "--title-stream"], stdin=subprocess.PIPE,
                        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                    )
                    self._io = ThreadPoolExecutor(max_workers=1, thread_name_prefix="mission-title-ocr")
                # Bound both the pipe write and the OCR read. If the exchange
                # stalls, terminating our exact child releases the pipe worker.
                self._exchange = self._io.submit(_exchange, self._process, payload, *image.size)
                return self._exchange.result(timeout=2)
            except TimeoutError as exc:
                self._close()
                raise OSError("English mission title OCR timed out") from exc
            except BaseException:
                self._close()
                raise

    def _close(self):
        process = self._process
        if process is None:
            return
        self._retiring = True
        try:
            if process.poll() is None:
                process.kill()
        except OSError:
            # It may already have exited. Only the wait resolves that race.
            pass
        try:
            process.wait(timeout=2)
        except (OSError, subprocess.TimeoutExpired) as exc:
            # Retain this exact child. A later close can finish its cleanup;
            # no further requests may use it or create a replacement.
            raise OSError("Could not confirm mission title OCR helper exit") from exc
        if self._exchange is not None and wait([self._exchange], timeout=1).not_done:
            raise OSError("Mission title OCR pipe worker did not finish")
        self._exchange = None
        error = None
        if self._io is not None:
            try:
                self._io.shutdown(wait=False)
                self._io = None
            except (OSError, RuntimeError) as exc:
                error = exc
        for stream in (process.stdout, process.stdin):
            if stream.closed:
                continue
            try:
                stream.close()
            except BrokenPipeError:
                # Closing a buffered writer may flush after the child has exited.
                if not stream.closed:
                    error = OSError("Mission title OCR pipe still open")
            except OSError as exc:
                error = exc
        if error is not None:
            raise OSError("Could not finish mission title OCR cleanup") from error
        self._process = None
        self._retiring = False

    def close(self):
        with self._lock:
            self._close()
