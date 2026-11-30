"""Saving uploads safely (NFR-9, NFR-10): content-checked, size-limited, random names, no public link."""
import uuid
from pathlib import Path

CHUNK = 1 << 20


def _is_pdf(head: bytes) -> bool:
    return head.startswith(b"%PDF")


def _is_mp4(head: bytes) -> bool:
    return len(head) >= 12 and head[4:8] == b"ftyp"


KINDS = {
    "pdf": {"ext": ".pdf", "check": _is_pdf, "label": "a PDF"},
    "video": {"ext": ".mp4", "check": _is_mp4, "label": "an MP4 video"},
}


class FileService:
    def __init__(self, base_dir, max_pdf=20 * 1024 * 1024, max_video=500 * 1024 * 1024):
        self.base = Path(base_dir).resolve()
        self.base.mkdir(parents=True, exist_ok=True)
        self.limits = {"pdf": max_pdf, "video": max_video}

    def save(self, fileobj, kind) -> str:
        """Stream `fileobj` (binary, .read(n)) to disk. Returns the stored path relative to the base folder.
        The client's file name is never used."""
        spec = KINDS[kind]
        head = fileobj.read(CHUNK)
        if not head or not spec["check"](head):
            raise ValueError(f"the file is not {spec['label']}")
        rel = f"{kind}/{uuid.uuid4().hex}{spec['ext']}"
        target = self.base / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        size = 0
        try:
            with open(target, "wb") as out:
                chunk = head
                while chunk:
                    size += len(chunk)
                    if size > self.limits[kind]:
                        limit = self.limits[kind]
                        big = f"{limit // (1024 * 1024)} MB" if limit >= 1024 * 1024 else f"{limit // 1024} KB"
                        raise ValueError(f"the file is larger than {big}")
                    out.write(chunk)
                    chunk = fileobj.read(CHUNK)
        except BaseException:
            target.unlink(missing_ok=True)
            raise
        return rel

    def path_of(self, rel) -> Path:
        p = (self.base / rel).resolve()
        if self.base not in p.parents:
            raise PermissionError("path outside the upload folder")
        return p

    def delete(self, rel):
        try:
            self.path_of(rel).unlink(missing_ok=True)
        except PermissionError:
            pass
