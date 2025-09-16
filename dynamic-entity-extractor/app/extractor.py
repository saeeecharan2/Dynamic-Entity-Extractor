from typing import Dict, Any, List, Optional
from .schemas import ExtractSchema, EntitySpec
import re

# -------------------- Regex Patterns --------------------
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
PHONE_RE = re.compile(r"(?:\+\d{1,3}[\s-]?)?(?:\(?\d{2,4}\)?[\s-]?)?\d{3,4}[\s-]?\d{3,4}")
DATE_RE = re.compile(r"\b(\d{1,2}[/-]\d{1,2}[/-]\d{2,4}|\d{4}-\d{2}-\d{2}|\b\w+\s\d{1,2},\s\d{4})\b")
MONEY_RE = re.compile(r"(?:USD|INR|EUR|\$|₹)\s*\d{1,3}(?:[ ,]\d{3})*(?:\.\d+)?|\b\d{1,3}(?:,\d{3})*(?:\.\d+)?\b")

# Top-level section names used to stop dynamic section scans
COMMON_HEADERS = [
    "experience", "work experience", "employment",
    "skills", "technical skills",
    "projects", "project experience", "projects experience", "academic projects", "selected projects",
    "education", "academics", "qualifications",
    "certifications", "awards", "publications", "summary", "objective"
]

# -------------------- Helper Functions --------------------

def _first(match_list: List[str]) -> Optional[str]:
    return match_list[0] if match_list else None

def _clean_lines(text: str) -> List[str]:
    return [ln.strip() for ln in text.splitlines() if ln.strip()]

def _repair_currency(text: str) -> str:
    """
    Join cases like '$109 5' -> '$1095' and '1,09 5.00' -> '1,095.00'
    Only fuses a single separated digit right after a currency/number.
    """
    text = re.sub(r"(\$\s*[\d,]+)\s+(\d)(\b)", r"\1\2\3", text)
    text = re.sub(r"(\b[\d,]+)\s+(\d)(\.\d{2}\b)?", r"\1\2\3", text)
    return text

def _split_sections(lines: List[str]) -> Dict[str, List[str]]:
    """Split document into header, table, footer (for invoices)"""
    header, table, footer = [], [], []
    mode = "header"

    for ln in lines:
        low = ln.lower()
        # Robust table header detection
        if re.search(r"\b(item|description)\b.*\b(qty|quantity)\b.*\b(unit\s*price|price)\b.*\b(total|amount)\b", low):
            mode = "table"
        elif "total amount" in low or "grand total" in low or re.search(r"\bamount\s+due\b", low):
            mode = "footer"

        if mode == "header":
            header.append(ln)
        elif mode == "table":
            table.append(ln)
        else:
            footer.append(ln)

    return {"header": header, "table": table, "footer": footer}

def _extract_key_value(lines: List[str], headers: List[str]) -> Optional[str]:
    """Extracts key: value pairs strictly from header/footer (anchored to line start)"""
    for h in headers:
        for ln in lines:
            match = re.search(rf"^\s*{h}\s*[:\-]\s*(.+)$", ln, re.IGNORECASE)
            if match:
                return match.group(1).strip()
    return None

def _extract_table(lines: List[str], headers: List[str]) -> List[Dict[str, str]]:
    """Extract invoice line items into structured dicts"""
    rows = []
    header_idx = None

    for i, ln in enumerate(lines):
        normalized_ln = re.sub(r"\s+", " ", ln.strip().lower())
        if any(h.lower() in normalized_ln for h in headers):
            header_idx = i
            break

    if header_idx is None:
        return []

    col_headers = [h.strip().lower() for h in re.split(r"\s{2,}|\t", lines[header_idx].strip())]

    for ln in lines[header_idx + 1:]:
        if not ln.strip():
            continue
        cols = re.split(r"\s{2,}|\t", ln.strip())
        if len(cols) < 2:
            continue
        row = {col_headers[i]: cols[i] for i in range(min(len(col_headers), len(cols)))}
        rows.append(row)

    return rows

def _sum_table_total(lines: List[str]) -> Optional[float]:
    """
    Greedy capture of the last numeric token per row as the row total.
    Returns sum of totals if any found.
    """
    totals = []
    for ln in lines:
        parts = re.findall(r"\$?\s*([\d,]+(?:\.\d{2})?)", ln)
        if len(parts) >= 1:
            try:
                val = float(parts[-1].replace(",", ""))
                totals.append(val)
            except Exception:
                pass
    return sum(totals) if totals else None

# -------------------- Resume helpers --------------------

def _extract_name(text: str, spacy_doc=None) -> Optional[str]:
    lines = _clean_lines(text)
    if lines:
        first_line = lines[0].strip()
        if first_line.isupper() and len(first_line.split()) >= 2:
            return first_line
    if spacy_doc:
        person_ents = [ent.text for ent in spacy_doc.ents if ent.label_ == "PERSON"]
        if person_ents:
            return person_ents[0]
    return None

def _extract_section_dynamic(text: str, headers, max_lines: int = 100) -> List[str]:
    """
    Extract the block of lines after any header in `headers` (string or list of strings),
    stopping when another top-level section header appears.
    """
    if isinstance(headers, str):
        header_list = [headers]
    else:
        header_list = list(headers)

    lines = _clean_lines(text)
    start = None

    # Find first matching header (case-insensitive, substring on the line)
    for i, ln in enumerate(lines):
        low = ln.lower()
        if any(h.lower() in low for h in header_list):
            start = i + 1
            break

    if start is None:
        return []

    section = []
    for ln in lines[start:start + max_lines]:
        # stop at next major section
        low = ln.lower()
        if any(h in low for h in [h.lower() for h in COMMON_HEADERS]):
            break
        section.append(ln)

    return [s for s in section if s.strip()]

def _split_skills(section: List[str]) -> List[str]:
    results = []
    for ln in section:
        ln = re.sub(
            r"^(Languages|Frameworks|Databases|Concepts|& Libraries|& Tools|Programming Languages|Tools & Platforms|Testing Frameworks|Data Visualization)\s*[:\-]?\s*",
            "",
            ln,
            flags=re.IGNORECASE,
        )
        parts = re.split(r"[,\|/]", ln)
        for p in parts:
            skill = p.strip(" -•")
            if skill:
                results.append(skill)
    return results

# -------------------- Coercion / Patterns --------------------

def _coerce_type(value: Any, spec: EntitySpec) -> Any:
    if value is None:
        return None
    try:
        if spec.type == "number":
            # allow "$1,095.50"
            if not isinstance(value, (int, float)):
                value = re.sub(r"[^0-9.]", "", str(value))
            return float(value)
        if spec.type == "boolean":
            if isinstance(value, bool):
                return value
            s = str(value).strip().lower()
            return s in {"true", "1", "yes", "y"}
        if spec.type == "array":
            return value if isinstance(value, list) else [value]
        if spec.type == "object":
            return value if isinstance(value, dict) else {"value": value}
        return str(value).strip()
    except Exception:
        return value

def _regex_for_pattern(pat: Optional[str]) -> Optional[re.Pattern]:
    if not pat:
        return None
    named = pat.lower()
    if named == "email":
        return EMAIL_RE
    if named == "phone":
        return PHONE_RE
    if named in ("date", "datetime"):
        return DATE_RE
    if named in ("money", "amount", "currency", "price", "total"):
        return MONEY_RE
    try:
        return re.compile(pat, re.IGNORECASE)
    except Exception:
        return None

# -------------------- Extraction Engine --------------------

class ExtractionEngine:
    def __init__(self, schema: ExtractSchema, enable_spacy: bool = True, enable_hf: bool = False):
        self.schema = schema
        self.enable_spacy = enable_spacy
        self.enable_hf = enable_hf
        self.nlp = None
        self.ner = None

        if self.enable_spacy:
            try:
                import spacy
                try:
                    self.nlp = spacy.load("en_core_web_sm")
                except Exception:
                    from spacy.cli import download
                    download("en_core_web_sm")
                    self.nlp = spacy.load("en_core_web_sm")
            except Exception:
                self.nlp = None

        if self.enable_hf:
            try:
                from transformers import pipeline
                self.ner = pipeline("ner", grouped_entities=True)
            except Exception:
                self.ner = None

    def extract(self, text: str) -> Dict[str, Any]:
        out: Dict[str, Any] = {}

        # Repair currency splits before anything else
        text = _repair_currency(text)

        lines = _clean_lines(text)
        spacy_doc = self.nlp(text) if self.nlp else None
        sections = _split_sections(lines)

        for original_name, spec in self.schema.entities.items():
            field_name = original_name.lower()
            value: Any = None

            # 1) Regex patterns from schema
            rx = _regex_for_pattern(spec.pattern)
            if rx:
                matches = rx.findall(text)
                if matches:
                    if isinstance(matches[0], tuple):
                        matches = [" ".join(m).strip() for m in matches]
                    value = matches if spec.type == "array" else _first(matches)

            # 2) Invoice strategies (if explicitly specified)
            if value is None and hasattr(spec, "strategy"):
                if spec.strategy == "key_value" and getattr(spec, "headers", None):
                    if field_name in {"vendor", "customer"}:
                        value = _extract_key_value(sections["header"], spec.headers)
                    else:
                        value = _extract_key_value(sections["header"] + sections["footer"], spec.headers)
                elif spec.strategy == "table" and getattr(spec, "headers", None):
                    value = _extract_table(sections["table"], spec.headers)

            # 2b) Default invoice label-based extraction (no strategy)
            if value is None and field_name in {"vendor", "customer", "invoice_date", "total_amount"}:
                label_map = {
                    "vendor": ["Vendor", "From", "Supplier"],
                    "customer": ["Customer", "Bill To", "Billed To", "Sold To"],
                    "invoice_date": ["Invoice Date", "Date"],
                    "total_amount": ["Total Amount", "Amount Due", "Grand Total", "Total"],
                }
                if field_name in {"vendor", "customer"}:
                    value = _extract_key_value(sections["header"], label_map[field_name])
                elif field_name == "invoice_date":
                    value = _extract_key_value(sections["header"], label_map[field_name]) or \
                            _extract_key_value(sections["footer"], label_map[field_name])
                elif field_name == "total_amount":
                    val = _extract_key_value(sections["footer"] + sections["header"], label_map[field_name])
                    if val is None:
                        monies = MONEY_RE.findall("\n".join(sections["footer"]))
                        if monies:
                            # pick the largest numeric value in footer
                            def to_float(m):
                                m2 = re.search(r"(\d{1,3}(?:,\d{3})*(?:\.\d+)?|\d+(?:\.\d+)?)", m)
                                return float(m2.group(1).replace(",", "")) if m2 else 0.0
                            val = max(monies, key=to_float)
                    value = val

            # 3) Resume sections (robust headers)
            if value is None:
                if field_name in {"name", "full_name", "person"}:
                    value = _extract_name(text, spacy_doc)
                elif field_name in {"experience", "work_experience"}:
                    value = _extract_section_dynamic(text, ["experience", "work experience", "employment"], max_lines=250)
                elif field_name in {"skills", "technical_skills"}:
                    section = _extract_section_dynamic(text, ["skills", "technical skills"], max_lines=120)
                    value = _split_skills(section)
                elif field_name in {"education", "academics", "qualifications"}:
                    section = _extract_section_dynamic(text, ["education", "academics", "qualifications"], max_lines=200)
                    if section:
                        value = section if spec.type == "array" else section[0]
                elif field_name in {"projects", "project_experience"}:
                    project_headers = [
                        "projects",
                        "project experience",
                        "projects experience",
                        "academic projects",
                        "selected projects"
                    ]
                    section = _extract_section_dynamic(text, project_headers, max_lines=220)
                    value = section  # schema expects array; we return list of lines

            # 4) spaCy fallback
            if value is None and spacy_doc is not None:
                if field_name in {"vendor", "supplier", "customer", "company"}:
                    org_ents = [ent.text for ent in spacy_doc.ents if ent.label_ in {"ORG", "FAC"}]
                    if org_ents:
                        value = org_ents[0]
                if field_name in {"date", "invoice_date", "order_date"}:
                    dates = [ent.text for ent in spacy_doc.ents if ent.label_ == "DATE"]
                    if dates:
                        value = dates[0]
                if field_name in {"total", "total_amount", "amount"} and value is None:
                    money = re.findall(MONEY_RE, text)
                    if money:
                        value = money[-1]

            # 5) HF fallback (optional)
            if value is None and self.ner is not None:
                ents = self.ner(text)
                candidates = []
                for ent in ents:
                    label = ent.get("entity_group", "").upper()
                    if field_name in {"name", "full_name", "person"} and label == "PER":
                        candidates.append(ent["word"])
                    if field_name in {"vendor", "supplier", "customer", "company"} and label == "ORG":
                        candidates.append(ent["word"])
                if candidates:
                    value = " ".join(candidates[:3]).strip()

            out[original_name] = _coerce_type(value, spec)

        # -------- Cross-check header total vs. computed table total (invoices) --------
        try:
            computed_total = _sum_table_total(sections.get("table", []))
            if computed_total and out.get("total_amount") is not None:
                try:
                    header_total = float(re.sub(r"[^0-9.]", "", str(out["total_amount"])))
                except Exception:
                    header_total = None
                if header_total is None or abs(header_total - computed_total) >= 0.5:
                    out["total_amount"] = computed_total
        except Exception:
            pass

        # Ensure required fields appear
        cleaned: Dict[str, Any] = {}
        for n, spec in self.schema.entities.items():
            v = out.get(n)
            if v is not None:
                cleaned[n] = v
            elif getattr(spec, "required", False):
                cleaned[n] = None
        return cleaned
