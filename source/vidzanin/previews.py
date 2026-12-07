"""Render and cache a single archive PDF page using bounded HTTP ranges."""
from contextlib import closing
import hashlib
from http.client import HTTPException
import io
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import threading
import time
from urllib.request import HTTPRedirectHandler, Request, build_opener

from catalog import ROOT, archive_url

CACHE = ROOT / "data" / "previews"
DEPENDENCIES = ROOT / ".preview-deps"
BLOCK_SIZE = 128 * 1024
MAX_BLOCKS = 16
RETRY_AFTER = 60 * 60
RENDER_SLOT = threading.BoundedSemaphore()
CACHE_NAME = r"[a-f0-9]{20}-[a-f0-9]{12}\.jpg"


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class PartialPDF(io.RawIOBase):
    def __init__(self, url):
        super().__init__()
        if not archive_url(url):
            raise OSError("Unrecognized archive URL")
        self.url = url
        self.opener = build_opener(NoRedirect())
        self.position = 0
        self.length = None
        self.validator = None
        self.blocks = {}
        self.error = None
        if not self.block(0).startswith(b"%PDF-"):
            raise OSError("Invalid PDF header")

    def block(self, index):
        if index in self.blocks:
            return self.blocks[index]
        if len(self.blocks) >= MAX_BLOCKS:
            raise OSError("Preview transfer limit reached")
        start = index * BLOCK_SIZE
        end = start + BLOCK_SIZE - 1
        if self.length is not None:
            end = min(end, self.length - 1)
        headers = {"Range": f"bytes={start}-{end}", "Accept-Encoding": "identity"}
        if self.validator:
            headers["If-Range"] = self.validator
        with self.opener.open(Request(self.url, headers=headers), timeout=5) as response:
            match = re.fullmatch(r"bytes (\d+)-(\d+)/(\d+)", response.headers.get("Content-Range", ""))
            if response.status != 206 or not match or response.headers.get("Content-Encoding", "identity") != "identity":
                raise OSError("Source did not return the requested range")
            first, last, length = map(int, match.groups())
            if (first, last) != (start, min(end, length - 1)) or last < first:
                raise OSError("Invalid byte range")
            if self.length is not None and self.length != length:
                raise OSError("Source PDF changed during preview")
            self.length = length
            etag = response.headers.get("ETag", "")
            validator = etag if etag and not etag.startswith("W/") else response.headers.get("Last-Modified")
            if self.validator and validator != self.validator:
                raise OSError("Source PDF changed during preview")
            self.validator = validator
            payload = response.read(last - first + 1)
            if len(payload) != last - first + 1:
                raise OSError("Incomplete byte range")
        self.blocks[index] = payload
        return payload

    def readable(self):
        return True

    def seekable(self):
        return True

    def tell(self):
        return self.position

    def seek(self, offset, whence=io.SEEK_SET):
        base = {io.SEEK_SET: 0, io.SEEK_CUR: self.position, io.SEEK_END: self.length}[whence]
        position = base + offset
        if position < 0:
            raise OSError("Invalid PDF position")
        self.position = position
        return self.position

    def readinto(self, buffer):
        if self.error:
            return 0
        view = memoryview(buffer).cast("B")
        size = min(len(view), max(0, self.length - self.position))
        copied = 0
        try:
            while copied < size:
                block_index, offset = divmod(self.position, BLOCK_SIZE)
                block = self.block(block_index)
                step = min(size - copied, len(block) - offset)
                view[copied:copied + step] = block[offset:offset + step]
                copied += step
                self.position += step
        except (OSError, HTTPException) as error:
            self.error = error
            return 0
        return copied


def enabled():
    return (DEPENDENCIES / "pypdfium2").is_dir() and (DEPENDENCIES / "PIL").is_dir()


def cache_path(record):
    if record["format"] != "pdf" or record["cover"]:
        return None
    revision = hashlib.sha256(f"{record['url']}\n{record['modified']}".encode()).hexdigest()[:12]
    return CACHE / f"{record['id']}-{revision}.jpg"


def public_url(path):
    return f"/previews/{path.name}"


def with_cached_preview(record):
    row = dict(record)
    if (path := cache_path(row)) and path.is_file():
        row["preview"] = public_url(path)
    return row


def generate(record):
    path = cache_path(record)
    if path is None or not enabled():
        return None, 404
    if path.is_file():
        return public_url(path), 200
    failed = path.with_suffix(".miss")
    if not RENDER_SLOT.acquire(blocking=False):
        return None, 429
    try:
        if path.is_file():
            return public_url(path), 200
        if failed.is_file() and time.time() - failed.stat().st_mtime < RETRY_AFTER:
            return None, 404
        CACHE.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=CACHE) as temporary:
            draft = Path(temporary) / "preview.jpg"
            try:
                render = subprocess.run(
                    [sys.executable, "-B", str(Path(__file__)), record["url"], str(draft)],
                    capture_output=True, timeout=22,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
                if render.returncode == 0 and draft.is_file():
                    draft.replace(path)
                    failed.unlink(missing_ok=True)
                    return public_url(path), 200
            except subprocess.TimeoutExpired:
                pass
        failed.touch()
        return None, 404
    finally:
        RENDER_SLOT.release()


def render_first_page(url, destination):
    sys.path.insert(0, str(DEPENDENCIES))
    import pypdfium2 as pdfium

    with PartialPDF(url) as stream:
        with pdfium.PdfDocument(stream) as document:
            with closing(document[0]) as page:
                with closing(page.render(scale=640 / max(page.get_size()))) as bitmap:
                    if stream.error:
                        raise stream.error
                    bitmap.to_pil().convert("RGB").save(destination, "JPEG", quality=86)
        return sum(map(len, stream.blocks.values())), len(stream.blocks), stream.length


if __name__ == "__main__":
    downloaded, requests, total = render_first_page(sys.argv[1], sys.argv[2])
    print(f"{downloaded} / {total} bytes in {requests} requests")
