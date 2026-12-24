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
DHARWAD_CSV = "https://docs.google.com/spreadsheets/d/1t352KbG0gFpu_QK7BVjBrcwLy5Kthq4JmHRy_AtVHUM/gviz/tq?tqx=out:csv&sheet=Sheet1"
BITMESRA_URL = "https://bitmesra.ac.in/Other-Department-Pages/content/1/202/698"
BITMESRA_BASE = "https://bitmesra.ac.in"
OUT = "calls.json"

UA = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
}

ROLLING_RE = re.compile(
    r"(rolling|throughout|year[- ]round|always open|ongoing|continuous|not specified|open anytime|months? prior|phase[- ]?1|no deadline|anytime)",
    re.I,
)
CLOSED_RE = re.compile(r"\b(expired|closed|inactive|link expired)\b", re.I)

AGENCIES = [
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
    ("asian development bank institute", "ADBI"),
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


def get(url, timeout=45):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8-sig", errors="ignore")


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


def normalize_agency(agency):
    s = clean(agency)
    low = s.lower()
    for key, val in AGENCIES:
        if key in low:
            return val
    m = re.search(r"\(([A-Z][A-Z0-9&./-]{1,10})\)", s)
    if m:
        return m.group(1)
    return s[:70] if s else "—"


def is_agency_like(text):
    t = clean(text)
    low = t.lower()
    if not t or len(low) > 95:
        return False
    if any(low == k or low.startswith(k + " ") for k, _ in AGENCIES if len(k) <= 8):
        return True
    if any(w in low for w in ["department of", "council of", "ministry of", "national science foundation", "asian development bank"]):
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


def parse_date(raw):
    s = clean(raw)
    if not s or ROLLING_RE.search(s) or CLOSED_RE.search(s):
        return None

    s = re.sub(r"^(deadline|last date|closing date|due date|closing|apply by)\s*[:\-]?\s*", "", s, flags=re.I).strip()
    s = re.sub(r"(\d{1,2})(st|nd|rd|th)\b", r"\1", s, flags=re.I)
    s = re.sub(r"(\d{1,2})-([A-Za-z]{3,9})-(\d{4})", r"\1 \2 \3", s)

    # Google Sheets Date(YYYY,M,D) - month is 0-based
    m = re.search(r"Date\((\d{4}),(\d{1,2}),(\d{1,2})\)", s)
    if m:
        try:
            return date(int(m.group(1)), int(m.group(2)) + 1, int(m.group(3))).isoformat()
        except Exception:
            pass

    # YYYY-MM-DD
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

    for dayfirst in (True, False):
        try:
            dt = date_parser.parse(s, dayfirst=dayfirst, fuzzy=True).date()
            if 2025 <= dt.year <= 2040:
                return dt.isoformat()
        except Exception:
            pass
    return None


def is_active(iso):
    try:
        return date.fromisoformat(iso) >= date.today()
    except Exception:
        return False


# ---------------- IIT Dharwad ----------------

def fetch_dharwad():
    rows = []
    try:
        data = json.loads(get(DHARWAD_JSON))
        if isinstance(data, list) and data:
            rows = data
    except Exception as e:
        print("Dharwad JSON failed:", e)

    if not rows:
        try:
            rows = list(csv.DictReader(io.StringIO(get(DHARWAD_CSV))))
        except Exception as e:
            print("Dharwad CSV failed:", e)

    out = []
    for r in rows:
        if not isinstance(r, dict):
            continue
        d = {clean(k).lower(): clean(v) for k, v in r.items()}
        scheme = d.get("scheme") or d.get("title") or ""
        agency = normalize_agency(d.get("agnecy") or d.get("agency") or "")
        iso = parse_date(d.get("deadline") or "")
        urls = extract_urls(d.get("link") or d.get("url") or "")
        link = urls[0] if urls else ""
        if scheme and iso and is_active(iso):
            out.append({"Scheme": scheme, "Agency": agency, "Deadline": iso, "Link": link})

    print(f"Dharwad active: {len(out)}")
    return out


# ---------------- BIT Mesra ----------------

def parse_bitmesra_table(rows):
    """
    rows = list of list of dicts: {"text": str, "urls": [str]}
    """
    if len(rows) < 2:
        return []

    # find header row
    header_idx = 0
    for i, row in enumerate(rows[:6]):
        joined = " ".join(clean(c.get("text", "")).lower() for c in row)
        if sum(1 for kw in ["agency", "deadline", "date", "scheme", "title", "link", "call", "proposal"] if kw in joined) >= 2:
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
        ["scheme", "title", "proposal", "call", "research", "programme", "program", "subject", "topic"],
        exclude=["agency", "sponsor", "funder", "department", "ministry", "organization", "organisation", "date", "deadline", "last", "closing", "link", "url", "apply"]
    )
    l_col = find_col(["link", "url", "apply", "details", "notification", "view", "download", "pdf", "document", "click", "form"])

    out = []
    for row in rows[header_idx + 1:]:
        cells = [clean(c.get("text", "")) for c in row]
        if not any(cells):
            continue
        joined = " ".join(cells)
        if CLOSED_RE.search(joined):
            continue

        # Deadline
        iso = None
        if d_col is not None and d_col < len(cells):
            iso = parse_date(cells[d_col])
        if not iso:
            for c in cells:
                iso = parse_date(c)
                if iso:
                    break
        if not iso or not is_active(iso):
            continue

        # Agency
        agency = cells[a_col] if a_col is not None and a_col < len(cells) else ""
        if not agency or not is_agency_like(agency):
            for c in cells:
                if c and c != cells[d_col if d_col is not None and d_col < len(cells) else -1]:
                    if is_agency_like(c):
                        agency = c
                        break

        # Scheme (must NOT be just agency)
        scheme = cells[s_col] if s_col is not None and s_col < len(cells) else ""
        if not scheme or is_agency_like(scheme) or norm(scheme) == norm(agency):
            candidates = []
            skip = {a_col, d_col, l_col}
            for idx, c in enumerate(cells):
                if idx in skip:
                    continue
                if not c or len(c) < 15:
                    continue
                if parse_date(c) or is_agency_like(c):
                    continue
                if c.lower() in {"active", "expired", "view", "download", "click here", "apply", "link"}:
                    continue
                candidates.append((len(c), c))
            if candidates:
                candidates.sort(reverse=True)
                scheme = candidates[0][1]

        if not scheme or is_agency_like(scheme):
            continue

        scheme = re.sub(r"\s*(Active|Expired|Apply Now)\s*$", "", scheme, flags=re.I).strip(" -|.")

        # Link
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

        out.append({
            "Scheme": scheme,
            "Agency": normalize_agency(agency) if agency else "—",
            "Deadline": iso,
            "Link": link,
        })

    print(f"BIT Mesra active: {len(out)}")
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
                      const oc = a.getAttribute('onclick') || '';
                      (oc.match(/https?:\\/\\/[^\\s'"]+/g) || []).forEach(u => urls.add(u));
                    });
                    td.querySelectorAll('[onclick]').forEach(el => {
                      const oc = el.getAttribute('onclick') || '';
                      (oc.match(/https?:\\/\\/[^\\s'"]+/g) || []).forEach(u => urls.add(u));
                      const m = oc.match(/window\\.open\\(['"]([^'"]+)['"]/);
                      if (m) {
                        let h = m[1];
                        if (h.startsWith('/')) h = 'https://bitmesra.ac.in' + h;
                        urls.add(h);
                      }
                    });
                    const html = td.innerHTML || '';
                    (html.match(/href=["']([^"']+)["']/gi) || []).forEach(s => {
                      let h = s.replace(/^href=["']|["']$/gi, '').trim();
                      if (h && !h.startsWith('javascript:') && !h.startsWith('#')) {
                        if (h.startsWith('/')) h = 'https://bitmesra.ac.in' + h;
                        urls.add(h);
                      }
                    });
                    return Array.from(urls).filter(u => u.startsWith('http'));
                  }
                  return Array.from(document.querySelectorAll('table')).map(t =>
                    Array.from(t.querySelectorAll('tr')).map(tr =>
                      Array.from(tr.querySelectorAll('th,td')).map(td => ({
                        text: (td.innerText || td.textContent || '').replace(/\\s+/g, ' ').trim(),
                        urls: urlsFrom(td)
                      }))
                    )
                  );
                }
            """)
            await browser.close()

            all_calls = []
            for t in tables:
                all_calls.extend(parse_bitmesra_table(t))
            if all_calls:
                return all_calls
    except Exception as e:
        print("Playwright BIT Mesra failed:", e)
    return []


def fetch_bitmesra_jina():
    try:
        text = get("https://r.jina.ai/" + BITMESRA_URL, timeout=60)
    except Exception as e:
        print("Jina failed:", e)
        return []

    lines = text.splitlines()
    out = []

    # Markdown tables
    i = 0
    while i < len(lines) - 1:
        if "|" in lines[i] and re.match(r"^\s*\|?\s*:?-{2,}", lines[i + 1]):
            def split_row(line):
                return [clean(c) for c in line.strip().strip("|").split("|")]

            header = split_row(lines[i])
            rows_cells = [[{"text": h, "urls": extract_urls(h)} for h in header]]
            j = i + 2
            while j < len(lines) and "|" in lines[j] and lines[j].strip():
                if re.match(r"^\s*\|?\s*:?-{2,}", lines[j]):
                    j += 1
                    continue
                cells = split_row(lines[j])
                row_urls = extract_urls(lines[j])
                if not row_urls and j + 1 < len(lines):
                    row_urls = extract_urls(lines[j + 1])
                row_objs = []
                for c in cells:
                    u = extract_urls(c) or row_urls
                    row_objs.append({"text": c, "urls": u})
                rows_cells.append(row_objs)
                j += 1

            if len(rows_cells) >= 2:
                out.extend(parse_bitmesra_table(rows_cells))
            i = j
        else:
            i += 1

    print(f"BIT Mesra Jina active: {len(out)}")
    return out


async def fetch_bitmesra():
    rows = await fetch_bitmesra_playwright()
    if rows:
        return rows
    return fetch_bitmesra_jina()


# ---------------- Merge ----------------

def dedupe(records):
    by_key = {}
    for r in records:
        key = (normalize_title(r["Scheme"]), norm(r["Agency"]))
        if key not in by_key:
            by_key[key] = r
        else:
            old = by_key[key]
            if not old["Link"] and r["Link"]:
                by_key[key] = r
            elif r["Deadline"] < old["Deadline"]:
                by_key[key] = r

    result = []
    seen_links = set()
    for r in by_key.values():
        lk = r["Link"].lower()
        if lk and len(lk) > 30 and lk in seen_links:
            continue
        result.append(r)
        if lk and len(lk) > 30:
            seen_links.add(lk)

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
