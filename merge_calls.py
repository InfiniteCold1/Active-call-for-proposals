#!/usr/bin/env python3
import asyncio
import csv
import io
import json
import re
import unicodedata
from datetime import date
from urllib.parse import urlparse, urljoin

import httpx
from bs4 import BeautifulSoup
from dateutil import parser as date_parser

# Playwright is imported lazily so fallback works even if browser install fails
try:
    from playwright.async_api import async_playwright
except Exception:
    async_playwright = None

DHARWAD_SHEET_JSON = (
    "https://opensheet.elk.sh/"
    "1t352KbG0gFpu_QK7BVjBrcwLy5Kthq4JmHRy_AtVHUM/Sheet1"
)
DHARWAD_SHEET_CSV = (
    "https://docs.google.com/spreadsheets/d/"
    "1t352KbG0gFpu_QK7BVjBrcwLy5Kthq4JmHRy_AtVHUM/"
    "gviz/tq?tqx=out:csv&sheet=Sheet1"
)
BITMESRA_URL = (
    "https://bitmesra.ac.in/"
    "Other-Department-Pages/content/1/202/698"
)
BITMESRA_JINA = "https://r.jina.ai/" + BITMESRA_URL
OUT = "calls.json"

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/120.0.0.0 Safari/537.36"
)

ROLLING_RE = re.compile(
    r"(rolling|throughout the year|always open|available anytime|"
    r"open throughout|year[- ]round|open / rolling|ongoing)",
    re.I,
)
CLOSED_RE = re.compile(r"(expired|closed|inactive|link expired)", re.I)
ACTIVE_RE = re.compile(r"(active|open|accepting)", re.I)

AGENCY_MAP = sorted(
    [
        (
            "department of science & technology (dst) and swiss national science foundation (snsf)",
            "DST-SNSF",
        ),
        (
            "department of science and technology (dst) and swiss national science foundation (snsf)",
            "DST-SNSF",
        ),
        (
            "department of science & technology (dst) – swiss national science foundation",
            "DST-SNSF",
        ),
        ("swiss national science foundation", "SNSF"),
        ("european molecular biology organization", "EMBO"),
        ("european molecular biology organisation", "EMBO"),
        ("biotechnology industry research assistance council", "BIRAC"),
        ("indian council of medical research", "ICMR"),
        ("indian council of social science research", "ICSSR"),
        ("anusandhan national research foundation", "ANRF"),
        ("department of biotechnology", "DBT"),
        ("department of science & technology", "DST"),
        ("department of science and technology", "DST"),
        ("defence research and development organisation", "DRDO"),
        ("defence research and development organization", "DRDO"),
        ("ministry of statistics and programme implementation", "MoSPI"),
        ("ministry of steel", "Ministry of Steel"),
        ("ministry of new and renewable energy", "MNRE"),
        ("indo-french centre for the promotion of advanced research", "CEFIPRA"),
        ("igstc", "IGSTC"),
        ("embo", "EMBO"),
        ("icmr", "ICMR"),
        ("icssr", "ICSSR"),
        ("anrf", "ANRF"),
        ("birac", "BIRAC"),
        ("drdo", "DRDO"),
        ("dst", "DST"),
        ("dbt", "DBT"),
        ("csir", "CSIR"),
        ("meity", "MeitY"),
        ("mnre", "MNRE"),
    ],
    key=lambda x: -len(x[0]),
)


def clean_text(value):
    if value is None:
        return ""
    s = str(value).replace("\u00a0", " ")
    s = re.sub(r"\s+", " ", s)
    return s.strip()


def short_agency(name):
    s = clean_text(name)
    low = s.lower()

    for key, value in AGENCY_MAP:
        if key in low:
            return value

    match = re.search(r"\(([A-Z][A-Z0-9&./-]{2,12})\)", s)
    if match:
        return match.group(1)

    if low.startswith("dst"):
        return "DST"
    if low.startswith("dbt"):
        return "DBT"
    if low.startswith("icmr"):
        return "ICMR"
    if low.startswith("anrf"):
        return "ANRF"
    if low.startswith("birac"):
        return "BIRAC"

    return s[:80]


def parse_deadline(raw):
    s = clean_text(raw)
    if not s:
        return None, ""

    if ROLLING_RE.search(s):
        return None, s

    s2 = re.sub(
        r"^(link\s*)?(expired|active)\s*",
        "",
        s,
        flags=re.I,
    ).strip()

    patterns = [
        (r"(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})", False),
        (r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})", True),
        (r"(\d{1,2})(?:st|nd|rd|th)?\s+([A-Za-z]{3,9}),?\s+(\d{4})", False),
        (r"([A-Za-z]{3,9})\s+(\d{1,2}),?\s+(\d{4})", False),
    ]

    for pattern, yearfirst in patterns:
        match = re.search(pattern, s2)
        if not match:
            continue

        text = match.group(0)
        text = re.sub(r"(\d{1,2})(st|nd|rd|th)", r"\1", text)

        try:
            dt = date_parser.parse(
                text,
                dayfirst=not yearfirst,
                yearfirst=yearfirst,
                fuzzy=False,
            ).date()
            return dt.isoformat(), s
        except Exception:
            continue

    return None, s


def is_active(deadline_iso, raw_deadline, status_text, source):
    status = clean_text(status_text).lower()

    if CLOSED_RE.search(status):
        return False

    if deadline_iso:
        try:
            return date.fromisoformat(deadline_iso) >= date.today()
        except Exception:
            pass

    if ROLLING_RE.search(raw_deadline or ""):
        return True

    if ACTIVE_RE.search(status):
        return True

    if source == "bitmesra" and not clean_text(raw_deadline):
        return False

    if source == "iitdh" and clean_text(raw_deadline):
        return True

    # Keep rows with unparseable custom deadline text unless marked expired
    if source == "bitmesra" and clean_text(raw_deadline):
        return True

    return False


def normalize_link(link, base=""):
    s = clean_text(link)
    if not s:
        return ""

    match = re.search(r"https?://[^\s<>\"']+", s)
    if match:
        s = match.group(0)
    elif base:
        try:
            s = urljoin(base, s)
        except Exception:
            return ""

    s = s.rstrip(".,);]")
    return s if s.startswith("http") else ""


def url_key(link):
    link = normalize_link(link)
    if not link:
        return ""
    try:
        parsed = urlparse(link)
    except Exception:
        return ""

    path = parsed.path.lower().rstrip("/")
    query = parsed.query.lower()

    if path in ("", "/") and not query:
        return ""
    if len(path) < 12 and not query:
        return ""
    if path.endswith("/cfp.php") and not query:
        return ""

    return parsed.netloc.lower() + path + ("?" + query if query else "")


def make_record(scheme, agency, deadline_raw, link, status_text, source, base=""):
    scheme = clean_text(scheme)
    if not scheme:
        return None

    if scheme.lower() in {"scheme", "title", "programme", "program", "name"}:
        return None

    deadline_iso, deadline_text = parse_deadline(deadline_raw)

    if not is_active(deadline_iso, deadline_raw, status_text, source):
        return None

    if deadline_iso:
        deadline_value = deadline_iso
    elif ROLLING_RE.search(clean_text(deadline_raw)):
        deadline_value = "Rolling"
    else:
        deadline_value = deadline_text or "Not specified"

    return {
        "Scheme": scheme,
        "Agency": short_agency(agency) or "—",
        "Deadline": deadline_value,
        "Link": normalize_link(link, base),
    }


def normalize_title(title):
    s = unicodedata.normalize("NFKD", clean_text(title))
    s = s.encode("ascii", "ignore").decode()
    s = s.lower()
    s = re.sub(r"^call for proposals?\s+", "", s)
    s = re.sub(r"^invitation for\s+", "", s)
    s = re.sub(r"^call for\s+", "", s)
    s = re.sub(r"\bresearch proposals?\b", " ", s)
    s = re.sub(r"\bproposals?\b", " ", s)
    s = re.sub(r"[^a-z0-9]+", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def is_iso_date(value):
    return bool(re.match(r"^\d{4}-\d{2}-\d{2}$", clean_text(value)))


def date_sort_key(rec):
    value = clean_text(rec.get("Deadline"))
    if is_iso_date(value):
        return (0, value)
    if value.lower() == "rolling":
        return (1, "")
    return (2, value.lower())


def better_record(existing, new):
    a = date_sort_key(existing)
    b = date_sort_key(new)

    if a != b:
        return existing if a < b else new

    if bool(existing.get("Link")) != bool(new.get("Link")):
        return existing if existing.get("Link") else new

    return existing


def dedupe(records):
    by_key = {}

    for rec in records:
        key = (normalize_title(rec["Scheme"]), rec["Agency"].lower())

        if key in by_key:
            by_key[key] = better_record(by_key[key], rec)
        else:
            by_key[key] = rec

    result = []
    seen_links = set()

    for rec in by_key.values():
        link_key = url_key(rec.get("Link"))

        if link_key and link_key in seen_links:
            continue

        result.append(rec)

        if link_key:
            seen_links.add(link_key)

    result.sort(key=date_sort_key)
    return result


def fetch_dharwad():
    headers = {"User-Agent": UA}
    rows = []

    try:
        response = httpx.get(
            DHARWAD_SHEET_JSON,
            headers=headers,
            timeout=30,
            follow_redirects=True,
        )
        response.raise_for_status()
        rows = response.json()
    except Exception as exc:
        print(f"iitdh opensheet failed: {exc} — trying CSV fallback")

    if not rows:
        try:
            response = httpx.get(
                DHARWAD_SHEET_CSV,
                headers=headers,
                timeout=30,
                follow_redirects=True,
            )
            response.raise_for_status()
            reader = csv.DictReader(io.StringIO(response.text))
            rows = list(reader)
        except Exception as exc:
            print(f"iitdh CSV fallback failed: {exc}")
            rows = []

    out = []

    for row in rows:
        if not isinstance(row, dict):
            continue

        norm = {(k or "").strip().lower(): (v or "") for k, v in row.items()}

        rec = make_record(
            scheme=norm.get("scheme") or norm.get("title") or "",
            agency=norm.get("agnecy") or norm.get("agency") or "",
            deadline_raw=norm.get("deadline") or "",
            link=norm.get("link") or norm.get("url") or "",
            status_text="",
            source="iitdh",
        )

        if rec:
            out.append(rec)

    print(f"iitdh: {len(out)} active/rolling rows")
    return out


def extract_tables_js():
    return """
    () => {
      return Array.from(document.querySelectorAll('table')).map(table => {
        return Array.from(table.querySelectorAll('tr')).map(tr => {
          return Array.from(tr.querySelectorAll('th,td')).map(td => {
            const links = Array.from(td.querySelectorAll('a[href]')).map(a => ({
              href: a.href,
              text: (a.innerText || a.textContent || '').trim()
            }));
            return {
              text: (td.innerText || td.textContent || '').trim(),
              links: links
            };
          });
        });
      });
    }
    """


def pick_best_table(tables):
    best = None
    best_score = -1

    for table in tables:
        if not table or len(table) < 2:
            continue

        header_idx = 0
        best_header_score = -1

        for i, row in enumerate(table[:6]):
            text = " ".join(
                clean_text(cell.get("text", "")).lower()
                for cell in row
            )
            score = sum(
                1
                for keyword in [
                    "scheme",
                    "agency",
                    "deadline",
                    "link",
                    "status",
                    "funding",
                    "last date",
                ]
                if keyword in text
            )

            if score > best_header_score:
                best_header_score = score
                header_idx = i

        if best_header_score <= 0:
            continue

        score = len(table) + best_header_score * 25

        if score > best_score:
            best_score = score
            best = (table, header_idx)

    if best is None:
        candidates = [t for t in tables if len(t) > 2]
        if candidates:
            best = (max(candidates, key=len), 0)

    return best


def choose_link(row, link_col, base=""):
    links = []

    if link_col is not None and link_col < len(row):
        links.extend(row[link_col].get("links", []))

    for cell in row:
        links.extend(cell.get("links", []))

    if not links:
        return ""

    for link in links:
        text = clean_text(link.get("text")).lower()
        if "apply" in text or "application" in text:
            return link.get("href", "")

    return links[0].get("href", "")


def parse_bitmesra_table(table, header_idx):
    header_row = table[header_idx]
    headers = [
        clean_text(cell.get("text", "")).lower()
        for cell in header_row
    ]

    def find_column(keys):
        for i, header in enumerate(headers):
            if any(key in header for key in keys):
                return i
        return None

    scheme_col = find_column(["scheme", "title", "programme", "program", "name"])
    agency_col = find_column([
        "agency",
        "funding agency",
        "organisation",
        "organization",
        "sponsor",
        "department",
        "ministry",
        "funder",
    ])
    deadline_col = find_column(["deadline", "last date", "closing", "due"])
    link_col = find_column(["link", "apply", "details", "website", "url"])
    status_col = find_column(["status"])

    if scheme_col is None:
        scheme_col = 2 if len(headers) > 2 else 0
    if agency_col is None:
        agency_col = 0
    if deadline_col is None:
        deadline_col = 1
    if link_col is None:
        link_col = len(headers) - 1

    out = []

    for row in table[header_idx + 1:]:
        texts = [
            clean_text(cell.get("text", ""))
            for cell in row
        ]

        if len(texts) < 2 or not any(texts):
            continue

        scheme = texts[scheme_col] if scheme_col < len(texts) else ""
        agency = texts[agency_col] if agency_col < len(texts) else ""
        deadline = texts[deadline_col] if deadline_col < len(texts) else ""
        status = (
            texts[status_col]
            if status_col is not None and status_col < len(texts)
            else ""
        )

        if not scheme:
            candidates = [text for text in texts if text]
            scheme = max(candidates, key=len) if candidates else ""

        if not status:
            joined = " ".join(texts)
            if CLOSED_RE.search(joined):
                status = "Expired"
            elif ACTIVE_RE.search(joined):
                status = "Active"

        link = choose_link(row, link_col, base=BITMESRA_URL)

        rec = make_record(
            scheme=scheme,
            agency=agency,
            deadline_raw=deadline,
            link=link,
            status_text=status,
            source="bitmesra",
            base=BITMESRA_URL,
        )

        if rec:
            out.append(rec)

    print(f"bitmesra: {len(out)} active rows")
    return out


async def fetch_bitmesra_playwright():
    if async_playwright is None:
        print("playwright not available")
        return []

    try:
        async with async_playwright() as p:
            browser = await p.chromium.launch(
                args=["--no-sandbox", "--disable-dev-shm-usage"]
            )
            context = await browser.new_context(
                ignore_https_errors=True,
                user_agent=UA,
            )
            page = await context.new_page()

            await page.goto(
                BITMESRA_URL,
                wait_until="domcontentloaded",
                timeout=90000,
            )
            await page.wait_for_timeout(6000)

            tables = []

            for frame in page.frames:
                try:
                    frame_tables = await frame.evaluate(extract_tables_js())
                    if frame_tables:
                        tables.extend(frame_tables)
                except Exception:
                    pass

            await browser.close()

        if not tables:
            print("bitmesra playwright: no tables found")
            return []

        best = pick_best_table(tables)

        if not best:
            print("bitmesra playwright: no usable table found")
            return []

        table, header_idx = best
        return parse_bitmesra_table(table, header_idx)

    except Exception as exc:
        print(f"bitmesra playwright failed: {exc}")
        return []


def fetch_bitmesra_http():
    try:
        response = httpx.get(
            BITMESRA_URL,
            headers={"User-Agent": UA},
            timeout=30,
            follow_redirects=True,
            verify=False,
        )
        response.raise_for_status()
        soup = BeautifulSoup(response.text, "lxml")
        out = []

        for table in soup.find_all("table"):
            trs = table.find_all("tr")
            if len(trs) < 2:
                continue

            rows = []
            for tr in trs:
                cells = tr.find_all(["th", "td"])
                if not cells:
                    continue
                row = []
                for td in cells:
                    links = [
                        {"href": a.get("href", ""), "text": a.get_text(" ", strip=True)}
                        for a in td.find_all("a", href=True)
                    ]
                    row.append({
                        "text": td.get_text(" ", strip=True),
                        "links": links,
                    })
                rows.append(row)

            best = pick_best_table([rows])
            if best:
                parsed = parse_bitmesra_table(best[0], best[1])
                if parsed:
                    out.extend(parsed)

        if out:
            print(f"bitmesra http fallback: {len(out)} active rows")
            return out

    except Exception as exc:
        print(f"bitmesra http fallback failed: {exc}")

    return []


def fetch_bitmesra_jina():
    try:
        response = httpx.get(
            BITMESRA_JINA,
            headers={"User-Agent": UA},
            timeout=45,
            follow_redirects=True,
        )
        response.raise_for_status()
        lines = response.text.splitlines()
        tables = []
        i = 0

        while i < len(lines):
            if "|" in lines[i] and i + 1 < len(lines) and re.match(r"^\s*\|?\s*:?-{2,}", lines[i + 1]):
                def split_row(line):
                    return [
                        c.strip()
                        for c in line.strip().strip("|").split("|")
                    ]

                headers = [re.sub(r"[*`]", "", h).strip() for h in split_row(lines[i])]
                j = i + 2
                rows = []
                while j < len(lines) and "|" in lines[j] and lines[j].strip():
                    if re.match(r"^\s*\|?\s*:?-{2,}", lines[j]):
                        j += 1
                        continue
                    cells = split_row(lines[j])
                    row = []
                    for cell in cells:
                        links = []
                        for m in re.finditer(r"\[([^\]]+)\]\(([^)]+)\)", cell):
                            links.append({"text": m.group(1), "href": m.group(2)})
                        raw_url = re.search(r"https?://[^\s)]+", cell)
                        if raw_url and not links:
                            links.append({"text": raw_url.group(0), "href": raw_url.group(0)})
                        text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", cell)
                        text = text.replace("**", "").replace("`", "").strip()
                        row.append({"text": text, "links": links})
                    if row:
       
