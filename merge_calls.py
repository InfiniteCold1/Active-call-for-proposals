import asyncio
import csv
import io
import json
import re
import urllib.request
from datetime import date, datetime
from urllib.parse import urljoin

from dateutil import parser as date_parser

try:
    from playwright.async_api import async_playwright
except Exception:
    async_playwright = None

DHARWAD_JSON = "https://opensheet.elk.sh/1t352KbG0gFpu_QK7BVjBrcwLy5Kthq4JmHRy_AtVHUM/Sheet1"
DHARWAD_CSV_1 = "https://docs.google.com/spreadsheets/d/1t352KbG0gFpu_QK7BVjBrcwLy5Kthq4JmHRy_AtVHUM/export?format=csv"
DHARWAD_CSV_2 = "https://docs.google.com/spreadsheets/d/1t352KbG0gFpu_QK7BVjBrcwLy5Kthq4JmHRy_AtVHUM/gviz/tq?tqx=out:csv"
BITMESRA_URL = "https://bitmesra.ac.in/Other-Department-Pages/content/1/202/698"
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

NON_FIXED_RE = re.compile(
    r"(rolling|throughout|year[- ]round|always open|ongoing|"
    r"continuous|not specified|open anytime|months? prior|phase[- ]?1|"
    r"no deadline|anytime)",
    re.I,
)

CLOSED_WORD_RE = re.compile(r"\b(expired|closed|inactive|link expired)\b", re.I)


def get(url, timeout=45):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read()
        # utf-8-sig removes BOM so CSV/JSON keys like "\ufeffScheme" become "Scheme"
        return raw.decode("utf-8-sig", errors="ignore")


def clean(s):
    return re.sub(r"\s+", " ", str(s or "")).strip()


def norm(s):
    return re.sub(r"[^a-z0-9]+", " ", clean(s).lower()).strip()


def normalize_title(title):
    t = norm(title)
    t = re.sub(r"^(call for proposals?|call for|invitation for|rfp|eoi)\s+", "", t)
    t = re.sub(r"\b(research\s+)?proposals?\b", " ", t)
    t = re.sub(r"\bcall\b", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def is_just_agency(text):
    low = clean(text).lower()
    if len(low) > 85:
        return False
    agency_words = [
        "anrf", "birac", "dst", "dbt", "icmr", "icssr", "drdo", "csir",
        "embo", "igstc", "nbhm", "brns", "meity", "mnre", "ministry",
        "department of", "council of", "foundation", "organization",
        "organisation", "snsf", "abdi", "adb", "cefipra", "ugc", "aicte",
    ]
    if any(low == w or low.startswith(w) for w in ["anrf", "birac", "dst", "dbt", "icmr", "icssr", "drdo", "csir", "embo", "igstc", "nbhm", "brns"]):
        return True
    if any(w in low for w in ["department of", "council of", "ministry of", "national science foundation", "asian development bank"]):
        return len(low) < 80
    return False


def normalize_agency(agency):
    s = clean(agency)
    low = s.lower()

    aliases = [
        ("swiss national science foundation", "DST-SNSF"),
        ("biotechnology industry research assistance council", "BIRAC"),
        ("indian council of medical research", "ICMR"),
        ("indian council of social science research", "ICSSR"),
        ("anusandhan national research foundation", "ANRF"),
        ("department of biotechnology", "DBT"),
        ("department of science & technology", "DST"),
        ("department of science and technology", "DST"),
        ("defence research and development organisation", "DRDO"),
        ("defence research and development organization", "DRDO"),
        ("european molecular biology organization", "EMBO"),
        ("european molecular biology organisation", "EMBO"),
        ("indo-german science and technology centre", "IGSTC"),
        ("ministry of steel", "Ministry of Steel"),
        ("igstc", "IGSTC"),
        ("embo", "EMBO"),
        ("nbhm", "NBHM"),
        ("brns", "BRNS"),
        ("anrf", "ANRF"),
        ("birac", "BIRAC"),
        ("icmr", "ICMR"),
        ("icssr", "ICSSR"),
        ("drdo", "DRDO"),
        ("dst", "DST"),
        ("dbt", "DBT"),
        ("csir", "CSIR"),
        ("meity", "MeitY"),
        ("mnre", "MNRE"),
    ]

    for key, value in aliases:
        if key in low:
            return value

    # Extract short code in parentheses, e.g. "Department of Science & Technology (DST)" -> "DST"
    m = re.search(r"\(([A-Z][A-Z0-9&./-]{1,10})\)", s)
    if m:
        return m.group(1)

    return s[:70] if s else "—"


def extract_urls(text):
    s = str(text or "")
    urls = re.findall(r"https?://[^\s<>)\]\"']+", s)
    urls = [u.rstrip(".,;)]") for u in urls]
    if urls:
        return urls
    # Markdown links
    md_links = re.findall(r"\[[^\]]*\]\(([^)\s]+)\)", s)
    if md_links:
        return md_links
    # Relative href="/..."
    rel_links = re.findall(r"href=[\"']([^\"']+)[\"']", s, flags=re.I)
    if rel_links:
        return rel_links
    return []


def extract_link(text, base=""):
    urls = extract_urls(text)
    for u in urls:
        if u.startswith("http"):
            return u
        if base and u.startswith("/"):
            return urljoin(base, u)
    return ""


def parse_date(raw):
    s = clean(raw)
    if not s:
        return None
    if NON_FIXED_RE.search(s):
        return None
    if CLOSED_WORD_RE.search(s):
        return None

    s = re.sub(
        r"^(deadline|last date|closing date|due date|closing|apply by)\s*[:\-]?\s*",
        "",
        s,
        flags=re.I,
    ).strip()

    s = re.sub(r"(\d{1,2})(st|nd|rd|th)\b", r"\1", s, flags=re.I)
    s = re.sub(r"(\d{1,2})-([A-Za-z]{3,9})-(\d{4})", r"\1 \2 \3", s)

    # Google Sheets Date(YYYY, M, D) — 0-based month
    m = re.search(r"Date\((\d{4}),(\d{1,2}),(\d{1,2})\)", s)
    if m:
        try:
            return date(int(m.group(1)), int(m.group(2)) + 1, int(m.group(3))).isoformat()
        except Exception:
            pass

    # ISO YYYY-MM-DD
    m = re.search(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})", s)
    if m:
        try:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3))).isoformat()
        except Exception:
            pass

    # DD-MM-YYYY / DD/MM/YYYY
    m = re.search(r"(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})", s)
    if m:
        d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if mo > 12:
            d, mo = mo, d
        try:
            return date(y, mo, d).isoformat()
        except Exception:
            pass

    # Fallback with dateutil
    for dayfirst in (True, False):
        try:
            dt = date_parser.parse(s, dayfirst=dayfirst, fuzzy=True).date()
            if 2025 <= dt.year <= 2040:
                return dt.isoformat()
        except Exception:
            pass

    return None


def is_future_active(iso):
    if not iso:
        return False
    try:
        return date.fromisoformat(iso) >= date.today()
    except Exception:
        return False


# ------------------- IIT DHARWAD -------------------

def parse_dharwad_rows(rows):
    out = []
    for r in rows:
        if not isinstance(r, dict):
            continue

        d = {}
        for k, v in r.items():
            key = clean(k).lower()
            d[key] = clean(v)

        scheme = d.get("scheme") or d.get("title") or d.get("name") or ""
        agency = normalize_agency(d.get("agnecy") or d.get("agency") or d.get("sponsor") or "")
        raw_dl = d.get("deadline") or d.get("last date") or ""
        link = extract_link(d.get("link") or d.get("url") or "")

        iso = parse_date(raw_dl)
        if scheme and iso and is_future_active(iso):
            out.append({
                "Scheme": scheme,
                "Agency": agency or "—",
                "Deadline": iso,
                "Link": link,
            })

    print(f"Dharwad active calls: {len(out)}")
    return out


def fetch_dharwad():
    # 1) opensheet JSON
    try:
        data = json.loads(get(DHARWAD_JSON))
        if isinstance(data, list) and data:
            return parse_dharwad_rows(data)
    except Exception as e:
        print("Dharwad JSON failed:", e)

    # 2) Google export CSV (first sheet)
    for csv_url in (DHARWAD_CSV_1, DHARWAD_CSV_2):
        try:
            text = get(csv_url)
            rows = list(csv.DictReader(io.StringIO(text)))
            if rows:
                return parse_dharwad_rows(rows)
        except Exception as e:
            print(f"Dharwad CSV failed ({csv_url}):", e)

    print("Dharwad active calls: 0")
    return []


# ------------------- BIT MESRA -------------------

def pick_scheme_from_row(cells, skip_indices):
    """
    Choose the most descriptive cell as the actual Scheme/Call title
    when the mapped scheme column is empty or is just an agency name.
    """
    candidates = []
    for i, c in enumerate(cells):
        if i in skip_indices:
            continue
        t = clean(c)
        if len(t) < 12:
            continue
        if parse_date(t):
            continue
        if is_just_agency(t):
            continue
        if re.fullmatch(r"[\d\s./-]+", t):
            continue
        if t.lower() in {"active", "expired", "click here", "view", "download", "apply", "link"}:
            continue
        candidates.append((len(t), t))

    if not candidates:
        return ""
    # Prefer longer descriptive titles (but ignore giant HTML blobs)
    candidates.sort(reverse=True)
    return candidates[0][1]


def parse_bitmesra_cells(rows):
    """
    rows: list of rows, each row is a list of dicts:
      { "text": "...", "urls": ["https://...", ...] }
    """
    if not rows or len(rows) < 2:
        return []

    # Find header row
    header_idx = 0
    for i, row in enumerate(rows[:8]):
        joined = " ".join(
            clean(c.get("text", "")).lower() for c in row
        )
        score = sum(
            1 for kw in [
                "scheme", "title", "agency", "deadline", "last date",
                "funding", "sponsor", "proposal", "call", "link", "notification"
            ] if kw in joined
        )
        if score >= 2:
            header_idx = i
            break

    headers = [clean(c.get("text", "")).lower() for c in rows[header_idx]]

    def find_col(keys, exclude_keys=()):
        for idx, h in enumerate(headers):
            if any(ex in h for ex in exclude_keys):
                continue
            if any(k in h for k in keys):
                return idx
        return None

    # Scheme column: must NOT be the agency column
    s_col = find_col(
        ["scheme", "title", "proposal", "call", "programme", "program", "subject", "topic"],
        exclude_keys=["agency", "sponsor", "funder", "department", "ministry", "organization", "organisation", "date", "deadline", "link", "url", "apply"],
    )

    # Agency column
    a_col = find_col(
        ["agency", "sponsor", "funder", "department", "ministry", "organization", "organisation"]
    )

    # Deadline column
    d_col = find_col(
        ["deadline", "last date", "closing", "due", "date"]
    )

    # Link column: broad keywords
    l_col = find_col(
        ["link", "apply", "url", "website", "details", "notification", "circular", "pdf", "document", "view", "download", "click", "form", "brochure", "advt", "advertisement"]
    )

    out = []

    for row in rows[header_idx + 1:]:
        cells = [clean(c.get("text", "")) for c in row]
        if len(cells) < 2 or not any(cells):
            continue

        joined_all = " ".join(cells)

        if CLOSED_WORD_RE.search(joined_all):
            continue

        scheme = cells[s_col] if s_col is not None and s_col < len(cells) else ""
        agency = cells[a_col] if a_col is not None and a_col < len(cells) else ""
        raw_dl = cells[d_col] if d_col is not None and d_col < len(cells) else ""

        # If Scheme is missing, equals Agency, or is just an agency name -> pick real title
        if (
            not scheme
            or norm(scheme) == norm(agency)
            or is_just_agency(scheme)
        ):
            skip = set()
            if a_col is not None:
                skip.add(a_col)
            if d_col is not None:
                skip.add(d_col)
            if l_col is not None:
                skip.add(l_col)
            real_title = pick_scheme_from_row(cells, skip)
            if real_title:
                scheme = real_title

        # If deadline missing from d_col, scan all cells
        iso = parse_date(raw_dl)
        if not iso:
            for t in cells:
                iso = parse_date(t)
                if iso:
                    break

        if not scheme or not iso or not is_future_active(iso):
            continue

        # Clean title
        scheme = re.sub(r"\s*(Active|Expired|Apply Now)\s*$", "", scheme, flags=re.I).strip(" -|.")
        if is_just_agency(scheme):
            continue

        # Extract link from mapped link column first, then any cell URLs
        link = ""
        if l_col is not None and l_col < len(row):
            urls = row[l_col].get("urls") or []
            if urls:
                link = urls[0]

        if not link:
            for cell_obj in row:
                urls = cell_obj.get("urls") or []
                if urls:
                    # skip generic homepage/nav links if a better one exists
                    for u in urls:
                        if u.startswith("http"):
                            link = u
                            break
                if link:
                    break

        if not link:
            link = extract_link(joined_all, BITMESRA_URL)

        # Fallback agency if empty
        if not agency:
            for t in cells:
                if t and t != scheme and len(t) <= 70 and not parse_date(t) and is_just_agency(t):
                    agency = t
                    break

        out.append({
            "Scheme": scheme,
            "Agency": normalize_agency(agency),
            "Deadline": iso,
            "Link": link,
        })

    print(f"BIT Mesra parsed active calls: {len(out)}")
    return out


async def fetch_bitmesra_playwright():
    if async_playwright is None:
        print("Playwright not installed")
        return []

    try:
        async with async_playwright() as p:
            browser = await p.chromium.launch(
                args=["--no-sandbox", "--disable-dev-shm-usage"]
            )
            context = await browser.new_context(
                ignore_https_errors=True,
                user_agent=UA["User-Agent"],
            )
            page = await context.new_page()
            await page.goto(BITMESRA_URL, wait_until="domcontentloaded", timeout=90000)
            await page.wait_for_timeout(5000)

            tables = await page.evaluate(
                """
                () => {
                  function urlsFromCell(td) {
                    const found = new Set();
                    // 1) <a href>
                    td.querySelectorAll('a[href]').forEach(a => {
                      const h = (a.getAttribute('href') || '').trim();
                      if (h) found.add(a.href || h);
                      const oc = a.getAttribute('onclick') || '';
                      (oc.match(/https?:\\/\\/[^\\s'"]+/g) || []).forEach(u => found.add(u));
                    });
                    // 2) any element with onclick / data-url / data-href
                    td.querySelectorAll('[onclick],[data-url],[data-href]').forEach(el => {
                      ['onclick','data-url','data-href'].forEach(attr => {
                        const v = el.getAttribute(attr) || '';
                        (v.match(/https?:\\/\\/[^\\s'"]+/g) || []).forEach(u => found.add(u));
                        const rel = v.match(/['"](\\/[^'"]+)['"]/);
                        if (rel) found.add(new URL(rel[1], location.origin).href);
                      });
                    });
                    // 3) raw URLs in innerHTML
                    const html = td.innerHTML || '';
                    (html.match(/https?:\\/\\/[^\\s<>"'()]+/g) || []).forEach(u => found.add(u));
                    return Array.from(found);
                  }

                  return Array.from(document.querySelectorAll('table')).map(t => {
                    return Array.from(t.querySelectorAll('tr')).map(tr => {
                      return Array.from(tr.querySelectorAll('th,td')).map(td => {
                        return {
                          text: (td.innerText || td.textContent || '').trim(),
                          urls: urlsFromCell(td)
                        };
                      });
                    });
                  });
                }
                """
            )
            await browser.close()

            all_calls = []
            for table in tables:
                all_calls.extend(parse_bitmesra_cells(table))

            if all_calls:
                return all_calls

            return []

    except Exception as e:
        print("Playwright failed:", e)
        return []


def fetch_bitmesra_jina():
    try:
        text = get(BITMESRA_JINA, timeout=60)
    except Exception as e:
        print("Jina fetch failed:", e)
        return []

    lines = text.splitlines()
    out = []

    # 1) Markdown tables
    i = 0
    while i < len(lines) - 1:
        if "|" in lines[i] and re.match(r"^\s*\|?\s*:?-{2,}", lines[i + 1]):
            def split_row(line):
                return [clean(c) for c in line.strip().strip("|").split("|")]

            header = [h.lower() for h in split_row(lines[i])]
            j = i + 2
            table_cells = []
            table_cells.append([{"text": h, "urls": []} for h in header])

            while j < len(lines) and "|" in lines[j] and lines[j].strip():
                if re.match(r"^\s*\|?\s*:?-{2,}", lines[j]):
                    j += 1
                    continue
                cells = split_row(lines[j])
                # also grab URLs from the next line if the row itself has none
                row_urls = extract_urls(lines[j])
                if not row_urls and j + 1 < len(lines):
                    row_urls = extract_urls(lines[j + 1])

                cell_objs = []
                for c in cells:
                    urls = extract_urls(c)
                    if not urls and row_urls:
                        urls = row_urls[:]
                    cell_objs.append({"text": c, "urls": urls})
                table_cells.append(cell_objs)
                j += 1

            if len(table_cells) >= 2:
                out.extend(parse_bitmesra_cells(table_cells))
            i = j
        else:
            i += 1

    # 2) Arrow-list fallback: ➡ 1 <Agency><DD-MM-YYYY><Title>...<link>
    if not out:
        blocks = re.split(r"➡\s*", text)[1:]
        for block in blocks:
            block = block.strip()
            if not block:
                continue
            if CLOSED_WORD_RE.search(block):
                continue

            m = re.match(
                r"(\d+)\s+(.+?)(\d{2}-\d{2}-\d{4}|\d{4}-\d{2}-\d{2}|Throughout the year)\s+(.+)",
                block,
                re.S | re.I,
            )
            if not m:
                continue

            agency = clean(m.group(2))
            raw_date = clean(m.group(3))
            rest = clean(m.group(4))

            iso = parse_date(raw_date)
            if not iso or not is_future_active(iso):
                continue

            link = extract_link(rest, BITMESRA_URL)
            title = re.sub(r"\[[^\]]*\]\([^)]+\)", "", rest)
            title = re.sub(r"https?://\S+", "", title)
            title = re.sub(r"\s*(Active|Expired|View Official|Apply Online)\s*", " ", title, flags=re.I)
            title = clean(title).strip(" -|.")

            if title and len(title) > 8:
                out.append({
                    "Scheme": title,
                    "Agency": normalize_agency(agency),
                    "Deadline": iso,
                    "Link": link,
                })

    print(f"BIT Mesra Jina active calls: {len(out)}")
    return out


async def fetch_bitmesra():
    rows = await fetch_bitmesra_playwright()
    if rows:
        return rows
    return fetch_bitmesra_jina()


# ------------------- MERGE & DEDUPE -------------------

def dedupe(records):
    by_key = {}
    for r in records:
        key = (normalize_title(r["Scheme"]), norm(r["Agency"]))
        if key not in by_key:
            by_key[key] = r
        else:
            old = by_key[key]
            if not old.get("Link") and r.get("Link"):
                by_key[key] = r
            elif r["Deadline"] < old["Deadline"]:
                by_key[key] = r

    result = []
    seen_links = set()
    for r in by_key.values():
        link_l = r.get("Link", "").lower()
        if link_l and len(link_l) > 30 and link_l in seen_links:
            continue
        result.append(r)
        if link_l and len(link_l) > 30:
            seen_links.add(link_l)

    result.sort(key=lambda x: (x["Deadline"], x["Scheme"].lower()))
    return result


async def main():
    dharwad = fetch_dharwad()
    bitmesra = await fetch_bitmesra()

    merged = dedupe(dharwad + bitmesra)

    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(merged, f, indent=2, ensure_ascii=False)

    print(f"Wrote {len(merged)} unique active calls to {OUT}")


if __name__ == "__main__":
    asyncio.run(main())
