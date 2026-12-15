#!/usr/bin/env python3
from pathlib import Path

MB = 1024 * 1024

MAX_PDF_BYTES = 50 * MB
MAX_IMAGE_BYTES = 20 * MB
MAX_TEXT_BYTES = 10 * MB
MAX_OFFICE_BYTES = 25 * MB

IMAGE_EXTS = {
    ".jpg", ".jpeg", ".png", ".webp", ".tif", ".tiff", ".gif", ".bmp",
}
TEXT_EXTS = {
    ".txt", ".csv", ".tsv", ".html", ".htm", ".xml", ".json", ".md", ".log",
}
OFFICE_EXTS = {
    ".docx", ".xlsx", ".odt", ".ods",
}
BLOCKED_EXTS = {
    # Audio & Video
    ".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac",
    ".mp4", ".mov", ".avi", ".mkv", ".webm", ".wmv", ".m4v",
    # Kalender, Kontakte, Signaturen
    ".ics", ".vcs", ".vcf", ".p7s", ".p7m", ".asc", ".sig",
    # Archive & Binaer-/Systemdateien
    ".zip", ".rar", ".7z", ".tar", ".gz", ".bz2", ".xz",
    ".exe", ".msi", ".bin", ".dmg", ".iso", ".dll", ".so",
}


def evaluate_attachment(filename: str, mime_type: str, size_bytes: int) -> tuple[bool, str, str]:
    """
    Prueft einen Anhang anhand Endung, MIME-Typ und Groesse.
    Rueckgabe: (allowed, reason, skip_category)
      - allowed=True:  ("ok", "")
      - allowed=False: ("unsupported_type", "skipped_unsupported") oder ("too_large", "skipped_too_large")
    """
    ext = Path(filename or "").suffix.lower()
    ctype = (mime_type or "").lower().strip()
    size = max(0, int(size_bytes or 0))

    if ext in BLOCKED_EXTS:
        return False, "unsupported_type", "skipped_unsupported"

    if ctype.startswith(("audio/", "video/", "message/rfc822")) and ext not in {".pdf"}:
        return False, "unsupported_type", "skipped_unsupported"

    if ext == ".pdf" or ctype == "application/pdf":
        if size > MAX_PDF_BYTES:
            return False, "too_large", "skipped_too_large"
        return True, "ok", ""

    if ext in IMAGE_EXTS or ctype.startswith("image/"):
        if size > MAX_IMAGE_BYTES:
            return False, "too_large", "skipped_too_large"
        return True, "ok", ""

    if ext in TEXT_EXTS or ctype.startswith("text/") or ctype in {"application/json", "application/xml"}:
        if size > MAX_TEXT_BYTES:
            return False, "too_large", "skipped_too_large"
        return True, "ok", ""

    if ext in OFFICE_EXTS:
        if size > MAX_OFFICE_BYTES:
            return False, "too_large", "skipped_too_large"
        return True, "ok", ""

    return False, "unsupported_type", "skipped_unsupported"


if __name__ == "__main__":
    cases = [
        ("rechnung.pdf", "application/pdf", 12 * MB),
        ("riesig.pdf", "application/pdf", 55 * MB),
        ("foto.jpg", "image/jpeg", 4 * MB),
        ("raw_bild.png", "image/png", 25 * MB),
        ("audio.mp3", "audio/mpeg", 3 * MB),
        ("video.mp4", "video/mp4", 30 * MB),
        ("termin.ics", "text/calendar", 4 * KB if False else 2048),
        ("smime.p7s", "application/pkcs7-signature", 4096),
    ]
    for name, mime, sz in cases:
        print(f"{name:<15} -> {evaluate_attachment(name, mime, sz)}")
