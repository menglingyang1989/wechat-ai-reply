from __future__ import annotations

import csv
import re
from pathlib import Path


class KnowledgeBase:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if not self.path.exists():
            self.path.write_text("", encoding="utf-8")

    def read(self) -> str:
        return self.path.read_text(encoding="utf-8")

    def save(self, text: str) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(text.strip() + ("\n" if text.strip() else ""), encoding="utf-8")

    def append_import(self, file_path: str | Path) -> str:
        imported = read_knowledge_file(file_path)
        current = self.read().strip()
        merged = f"{current}\n\n{imported}".strip() if current else imported.strip()
        self.save(merged)
        return imported

    def retrieve(self, query: str, *, max_chars: int, top_k: int) -> str:
        text = self.read().strip()
        if not text or max_chars <= 0 or top_k <= 0:
            return ""

        chunks = _chunk_text(text)
        scored = []
        terms = _query_terms(query)
        for index, chunk in enumerate(chunks):
            score = _score_chunk(chunk, terms)
            if score > 0:
                scored.append((score, index, chunk))

        if not scored:
            selected = chunks[:1]
        else:
            scored.sort(key=lambda item: (-item[0], item[1]))
            selected = [item[2] for item in scored[:top_k]]

        result = []
        total = 0
        for chunk in selected:
            remaining = max_chars - total
            if remaining <= 0:
                break
            clipped = chunk[:remaining]
            result.append(clipped)
            total += len(clipped)
        return "\n\n---\n\n".join(result).strip()


def read_knowledge_file(file_path: str | Path) -> str:
    path = Path(file_path)
    suffix = path.suffix.lower()
    if suffix in {".txt", ".md", ".log"}:
        return path.read_text(encoding="utf-8", errors="ignore")
    if suffix == ".csv":
        return _read_csv(path)
    if suffix in {".xlsx", ".xlsm"}:
        return _read_xlsx(path)
    raise ValueError(f"Unsupported knowledge file type: {suffix}")


def _read_csv(path: Path) -> str:
    lines = []
    with path.open("r", encoding="utf-8-sig", newline="", errors="ignore") as handle:
        reader = csv.reader(handle)
        for row in reader:
            lines.append(" | ".join(cell.strip() for cell in row if cell is not None))
    return "\n".join(line for line in lines if line.strip())


def _read_xlsx(path: Path) -> str:
    try:
        from openpyxl import load_workbook
    except ImportError as exc:
        raise RuntimeError("openpyxl is required to import xlsx files. Run: pip install -r requirements.txt") from exc

    workbook = load_workbook(path, read_only=True, data_only=True)
    lines = []
    for sheet in workbook.worksheets:
        lines.append(f"# {sheet.title}")
        for row in sheet.iter_rows(values_only=True):
            values = [str(value).strip() for value in row if value not in (None, "")]
            if values:
                lines.append(" | ".join(values))
    workbook.close()
    return "\n".join(lines)


def _chunk_text(text: str, chunk_size: int = 900) -> list[str]:
    blocks = [block.strip() for block in re.split(r"\n\s*\n", text) if block.strip()]
    chunks = []
    for block in blocks:
        if len(block) <= chunk_size:
            chunks.append(block)
            continue
        for start in range(0, len(block), chunk_size):
            chunk = block[start : start + chunk_size].strip()
            if chunk:
                chunks.append(chunk)
    return chunks


def _query_terms(query: str) -> set[str]:
    lowered = query.lower()
    terms = set(re.findall(r"[a-z0-9_+-]{2,}", lowered))
    cjk = re.findall(r"[\u4e00-\u9fff]{2,}", query)
    for item in cjk:
        if len(item) <= 4:
            terms.add(item)
        else:
            terms.update(item[index : index + 2] for index in range(len(item) - 1))
            terms.update(item[index : index + 3] for index in range(len(item) - 2))
    return {term for term in terms if term.strip()}


def _score_chunk(chunk: str, terms: set[str]) -> int:
    lowered = chunk.lower()
    score = 0
    for term in terms:
        count = lowered.count(term.lower())
        if count:
            score += count * min(len(term), 8)
    return score

