"""
Features 1-4, 30, 39: CSV Upload, Manual Trigger, Domain Normalizer,
Row-by-Row Loop, De-duplication, Input Validation.

A lead list needs two columns: a company name and a domain (or website).
Common header names from CRM exports are understood, so a HubSpot,
Salesforce, Apollo.io or LinkedIn export can be used as it is. Optional
columns (country, industry, founded, employees, description, tech stack,
LinkedIn) are kept and used when the web lookup finds nothing better.
"""
import csv
import io
import re
from pathlib import Path

MAX_FILE_BYTES = 50 * 1024 * 1024
MAX_ROWS = 10000


class IngestionError(ValueError):
    """The lead list cannot be used. The message says why in plain words."""


# Header names (lower case) that map to each field. The first match wins.
HEADER_ALIASES = {
    "company_name": ["company_name", "company name", "company", "name", "account name", "account",
                     "organization name", "organisation name", "organization", "organisation"],
    "domain": ["domain", "company domain name", "company domain", "website", "website url",
               "organization website", "url", "web", "site", "homepage"],
    "hq_country": ["hq_country", "country", "billingcountry", "billing country", "hq country",
                   "country/region", "location"],
    "industry": ["industry", "sector", "vertical"],
    "founding_year": ["founding_year", "founded", "year founded", "founded year", "founding year"],
    "employee_estimate": ["employee_estimate", "employees", "employee count", "company size",
                          "number of employees", "numberofemployees", "size", "headcount"],
    "description": ["description", "about", "summary"],
    "tech_stack": ["tech_stack", "tech stack", "technologies", "tools"],
    "social_linkedin": ["social_linkedin", "linkedin", "linkedin url", "company linkedin url"],
}

# Shown on the Import page. Each maps a known export format to its column names.
IMPORT_TEMPLATES = [
    {"name": "Default", "company_col": "company_name", "domain_col": "domain",
     "extras": "hq_country, industry, founding_year, employee_estimate"},
    {"name": "HubSpot", "company_col": "Company name", "domain_col": "Company Domain Name",
     "extras": "Industry, Country/Region, Number of Employees"},
    {"name": "Salesforce", "company_col": "Account Name", "domain_col": "Website",
     "extras": "Industry, BillingCountry, NumberOfEmployees"},
    {"name": "Apollo.io", "company_col": "Organization Name", "domain_col": "Organization Website",
     "extras": "Industry, Employee Count"},
    {"name": "LinkedIn", "company_col": "Company", "domain_col": "Website",
     "extras": "Industry, Company Size"},
]

_DOMAIN_RE = re.compile(r"^(?=.{4,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{1,62}$")


def _decode(raw: bytes) -> str:
    """Read bytes as text. Handles UTF-8 (with or without BOM), UTF-16 from Excel, and Windows-1252."""
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16")
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("latin-1")


def _sniff_delimiter(text: str) -> str:
    first_line = next((ln for ln in text.splitlines() if ln.strip()), "")
    counts = {d: first_line.count(d) for d in (",", ";", "\t", "|")}
    best = max(counts, key=counts.get)
    return best if counts[best] > 0 else ","


def _map_headers(headers: list[str], columns: dict = None) -> dict:
    """
    Return {field: original header} for every field we can find.
    columns lets the caller name the company and domain columns directly,
    for files whose headers are not in the known list.
    """
    normalized = {}
    for h in headers:
        if h is None:
            continue
        key = re.sub(r"\s+", " ", str(h).strip().lower().replace("_", " "))
        normalized.setdefault(key, h)
    mapping = {}
    for field, aliases in HEADER_ALIASES.items():
        for alias in aliases:
            alias_key = alias.replace("_", " ")
            if alias_key in normalized:
                mapping[field] = normalized[alias_key]
                break
    for field, header in (columns or {}).items():
        key = re.sub(r"\s+", " ", str(header or "").strip().lower().replace("_", " "))
        if not key:
            continue
        if key not in normalized:
            raise IngestionError(
                f"The column '{header}' is not in the file. Columns found: "
                + (", ".join(str(h) for h in headers if h) or "none") + ".")
        mapping[field] = normalized[key]
    return mapping


def normalize_domain(domain: str) -> str:
    """Feature 3: Clean and standardize a domain string."""
    d = (domain or "").strip().lower()
    d = re.sub(r'^[a-z][a-z0-9+.-]*://', '', d)   # http://, https://, any scheme
    d = d.split('/')[0].split('?')[0].split('#')[0]
    d = d.split('@')[-1]                           # an email address or user:pass@host
    d = d.split(':')[0]
    d = re.sub(r'^www\.', '', d)
    return d.strip(". ")


def is_valid_domain(domain: str) -> bool:
    return bool(_DOMAIN_RE.match(domain or ""))


def _name_from_domain(domain: str) -> str:
    return domain.split(".")[0].replace("-", " ").title()


def _clean_optional(field: str, value: str):
    value = (value or "").strip()
    if not value:
        return None
    if field == "founding_year":
        match = re.search(r"\b(1[6-9]\d{2}|20\d{2})\b", value)
        return int(match.group(1)) if match else None
    if field == "tech_stack":
        return [t.strip() for t in re.split(r"[;|,]", value) if t.strip()]
    return value[:500]


def parse_lead_bytes(raw: bytes, columns: dict = None) -> tuple[list[dict], list[str]]:
    """Parse an uploaded file's bytes. Same rules as parse_leads."""
    if len(raw) > MAX_FILE_BYTES:
        raise IngestionError("The file is larger than 50 MB.")
    if raw[:4] == b"PK\x03\x04" or raw[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":
        raise IngestionError("This looks like an Excel file. Save the sheet as CSV and try again.")
    if b"\x00" in raw[:2000] and not raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        raise IngestionError("This file is not text. Upload a CSV file.")
    return parse_leads(_decode(raw), columns)


def parse_leads(text: str, columns: dict = None) -> tuple[list[dict], list[str]]:
    """
    Turn CSV text into lead dicts. Returns (leads, notes).
    Raises IngestionError when nothing usable is in the text.
    """
    if not text or not text.strip():
        raise IngestionError("The file is empty.")
    delimiter = _sniff_delimiter(text)
    try:
        reader = csv.DictReader(io.StringIO(text, newline=""), delimiter=delimiter)
        headers = reader.fieldnames or []
        mapping = _map_headers(headers, columns)
        if "domain" not in mapping:
            found = ", ".join(str(h) for h in headers if h) or "none"
            raise IngestionError(
                "No domain column found. The file needs a header row with a column named "
                "'domain' or 'website' (and ideally 'company_name'). "
                f"Columns found: {found}.")

        leads, notes = [], []
        seen = set()
        duplicates = 0
        for line_no, row in enumerate(reader, 2):
            if line_no - 1 > MAX_ROWS:
                notes.append(f"Stopped at {MAX_ROWS:,} rows. The rest of the file was not read.")
                break
            def get(field, row=row):
                return (row.get(mapping[field]) or "").strip() if field in mapping else ""
            raw_domain = get("domain")
            name = get("company_name")
            if not raw_domain and not name:
                continue  # blank line
            if not raw_domain:
                notes.append(f"Row {line_no}: no domain for '{name}', skipped.")
                continue
            domain = normalize_domain(raw_domain)
            if not is_valid_domain(domain):
                notes.append(f"Row {line_no}: '{raw_domain}' is not a valid domain, skipped.")
                continue
            if domain in seen:
                duplicates += 1
                continue
            seen.add(domain)
            if not name:
                name = _name_from_domain(domain)
                notes.append(f"Row {line_no}: no company name, using '{name}'.")
            lead = {"company_name": name[:200], "domain": domain}
            for field in HEADER_ALIASES:
                if field in ("company_name", "domain"):
                    continue
                value = _clean_optional(field, get(field))
                if value not in (None, "", []):
                    lead[field] = value
            leads.append(lead)
    except csv.Error as e:
        raise IngestionError(f"The file could not be read as CSV: {e}") from e

    if duplicates:
        notes.append(f"Removed {duplicates} duplicate domain(s).")
    if not leads:
        detail = " ".join(notes[:3])
        raise IngestionError(("No usable rows found. Each row needs a domain. " + detail).strip())
    return leads, notes


def read_lead_file(file_path: str) -> tuple[list[dict], list[str]]:
    """Read a CSV file from disk. Raises IngestionError with a plain message on any problem."""
    path = Path(file_path)
    if not path.exists():
        raise IngestionError(f"File not found: {file_path}")
    if path.is_dir():
        raise IngestionError(f"{file_path} is a folder, not a CSV file.")
    if path.suffix.lower() in (".xlsx", ".xls"):
        raise IngestionError("Excel files are not read directly. Save the sheet as CSV and try again.")
    size = path.stat().st_size
    if size == 0:
        raise IngestionError("The file is empty.")
    if size > MAX_FILE_BYTES:
        raise IngestionError("The file is larger than 50 MB.")
    return parse_leads(_decode(path.read_bytes()))


def validate_csv(file_path: str) -> list[str]:
    """Feature 39: Validate CSV structure and return list of issues (empty when fine)."""
    try:
        _, notes = read_lead_file(file_path)
        return notes
    except IngestionError as e:
        return [str(e)]


def load_csv(file_path: str) -> list[dict]:
    """Feature 1: Load a CSV of company names + domains. Raises IngestionError when unusable."""
    leads, notes = read_lead_file(file_path)
    for note in notes:
        print(f"  [VALIDATION] {note}")
    print(f"[INGEST] Loaded {len(leads)} companies from {Path(file_path).name}")
    return leads


def deduplicate(leads: list[dict]) -> list[dict]:
    """Feature 30: Detect and merge duplicate company rows."""
    seen = {}
    unique = []
    dupes = 0
    for lead in leads:
        domain = lead["domain"]
        if domain in seen:
            dupes += 1
            continue
        seen[domain] = True
        unique.append(lead)
    if dupes:
        print(f"  [DEDUP] Removed {dupes} duplicate domains")
    return unique


def prepare_leads(file_path: str) -> list[dict]:
    """Load CSV, normalize domains, deduplicate. Returns list of lead dicts."""
    leads = deduplicate(load_csv(file_path))
    print(f"[INGEST] {len(leads)} unique leads ready for enrichment")
    return leads


def leads_from_records(records: list) -> tuple[list[dict], list[str]]:
    """Validate leads that arrive as JSON objects (webhook). Same rules as the CSV path."""
    leads, notes, seen = [], [], set()
    for i, rec in enumerate(records or [], 1):
        if not isinstance(rec, dict):
            notes.append(f"Item {i}: not an object, skipped.")
            continue
        raw = str(rec.get("domain") or rec.get("website") or "").strip()
        domain = normalize_domain(raw)
        if not is_valid_domain(domain):
            notes.append(f"Item {i}: '{raw}' is not a valid domain, skipped.")
            continue
        if domain in seen:
            continue
        seen.add(domain)
        name = str(rec.get("company_name") or rec.get("company") or "").strip() or _name_from_domain(domain)
        lead = {"company_name": name[:200], "domain": domain}
        for field in ("hq_country", "industry", "founding_year", "employee_estimate", "description"):
            value = _clean_optional(field, str(rec.get(field) or ""))
            if value not in (None, "", []):
                lead[field] = value
        leads.append(lead)
    return leads, notes
