# app/service/processors/pdf_processor.py
import re
from collections import Counter
from typing import Optional, List

import fitz
from langchain_core.documents import Document
from .base import BaseProcessor
from app.service.doc_processing.profiles import ChunkProfile


# ---------------------------------------------------------------------------
# 1) Icon fonts
# Some manuals draw icons with a special font. Each "letter" in that font is really
# a picture, so plain text extraction turns icons into random letters.
# Example (BOSS GT-1): "Simultaneously press switches [I] and [H]" really shows
# "[▼] and [▲]". We replace those letters ONLY inside the icon font,
# so normal letters I and H in the text are not touched.
# Found by rendering each icon from the PDF and looking at it.
# ---------------------------------------------------------------------------
ICON_FONTS = {
    "RolandOwnersManual": {
        "I": "▼", "H": "▲",          # the two foot switches
        "?": "▼",                     # "next step" arrow between steps
        "0": "→", "&": "→",           # arrows
        "5": "•",                     # "effect is off" dot
        "˜": "16th note", "ª": "whole note", "¸": "quarter note",  # BPM note values
        ".": "↕", "/": "↕",           # cable direction
        "p": "►",                     # play button
        "O": "",                      # USB logo (the word "USB" is already in the text)
    },
}


def _icon_map(font_name: str):
    for prefix, mapping in ICON_FONTS.items():
        if font_name.startswith(prefix):
            return mapping
    return None


def _span_text(span: dict) -> str:
    text = span.get("text", "")
    mapping = _icon_map(span.get("font", ""))
    if mapping is None:
        return text
    return "".join(mapping.get(ch, ch) for ch in text)


# ---------------------------------------------------------------------------
# 2) Section headings
# A heading is a short line in a clearly bigger font than the body text.
# The body size = the most common font size in the document.
# ---------------------------------------------------------------------------
HEADING_SIZE_RATIO = 1.2   # at least 20% bigger than body text
HEADING_MAX_CHARS = 80
# A heading in the first part of a chunk also names that chunk
# (e.g. a chunk that starts "26 | Other Settings | TUNER | ..." is the TUNER section)
HEADING_LOOKAHEAD_CHARS = 120
_HAS_LETTER = re.compile(r"[A-Za-z\u4e00-\u9fff]")


_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f]")
_STEP_OR_NOTE = re.compile(r"^(\d+[.)]|[*•\-–])\s*")   # "1. Press...", "* Note", "- item"


def _clean(text: str) -> str:
    # Remove invisible control characters (some PDFs put \x08 after headings)
    return _CONTROL_CHARS.sub(" ", text).strip()


# A line that ends with one of these words is a sentence cut by a line break
_DANGLING_WORDS = {"to", "the", "a", "an", "of", "and", "or", "in", "on", "for",
                   "with", "that", "are", "is", "be", "can", "you", "your", "by", "from"}


def _is_heading(text: str, size: float, body_size: float, bold: bool = False) -> bool:
    t = _clean(text)
    if not (3 <= len(t) <= HEADING_MAX_CHARS):
        return False
    if not _HAS_LETTER.search(t):        # page numbers, symbols only
        return False
    if ". . ." in t or "...." in t or "__" in t:   # table of contents lines, blank form lines
        return False
    if t.endswith((".", "。", ":", ",")):           # full sentences are not headings
        return False
    if _STEP_OR_NOTE.match(t):                      # numbered steps and notes
        return False
    if t[0].islower():                              # middle of a sentence
        return False
    last_word = t.split()[-1].lower().strip("“”\"'")
    if last_word in _DANGLING_WORDS:                # sentence cut by a line break
        return False
    # Some manuals (BOSS) mark headings with a bold font, not a bigger one: "TUNER"
    if bold and t.isupper() and len(t) <= 40 and size >= body_size * 0.95:
        return True
    return size >= body_size * HEADING_SIZE_RATIO


class PDFProcessor(BaseProcessor):
    def __init__(self):
        super().__init__()

    def extract_text(self, file_path: str) -> str:
        return "\n".join(p["text"] for p in self.extract_pages(file_path))

    def _body_font_size(self, doc) -> float:
        sizes = Counter()
        for page in doc:
            for b in page.get_text("dict")["blocks"]:
                for l in b.get("lines", []):
                    for s in l["spans"]:
                        sizes[round(s["size"], 1)] += len(s["text"].strip())
        return sizes.most_common(1)[0][0] if sizes else 10.0

    def extract_pages(self, file_path: str) -> List[dict]:
        """
        Text per page, with icon letters fixed, plus the headings on that page
        and where each heading starts in the page text.
        """
        pages = []
        with fitz.open(file_path) as doc:
            body = self._body_font_size(doc)
            for i, page in enumerate(doc):
                parts: List[str] = []
                headings: List[tuple] = []   # (offset in page text, heading text)
                offset = 0
                for b in page.get_text("dict")["blocks"]:
                    for l in b.get("lines", []):
                        line = "".join(_span_text(s) for s in l["spans"])
                        if not line.strip():
                            continue
                        size = max((s["size"] for s in l["spans"]), default=0)
                        bold = all(
                            any(w in s.get("font", "") for w in ("Bold", "Semibold", "Heavy", "Black"))
                            for s in l["spans"] if s["text"].strip()
                        )
                        if _is_heading(line, size, body, bold):
                            headings.append((offset, _clean(line)))
                        parts.append(line)
                        offset += len(line) + 1   # +1 for the "\n" join below
                text = "\n".join(parts).strip()
                if text:
                    pages.append({"page": i + 1, "text": text, "headings": headings})
        return pages

    def process_to_chunks(self, file_path: str, profile: Optional[ChunkProfile] = None):
        """
        Split per page, keep the page number, and (if the profile is header_aware)
        start each chunk with the section heading it belongs to.
        Before: a chunk cut in the middle of a section lost its heading,
        so a search for "Looper" could miss the second half of the Looper section.
        """
        pages = self.extract_pages(file_path)
        splitter = self._build_splitter(profile)
        use_headings = profile is None or getattr(profile, "header_aware", True)

        all_chunks = []
        current = None   # heading carried over from earlier pages
        for p in pages:
            docs = splitter.create_documents([p["text"]])
            for doc in docs:
                start = doc.metadata.get("start_index", 0) or 0
                # The last heading that starts before this chunk, or near its beginning
                for off, h in p["headings"]:
                    if off <= start + HEADING_LOOKAHEAD_CHARS:
                        current = h
                section = current
                if use_headings and section and not doc.page_content.lstrip().startswith(section):
                    doc.page_content = f"[Section: {section}]\n{doc.page_content}"
                doc.metadata["page"] = p["page"]
                if section:
                    doc.metadata["section"] = section
                all_chunks.append(doc)
            # The last heading on this page continues onto the next page
            if p["headings"]:
                current = p["headings"][-1][1]

        return all_chunks
