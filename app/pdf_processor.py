import re
from pathlib import Path
from typing import Any

from pypdf import PdfReader

from app.database import replace_document_chunks, update_document_status

KNOWN_MODELS = [
    "Alcazar",
    "Creta",
    "i20",
    "Aura",
    "Verna",
    "Venue",
    "Exter",
    "Tucson",
    "Ioniq 5",
    "Ioniq 6",
    "Grand i10 Nios",
    "Kona Electric",
    "Palisade",
    "Santa Fe",
    "Elantra",
    "Sonata",
]

SECTION_KEYWORDS = (
    "engine",
    "transmission",
    "performance",
    "safety",
    "adas",
    "smartsense",
    "comfort",
    "convenience",
    "technology",
    "infotainment",
    "connectivity",
    "variant",
    "trim",
    "dimension",
    "exterior",
    "interior",
    "seating",
    "specification",
    "mileage",
    "feature",
)


def detect_vehicle_model(filename: str, sample_text: str = "") -> str:
    combined = f"{filename} {sample_text[:1500]}".lower()
    for model in KNOWN_MODELS:
        if re.search(rf"\b{re.escape(model.lower())}\b", combined):
            return model
    cleaned = Path(filename).stem.replace("_", " ").replace("-", " ").strip()
    return cleaned.title() if cleaned else "Hyundai Vehicle"


def _infer_section_title(block: str) -> str:
    for line in block.splitlines()[:3]:
        stripped = line.strip(" :-\t•*")
        if 3 <= len(stripped) <= 72:
            lower = stripped.lower()
            if any(kw in lower for kw in SECTION_KEYWORDS) or stripped.isupper():
                return stripped
    return "General Specifications"


def _chunk_page_text(text: str, max_chars: int = 750, overlap: int = 120) -> list[str]:
    cleaned = re.sub(r"\r\n?", "\n", text)
    cleaned = re.sub(r"[ \t]+", " ", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned).strip()
    if not cleaned:
        return []

    paragraphs = [p.strip() for p in cleaned.split("\n\n") if p.strip()]
    chunks: list[str] = []
    current = ""

    for para in paragraphs:
        if len(para) > max_chars:
            if current:
                chunks.append(current.strip())
                current = ""
            lines = [ln.strip() for ln in para.splitlines() if ln.strip()]
            buf = ""
            for ln in lines:
                if len(buf) + len(ln) + 1 <= max_chars:
                    buf = f"{buf}\n{ln}".strip()
                else:
                    if buf:
                        chunks.append(buf)
                    if len(ln) <= max_chars:
                        buf = ln
                    else:
                        start = 0
                        while start < len(ln):
                            end = start + max_chars
                            chunks.append(ln[start:end].strip())
                            start = max(end - overlap, start + 1)
                        buf = ""
            if buf:
                chunks.append(buf)
            continue

        candidate = f"{current}\n\n{para}".strip() if current else para
        if len(candidate) <= max_chars:
            current = candidate
        else:
            if current:
                chunks.append(current.strip())
                tail = current[-overlap:].strip()
                current = f"{tail}\n{para}".strip() if tail else para
            else:
                current = para

    if current:
        chunks.append(current.strip())
    return chunks


def extract_pdf_chunks(
    file_path: str | Path, document_name: str, vehicle_model: str
) -> tuple[int, list[dict[str, Any]]]:
    reader = PdfReader(str(file_path))
    page_count = len(reader.pages)
    all_chunks: list[dict[str, Any]] = []

    for idx, page in enumerate(reader.pages, start=1):
        raw_text = page.extract_text() or ""
        page_chunks = _chunk_page_text(raw_text)
        for ch_text in page_chunks:
            all_chunks.append(
                {
                    "vehicle_model": vehicle_model,
                    "document_name": document_name,
                    "page_number": idx,
                    "section_title": _infer_section_title(ch_text),
                    "content": ch_text,
                    "embedding": None,
                }
            )

    return page_count, all_chunks


def process_and_index_document(
    document_id: int,
    file_path: str | Path,
    document_name: str,
    vehicle_model: str,
) -> None:
    update_document_status(document_id, "processing")
    try:
        page_count, chunks = extract_pdf_chunks(file_path, document_name, vehicle_model)
        if not chunks:
            update_document_status(
                document_id,
                "failed",
                page_count=page_count,
                chunk_count=0,
                error_message="No selectable text could be extracted from this PDF.",
            )
            return

        stored_count = replace_document_chunks(document_id, chunks)
        update_document_status(
            document_id,
            "indexed",
            page_count=page_count,
            chunk_count=stored_count,
            error_message="",
        )
    except Exception as exc:
        update_document_status(
            document_id,
            "failed",
            error_message=str(exc)[:300],
        )
