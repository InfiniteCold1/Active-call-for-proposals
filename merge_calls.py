import asyncio
import csv
import difflib
import io
import json
import re
import urllib.request
from datetime import date, datetime
from urllib.parse import urljoin

try:
    from dateutil import parser as date_parser
except Exception:
    date_parser = None

try:
    from playwright.async_api import async_playwright
except Exception:
    async_playwright = None

SHEET_ID = "1t352KbG0gFpu_QK7BVjBrcwLy5Kthq4JmHRy_AtVHUM"
DHARWAD_ENDPOINTS = [
    f"https://opensheet.elk.sh/{SHEET_ID}/Sheet1",
    f"https://docs.google.com/spreadsheets/d/{SHEET_ID}/export?format=csv",
    f"https://docs.google.com/spreadsheets/d/{SHEET_ID}/gviz/tq?tqx=out:csv&sheet=Sheet1",
    f"https://docs.google.com/spreadsheets/d/{SHEET_ID}/pub?output=csv",
    f"https://docs.google.com/spreadsheets/d/{SHEET_ID}/gviz/tq?tqx=out:json",
]
BITMESRA_URL = "https://bitmesra.ac.in/Other-Department-Pages/content/1/202/698"
BITMESRA_BASE = "https://bitmesra.ac.in"
BITMESRA_JINA = "https://r.jina.ai/" + BITMESRA_URL
OUT = "calls.json"

UA = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/120.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,application/json,text/csv,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}

ROLLING_RE = re.compile(
    r"(rolling|throughout|year[- ]round|always open|ongoing|"
    r"continuous|open anytime|anytime|no deadline)",
    re.I,
)
CLOSED_RE = re.compile(r"\b(expired|closed|inactive|link expired)\b", re.I)
BAD_TITLE_RE = re.compile(
    r"(view official|eligibility\s*\(pdf\)|click here|download\s*pdf|"
    r"read more|view pdf|notification\s*pdf|apply online|advertisement|circular)",
    re.I,
)


def get(url, timeout=45):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8-sig", errors="ignore")


def clean(s):
    return re.sub(r"\s+", " ", str(s or "")).strip()


def norm(s):
    return re.sub(r"[^a-z0-9]+", " ", clean(s).lower()).strip()


def strip_markdown(s):
    s = clean(s)
    s = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", s)
    s = s.replace("**", "").replace("__", "").replace("`", "")
    return clean(s)


def clean_scheme_title(s):
    t = strip_markdown(s)
    if not t or BAD_TITLE_RE.search(t) and len(t) < 70:
        return ""

    # Remove "Active / Expired / Apply Now" trailing labels
    t = re.sub(r"\s*(Active|Expired|Apply Now|View Official.*|Apply Online.*)\s*$", "", t, flags=re.I)
    t = t.strip(" -|•>[]()")

    # Trim long description sentence after period (e.g. ". Follow-on research...", ". Investigator-initiated...")
    m = re.split(
        r"\.\s+(?=(Follow-on|Investigator|Applications|Subject|The\s|This\s|Research subject|Eligibility))",
        t,
        maxsplit=1,
        flags=re.I,
    )
    if m and len(m[0]) >= 15:
        t = m[0].strip()

    # Trim dash description if following part starts lowercase (e.g. "Postdoctoral Fellowships – internationally mobile...")
    m2 = re.split(r"\s+[–-]\s+(?=[a-z])", t, maxsplit=1)
    if m2 and len(m2[0]) >= 12:
        t = m2[0].strip()

    # Remove trailing status words again
    t = re.sub(r"\s*(Active|Expired|View Official.*|Apply Now.*)\s*$", "", t, flags=re.I)
    t = clean(t).strip(" -|•>[]()")
    if len(t) > 140:
        t = t[:137].rstrip() + "…"
    return t


def infer_agency(text, link=""):
    blob = (clean(text) + " " + clean(link)).lower()

    if ("icssr" in blob or "social science research" in blob) and ("adbi" in blob or "asian development bank" in blob):
        return "ICSSR & ADBI"
    if ("dst" in blob or "department of science" in blob) and ("snsf" in blob or "swiss" in blob):
        return "DST-SNSF"
    if "birac" in blob or "biotechnology industry research assistance" in blob:
        return "BIRAC"
    if "icmr" in blob or "indian council of medical research" in blob or "icmr.gov.in" in blob:
        return "ICMR"
    if "icssr" in blob or "indian council of social science" in blob or "icssr.org" in blob:
        return "ICSSR"
    if "anrf" in blob or "anusandhan national research" in blob or "ramanujan" in blob or "anrf.gov.in" in blob:
        return "ANRF"
    if "igstc" in blob or "indo-german science and technology" in blob:
        return "IGSTC"
    if "embo" in blob or "european molecular biology" in blob or "embo.org" in blob:
        return "EMBO"
    if "drdo" in blob or "defence research" in blob or "dftm" in blob or "drdo.gov.in" in blob:
        return "DRDO"
    if "nbhm" in blob or "atomic energy" in blob:
        return "NBHM"
    if "brns" in blob or "board of research in nuclear" in blob:
        return "BRNS"
    if "dbt" in blob or "department of biotechnology" in blob or "dbtindia.gov.in" in blob:
        return "DBT"
    if "dst" in blob or "department of science" in blob or "dst.gov.in" in blob:
        return "DST"
    if "csir" in blob or "council of scientific" in blob or "csir.res.in" in blob:
        return "CSIR"
    if "meity" in blob or "electronics & information technology" in blob:
        return "MeitY"
    if "ministry of steel" in blob:
        return "Ministry of Steel"
    if "mnre" in blob or "new and renewable energy" in blob:
        return "MNRE"
    if "cefipra" in blob or "indo-french" in blob:
        return "CEFIPRA"
    if "ugc" in blob:
        return "UGC"
    if "aicte" in blob:
        return "AICTE"
    if "isro" in blob or "ursc" in blob:
        return "ISRO"
    return ""


def normalize_agency(agency, title="", link=""):
    s = clean(agency)
    low = s.lower()

    # Handle combined ICSSR & ADBI even if agency cell is long
    if ("icssr" in low or "social science" in low) and ("adbi" in low or "asian development bank" in low):
        return "ICSSR & ADBI"
    if ("dst" in low or "science & technology" in low or "science and technology" in low) and ("snsf" in low or "swiss" in low or "switzerland" in low):
        return "DST-SNSF"

    aliases = [
        ("swiss national science foundation", "DST-SNSF"),
        ("snsf", "DST-SNSF"),
        ("biotechnology industry research assistance council", "BIRAC"),
        ("indian council of medical research", "ICMR"),
        ("indian council of social science research", "ICSSR"),
        ("anusandhan national research foundation", "ANRF"),
        ("indo-german science and technology centre", "IGSTC"),
        ("department of biotechnology", "DBT"),
        ("department of science & technology", "DST"),
        ("department of science and technology", "DST"),
        ("defence research and development organisation", "DRDO"),
        ("defence research and development organization", "DRDO"),
        ("european molecular biology organization", "EMBO"),
        ("european molecular biology organisation", "EMBO"),
        ("ministry of steel", "Ministry of Steel"),
        ("igstc", "IGSTC"),
        ("embo", "EMBO"),
        ("nbhm", "NBHM"),
        ("brns", "BRNS"),
        ("anrf", "ANRF"),
        ("birac", "BIRAC"),
        ("icmr", "ICMR"),
        ("icssr", "ICSSR"),
        ("adbi", "ADBI"),
        ("drdo", "DRDO"),
        ("dst", "DST"),
        ("dbt", "DBT"),
        ("csir", "CSIR"),
        ("meity", "MeitY"),
        ("mnre", "MNRE"),
        ("cefipra", "CEFIPRA"),
        ("ugc", "UGC"),
        ("aicte", "AICTE"),
    ]

    for key, val in aliases:
        if key in low:
            return val

    m = re.search(r"\(([A-Z][A-Z0-9&./-]{1,12})\)", s)
    if m:
        return m.group(1)

    # Infer if agency is empty or generic
    if not s or s == "—" or len(s) > 120:
        inferred = infer_agency(title, link)
        if inferred:
            return inferred

    inferred = infer_agency(s, "")
    if inferred and (not s or len(s) > 60):
        return inferred

    return s[:60] if s else (infer_agency(title, link) or "—")


def is_agency_like(text):
    t = clean(text)
    low = t.lower()
    if not t or len(low) > 180:
        return False
    if ("icssr" in low and ("adbi" in low or "asian development bank" in low)):
        return True
    if (("dst" in low or "science" in low) and ("snsf" in low or "swiss" in low)):
        return True
    keywords = [
        "agency", "council", "department", "ministry", "foundation",
        "organization", "organisation", "commission", "board", "institute",
        "birac", "icmr", "icssr", "anrf", "dst", "dbt", "drdo", "csir",
        "embo", "igstc", "nbhm", "brns", "meity", "mnre", "adbi", "snsf",
        "steel", "science and technology", "biotechnology", "medical research",
        "social science", "defence research", "atomic energy"
    ]
    if any(k in low for k in keywords):
        # Avoid matching long scheme titles that merely contain "research"
        if len(low) <= 110:
            return True
    return False


def extract_urls(text):
    s = str(text or "")
    urls = re.findall(r"https?://[^\s<>)\]\"']+", s)
    urls += re.findall(r"\[[^\]]*\]\(([^)\s]+)\)", s)
    urls += re.findall(r"href=[\"']([^\"']+)[\"']", s, flags=re.I)
    out = []
    for u in urls:
        u = u.rstrip(".,;)]")
        if u.startswith("http"):
            out.append(u)
        elif u.startswith("/"):
            out.append(urljoin(BITMESRA_BASE, u))
    return out


def parse_deadline(raw):
    """
    Returns ("rolling", None), ("date", "YYYY-MM-DD"), or (None, None)
    """
    s = clean(raw)
    if not s:
        return None, None
    if ROLLING_RE.search(s):
        return "rolling", None
    if CLOSED_RE.search(s):
        return None, None

    s2 = re.sub(
        r"^(deadline|last date|closing date|due date|closing|apply by)\s*[:\-]?\s*",
        "",
        s,
        flags=re.I,
    ).strip()
    s2 = re.sub(r"(\d{1,2})(st|nd|rd|th)\b", r"\1", s2, flags=re.I)
    s2 = re.sub(r"(\d{1,2})-([A-Za-z]{3,9})-(\d{4})", r"\1 \2 \3", s2)

    # Google Sheets Date(YYYY, M, D) — month 0-based
    m = re.search(r"Date\((\d{4}),(\d{1,2}),(\d{1,2})\)", s2)
    if m:
        try:
            return "date", date(int(m.group(1)), int(m.group(2)) + 1, int(m.group(3))).isoformat()
        except Exception:
            pass

    # ISO YYYY-MM-DD
    m = re.search(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})", s2)
    if m:
        try:
            return "date", date(int(m.group(1)), int(m.group(2)), int(m.group(3))).isoformat()
        except Exception:
            pass

    # DD-MM-YYYY / DD/MM/YYYY
    m = re.search(r"(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})", s2)
    if m:
        d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if mo > 12:
            d, mo = mo, d
        try:
            return "date", date(y, mo, d).isoformat()
        except Exception:
            pass

    # 30 Dec 2026 / 30th December 2026
    m = re.search(r"(\d{1,2})\s+([A-Za-z]{3,9}),?\s+(\d{4})", s2)
    if m:
        for fmt in ("%d %b %Y", "%d %B %Y"):
            try:
                return "date", datetime.strptime(f"{m.group(1)} {m.group(2)} {m.group(3)}", fmt).date().isoformat()
            except Exception:
                pass

    # Dec 30, 2026
    m = re.search(r"([A-Za-z]{3,9})\s+(\d{1,2}),?\s+(\d{4})", s2)
    if m:
        for fmt in ("%b %d %Y", "%B %d %Y"):
            try:
                return "date", datetime.strptime(f"{m.group(1)} {m.group(2)} {m.group(3)}", fmt).date().isoformat()
            except Exception:
                pass

    if date_parser:
        for dayfirst in (True, False):
            try:
                dt = date_parser.parse(s2, dayfirst=dayfirst, fuzzy=True).date()
                if 2024 <= dt.year <= 2040:
                    return "date", dt.isoformat()
            except Exception:
                pass

    return None, None


def is_future_iso(iso):
    if not iso:
        return False
    try:
        return date.fromisoformat(iso) >= date.today()
    except Exception:
        return False


# ---------------- IIT Dharwad ----------------

def parse_dharwad_rows(rows):
    out = []
    for r in rows:
        if not isinstance(r, dict):
            continue
        d = {clean(k).lower(): clean(v) for k, v in r.items()}
        raw_scheme = d.get("scheme") or d.get("title") or d.get("name") or ""
        scheme = clean_scheme_title(raw_scheme)
        raw_agency = d.get("agnecy") or d.get("agency") or d.get("sponsor") or ""
        raw_dl = d.get("deadline") or d.get("last date") or ""
        urls = extract_urls(d.get("link") or d.get("url") or "")
        link = urls[0] if urls else ""

        if not scheme:
            continue

        kind, iso = parse_deadline(raw_dl)
        if kind == "rolling":
            deadline = "Rolling"
        elif kind == "date" and is_future_iso(iso):
            deadline = iso
        else:
            continue

        agency = normalize_agency(raw_agency, scheme, link)
        out.append({
            "Scheme": scheme,
            "Agency": agency or "—",
            "Deadline": deadline,
            "Link": link,
        })

    print(f"Dharwad active/rolling calls: {len(out)}")
    return out


def fetch_dharwad():
    for idx, url in enumerate(DHARWAD_ENDPOINTS):
        try:
            text = get(url)
            if idx == 0 or url.endswith("csv") or "out:csv" in url or "output=csv" in url or "format=csv" in url:
                data = json.loads(text)
                if isinstance(data, list) and data:
                    return parse_dharwad_rows(data)
            elif "out:json" in url:
                m = re.search(r"setResponse\((.*)\);?\s*$", text, re.S)
                if m:
                    data = json.loads(m.group(1))
                    table = data.get("table", {})
                    cols = [c.get("label", "").lower() for c in table.get("cols", [])]
                    rows = []
                    for r in table.get("rows", []):
                        cells = r.get("c", [])
                        obj = {}
                        for i, col in enumerate(cols):
                            if i < len(cells) and cells[i]:
                                obj[col] = cells[i].get("f") or cells[i].get("v") or ""
                        rows.append(obj)
                    if rows:
                        return parse_dharwad_rows(rows)
            else:
                rows = list(csv.DictReader(io.StringIO(text)))
                if rows:
                    return parse_dharwad_rows(rows)
        except Exception as e:
            print(f"Dharwad endpoint {idx} failed: {e}")

    print("Dharwad active/rolling calls: 0")
    return []


# ---------------- BIT Mesra ----------------

def parse_bitmesra_rows(rows):
    if not rows or len(rows) < 2:
        return []

    header_idx = 0
    for i, row in enumerate(rows[:8]):
        joined = " ".join(clean(c.get("text", "")).lower() for c in row)
        if sum(1 for kw in ["agency", "deadline", "last date", "scheme", "title", "link", "call", "proposal"] if kw in joined) >= 2:
            header_idx = i
            break

    headers = [clean(c.get("text", "")).lower() for c in rows[header_idx]]

    def find_col(include, exclude=()):
        for i, h in enumerate(headers):
            if any(ex in h for ex in exclude):
                continue
            if any(k in h for k in include):
                return i
        return None

    a_col = find_col(["agency", "sponsor", "funder", "department", "ministry", "organization", "organisation"])
    d_col = find_col(["last date", "deadline", "closing", "due", "date"])
    s_col = find_col(
        ["scheme", "title", "proposal", "call", "programme", "program", "subject", "topic"],
        exclude=["agency", "sponsor", "funder", "department", "ministry", "organization", "organisation", "date", "deadline", "last", "closing", "link", "url", "apply"],
    )
    l_col = find_col(["link", "url", "apply", "details", "notification", "view", "download", "pdf", "document", "click", "form"])

    out = []
    for row in rows[header_idx + 1:]:
        cells = [strip_markdown(c.get("text", "")) for c in row]
        if not any(cells):
            continue
        joined = " ".join(cells)
        if CLOSED_RE.search(joined):
            continue

        # 1) Deadline
        kind, iso = None, None
        if d_col is not None and d_col < len(cells):
            kind, iso = parse_deadline(cells[d_col])
        if kind is None:
            for c in cells:
                kind, iso = parse_deadline(c)
                if kind:
                    break
        if kind == "rolling":
            deadline = "Rolling"
        elif kind == "date" and is_future_iso(iso):
            deadline = iso
        else:
            continue

        # 2) Agency
        agency_raw = ""
        if a_col is not None and a_col < len(cells):
            agency_raw = cells[a_col]
            if not is_agency_like(agency_raw):
                agency_raw = ""
        if not agency_raw:
            for c in cells:
                if c and is_agency_like(c):
                    agency_raw = c
                    break

        # 3) Scheme title (reject bad link text like "View Official Call and Eligibility (PDF)")
        scheme_raw = ""
        if s_col is not None and s_col < len(cells):
            scheme_raw = cells[s_col]

        scheme = clean_scheme_title(scheme_raw)

        if not scheme or BAD_TITLE_RE.search(scheme):
            candidates = []
            for idx, c in enumerate(cells):
                if idx in {a_col, d_col, l_col}:
                    continue
                if not c or len(c) < 10:
                    continue
                if BAD_TITLE_RE.search(c):
                    continue
                if parse_deadline(c)[0]:
                    continue
                if is_agency_like(c) and len(c) < 85:
                    continue
                cleaned = clean_scheme_title(c)
                if cleaned and not BAD_TITLE_RE.search(cleaned):
                    candidates.append((len(cleaned), cleaned))
            if candidates:
                candidates.sort(reverse=True)
                scheme = candidates[0][1]

        if not scheme or BAD_TITLE_RE.search(scheme):
            continue

        # 4) Link
        link = ""
        if l_col is not None and l_col < len(row):
            urls = row[l_col].get("urls") or []
            if urls:
                link = urls[0]
        if not link:
            for cobj in row:
                urls = cobj.get("urls") or []
                if urls:
                    link = urls[0]
                    break
        if not link:
            urls = extract_urls(joined)
            if urls:
                link = urls[0]

        agency = normalize_agency(agency_raw, scheme, link)

        out.append({
            "Scheme": scheme,
            "Agency": agency or "—",
            "Deadline": deadline,
            "Link": link,
        })

    print(f"BIT Mesra active/rolling calls: {len(out)}")
    return out


async def fetch_bitmesra_playwright():
    if async_playwright is None:
        return []
    try:
        async with async_playwright() as p:
            browser = await p.chromium.launch(args=["--no-sandbox", "--disable-dev-shm-usage"])
            page = await browser.new_page(user_agent=UA["User-Agent"])
            await page.goto(BITMESRA_URL, wait_until="networkidle", timeout=90000)
            await page.wait_for_timeout(4000)

            tables = await page.evaluate("""
                () => {
                  function urlsFrom(td) {
                    const urls = new Set();
                    td.querySelectorAll('a[href]').forEach(a => {
                      let h = (a.getAttribute('href') || '').trim();
                      if (h && !h.startsWith('javascript:') && !h.startsWith('#')) {
                        if (h.startsWith('/')) h = 'https://bitmesra.ac.in' + h;
                        urls.add(h);
                      }
                      const oc = a.getAttribute('onclic
