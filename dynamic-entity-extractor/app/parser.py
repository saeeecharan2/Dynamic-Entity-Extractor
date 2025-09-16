from typing import List
from pydantic import BaseModel
import io

def _join_chunks(chunks: List[str]) -> str:
    # Join while keeping paragraph boundaries
    return "\n".join([c.strip() for c in chunks if c and c.strip()])

class ParsedDoc(BaseModel):
    text: str

def parse_document(file_bytes: bytes, filename: str) -> ParsedDoc:
    """
    Try Unstructured first; fall back to PyPDF for PDFs, python-docx for DOCX.
    """
    # 1) Unstructured (works for many formats)
    try:
        from unstructured.partition.auto import partition
        elements = partition(file=io.BytesIO(file_bytes), metadata_filename=filename)
        chunks = [getattr(el, "text", None) for el in elements]
        text = _join_chunks(chunks)
        if text and text.strip():
            return ParsedDoc(text=text)
    except Exception:
        pass

    # 2) DOCX parsing
    try:
        if filename.lower().endswith(".docx"):
            from docx import Document
            doc = Document(io.BytesIO(file_bytes))
            paragraphs = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
            text = _join_chunks(paragraphs)
            return ParsedDoc(text=text)
    except Exception:
        pass

    # 3) PDF fallback
    try:
        if filename.lower().endswith(".pdf"):
            from pypdf import PdfReader
            reader = PdfReader(io.BytesIO(file_bytes))
            pages = [page.extract_text() or "" for page in reader.pages]
            text = _join_chunks(pages)
            return ParsedDoc(text=text)
    except Exception:
        pass

    # 4) Plain bytes decode as last resort
    try:
        text = file_bytes.decode("utf-8", errors="ignore")
        return ParsedDoc(text=text)
    except Exception:
        return ParsedDoc(text="")
