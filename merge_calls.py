import asyncio
import json
import re
import urllib.request
from datetime import date, datetime

try:
    from playwright.async_api import async_playwright
except Exception:
    async_playwright = None

BITMESRA_URL = "https://bitmesra.ac.in/Other-Department-Pages/content/1/202/698"
BITMESRA_JINA = "https://r.jina.ai/" + BITMESRA_URL
OUT = "calls.json"

UA = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/120.0.0.0 Safari/537.36"
    )
}

EXPIRED_RE = re.compile(r"(link\s*expired|\bexpired\b|\bclosed\b|\binactive\b)", re.I)
ROLLING_RE = re.compile(
    r"(throughout\s+the\s+[Yy]ear|rolling\s+call|rolling|always\s+open|"
    r"open\s*/\s*rolling|available\s+anytime|not\s+specified|ongoing|"
    r"year[- ]round|no\s+deadline)",
    re.I,
)


def get(url, timeout=60):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8-sig", errors="ignore")


def clean(s):
    return re.sub(r"\s+", " ", str(s or "")).strip()


def norm(s):
    return re.sub(r"[^a-z0-9]+", " ", clean(s).lower()).strip()


def balance_brackets(s):
    """Keep balanced parentheses and close any unmatched '('."""
    out = []
    depth = 0
    for ch in s:
        if ch == "(":
            depth += 1
            out.append(ch)
        elif ch == ")":
            if depth > 0:
                depth -= 1
                out.append(ch)
            # drop stray unmatched ')'
        else:
            out.append(ch)
    if depth > 0:
        out.append(")" * depth)
    return "".join(out)


def parse_date(raw):
    s = clean(raw)
    if not s:
        return None, None
    low = s.lower()
    if low in {"–", "-", "—", "n/a", "na"}:
        return "rolling", None
    if ROLLING_RE.search(s):
        return "rolling", None
    if EXPIRED_RE.search(s):
        return None, None

    s2 = re.sub(
        r"^(deadline|last\s*date|closing\s*date|due\s*date|closing|apply\s*by)\s*[:\-]?\s*",
        "", s, flags=re.I
    ).strip()
    s2 = re.sub(r"(\d{1,2})(st|nd|rd|th)\b", r"\1", s2, flags=re.I)
    s2 = re.sub(r"(\d{1,2})-([A-Za-z]{3,9})-(\d{4})", r"\1 \2 \3", s2)

    m = re.search(r"Date\((\d{4}),\s*(\d{1,2}),\s*(\d{1,2})\)", s2)
    if m:
        try:
            return "date", date(int(m.group(1)), int(m.group(2)) + 1, int(m.group(3))).isoformat()
        except Exception:
            pass

    m = re.search(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})", s2)
    if m:
        try:
            return "date", date(int(m.group(1)), int(m.group(2)), int(m.group(3))).isoformat()
        except Exception:
            pass

    m = re.search(r"(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})", s2)
    if m:
        d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if mo > 12:
            d, mo = mo, d
        try:
            return "date", date(y, mo, d).isoformat()
        except Exception:
            pass

    for fmt in ("%d %b %Y", "%d %B %Y", "%b %d, %Y", "%B %d, %Y", "%b %d %Y", "%B %d %Y"):
        try:
            return "date", datetime.strptime(s2, fmt).date().isoformat()
        except Exception:
            pass

    return None, None


def is_future(iso):
    try:
        return date.fromisoformat(iso) >= date.today()
    except Exception:
        return False


def normalize_agency(raw, title="", link=""):
    s = clean(raw)
    low = s.lower()

    if ("icssr" in low or "social science" in low) and ("adbi" in low or "asian development bank" in low):
        return "ICSSR & ADBI"
    if ("icssr" in low or "social science" in low) and ("dfg" in low or "german research" in low):
        return "ICSSR-DFG"
    if ("dst" in low or "science" in low) and ("snsf" in low or "swiss" in low):
        return "DST-SNSF"
    if "birac" in low or "biotechnology industry research" in low:
        return "BIRAC"
    if "icmr" in low or "medical research" in low:
        return "ICMR"
    if "icssr" in low or "social science research" in low:
        return "ICSSR"
    if "anrf" in low or "anusandhan" in low:
        return "ANRF"
    if "igstc" in low or "indo-german science" in low:
        return "IGSTC"
    if "embo" in low or "molecular biology" in low:
        return "EMBO"
    if "drdo" in low or "dia-coes" in low:
        return "DRDO"
    if "nbhm" in low or "atomic energy" in low:
        return "NBHM"
    if "brns" in low or "nuclear" in low:
        return "BRNS"
    if "mospi" in low or "statistics" in low:
        return "MoSPI"
    if "ministry of steel" in low or "steel" in low:
        return "Ministry of Steel"
    if "bilink" in low or "industry linkage" in low:
        return "BILINK"
    if "neograf" in low:
        return "NeoGraf"
    if "dbt" in low or "department of biotechnology" in low:
        return "DBT"
    if "dst" in low or "department of science" in low:
        return "DST"
    if "csir" in low:
        return "CSIR"
    if "meity" in low:
        return "MeitY"
    if "mnre" in low or "renewable energy" in low:
        return "MNRE"

    m = re.search(r"\(([A-Z][A-Z0-9&./-]{1,12})\)", s)
    if m:
        return m.group(1)
    return s[:60] if s else "—"


def is_agency_like(text):
    t = clean(text)
    low = t.lower()
    if not t or len(low) > 180:
        return False
    if "call for" in low or "proposal" in low or "fellowship" in low:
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
        if len(low) <= 110:
            return True
    return False


def clean_title(raw):
    t = clean(raw)
    t = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", t)
    t = t.replace("**", "").replace("__", "").replace("`", "")

    # Remove status words only outside brackets
    t = re.sub(r"\s*(Active|Expired|Apply Now|View Official.*)$", "", t, flags=re.I)
    # Strip leading/trailing separators but NOT parentheses
    t = t.strip(" -|•>.")
    # Remove unmatched leading '(' if any
    t = t.lstrip("(").strip()

    # Trim description after period if followed by known sentence starters
    t = re.split(
        r"\.\s+(?=(Investigator|Follow-on|Applications|Subject|The\s|This\s|Covers|Research subject|Indian\s|Letter\s|Refer\s))",
        t, maxsplit=1, flags=re.I
    )[0].strip()

    t = re.split(r",\s+including\s+", t, maxsplit=1, flags=re.I)[0].strip()

    # Trim trailing dash + year/description safely outside brackets
    m = re.match(r"^(.+?\))\s*[–-]\s*\d{4}$", t)
    if m and len(m.group(1)) >= 20:
        t = m.group(1).strip()

    parts = re.split(r"\s+[–-]\s+", t, maxsplit=1)
    if len(parts) == 2 and len(parts[0]) >= 20:
        t = parts[0].strip()

    m = re.match(r"^(.+?)\s+[–-]\s+([a-z].*)$", t)
    if m and len(m.group(1)) >= 10:
        t = m.group(1).strip()

    t = re.sub(r"\s*(Active|Expired|View Official.*|Apply Now.*)$", "", t, flags=re.I)
    t = clean(t).strip(" -|•>.")
    t = balance_brackets(t)

    if len(t) > 140:
        cut = t[:137].rsplit(" ", 1)[0].rstrip(" -|•,.;:") + "…"
        t = balance_brackets(cut)
    return t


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
    return out


def parse_matrix(matrix):
    if not matrix or len(matrix) < 1:
        return []

    header_idx = -1
    headers = []
    for i, row in enumerate(matrix[:6]):
        texts = [clean(c.get("text", "")).lower() for c in row]
        joined = " ".join(texts)
        if sum(1 for k in ["scheme", "title", "agency", "deadline", "last date", "closing", "due", "link", "apply"] if k in joined) >= 2:
            header_idx = i
            headers = texts
            break

    def find_col(include, exclude=()):
        for j, h in enumerate(headers):
            if any(ex in h for ex in exclude):
                continue
            if any(k in h for k in include):
                return j
        return None

    s_col = find_col(
        ["scheme", "title", "proposal", "call", "programme", "program", "subject", "topic"],
        exclude=["agency", "sponsor", "funder", "department", "ministry", "organization", "organisation", "date", "deadline", "last", "closing", "link", "url", "apply"],
    )
    a_col = find_col(["agency", "sponsor", "funder", "department", "ministry", "organization", "organisation"])
    d_col = find_col(["last date", "deadline", "closing", "due", "date"])
    l_col = find_col(["link", "url", "apply", "details", "notification", "view", "download", "pdf", "document", "click", "form"])

    out = []
    start = header_idx + 1 if header_idx >= 0 else 0

    for row in matrix[start:]:
        cells = [clean(c.get("text", "")) for c in row]
        if not any(cells):
            continue
        joined = " ".join(cells)
        if EXPIRED_RE.search(joined):
            continue

        kind, iso = None, None
        date_idx = -1

        if d_col is not None and d_col < len(cells):
            kind, iso = parse_date(cells[d_col])
            if kind:
                date_idx = d_col

        if kind is None:
            for idx, c in enumerate(cells):
                kind, iso = parse_date(c)
                if kind:
                    date_idx = idx
                    break

        if kind == "rolling":
            deadline = "Rolling"
        elif kind == "date" and is_future(iso):
            deadline = iso
        else:
            continue

        title = ""
        if s_col is not None and s_col < len(cells):
            title = clean_title(cells[s_col])

        if not title or len(title) < 8:
            candidates = []
            for idx, c in enumerate(cells):
                if idx in {date_idx, a_col, l_col}:
                    continue
                if not c or len(c) < 8:
                    continue
                if parse_date(c)[0]:
                    continue
                if is_agency_like(c) and len(c) < 90:
                    continue
                low = c.lower()
                if low in {"active", "expired", "view", "download", "click here", "apply", "link", "details", "pdf", "apply now", "read more"}:
                    continue
                if re.fullmatch(r"https?://\S+", c):
                    continue
                candidates.append((len(c), c))
            if candidates:
                candidates.sort(reverse=True)
                title = clean_title(candidates[0][1])

        if not title or len(title) < 5:
            continue

        agency_raw = ""
        if a_col is not None and a_col < len(cells):
            agency_raw = cells[a_col]
        if not agency_raw or not is_agency_like(agency_raw):
            for c in cells:
                if c and c != title and is_agency_like(c):
                    agency_raw = c
                    break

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
            "Scheme": title,
            "Agency": normalize_agency(agency_raw, title, link),
            "Deadline": deadline,
            "Link": link,
        })

    return out


def parse_arrow_block(block):
    block = clean(block)
    if not block or EXPIRED_RE.search(block):
        return []

    m_date = re.search(r"\b(\d{2}-\d{2}-\d{4})\b", block)
    m_roll = re.search(
        r"(Throughout\s+the\s+[Yy]ear|Rolling\s+call|Rolling|Always\s+Open|"
        r"Open\s*/\s*Rolling|Available\s+Anytime|Not\s+specified)",
        block, re.I
    )

    pos_date = m_date.start() if m_date else 10**9
    pos_roll = m_roll.start() if m_roll else 10**9
    pos = min(pos_date, pos_roll)

    if pos == 10**9:
        if not re.search(r"\bActive\b", block, re.I):
            return []
        agency_raw = ""
        title_raw = block
        deadline = "Rolling"
    else:
        agency_raw = block[:pos].strip()
        title_raw = block[pos:].strip()
        if pos_roll < pos_date:
            deadline = "Rolling"
            title_raw = re.sub(
                r"^(Throughout\s+the\s+[Yy]ear|Rolling\s+call|Rolling|Always\s+Open|"
                r"Open\s*/\s*Rolling|Available\s+Anytime|Not\s+specified)\s*",
                "", title_raw, flags=re.I
            )
        else:
            kind, iso = parse_date(m_date.group(1))
            title_raw = re.sub(r"^\d{2}-\d{2}-\d{4}\s*", "", title_raw)
            if kind != "date" or not is_future(iso):
                return []
            deadline = iso

    title = clean_title(title_raw)
    if not title or len(title) < 5:
        return []

    links = extract_urls(block)
    link = links[0] if links else ""

    return [{
        "Scheme": title,
        "Agency": normalize_agency(agency_raw, title, link),
        "Deadline": deadline,
        "Link": link,
    }]


def parse_markdown_tables(text):
    lines = text.splitlines()
    out = []
    i = 0
    while i < len(lines) - 1:
        if "|" in lines[i] and re.match(r"^\s*\|?\s*:?-{2,}", lines[i + 1]):
            def split_row(line):
                raw_cells = line.strip().strip("|").split("|")
                objs = []
                for c in raw_cells:
                    urls = re.findall(r"\((https?://[^)\s]+)\)", c)
                    txt = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", c)
                    objs.append({"text": clean(txt), "urls": urls})
                return objs

            matrix = [split_row(lines[i])]
            j = i + 2
            while j < len(lines) and "|" in lines[j] and lines[j].strip():
                if re.match(r"^\s*\|?\s*:?-{2,}", lines[j]):
                    j += 1
                    continue
                matrix.append(split_row(lines[j]))
                j += 1

            out.extend(parse_matrix(matrix))
            i = j
        else:
            i += 1
    return out


def fetch_jina():
    text = get(BITMESRA_JINA, timeout=60)
    out = []

    blocks = re.split(r"➡\s*\d+\s*", text)[1:]
    for block in blocks:
        out.extend(parse_arrow_block(block))

    if not out:
        out.extend(parse_markdown_tables(text))

    print(f"Jina rows: {len(out)}")
    return out


async def fetch_playwright():
    if async_playwright is None:
        print("Playwright not available")
        return []

    try:
        async with async_playwright() as p:
            browser = await p.chromium.launch(
                args=["--no-sandbox", "--disable-dev-shm-usage"]
            )
            page = await browser.new_page(user_agent=UA["User-Agent"])
            await page.goto(BITMESRA_URL, wait_until="networkidle", timeout=90000)
            await page.wait_for_timeout(5000)

            tables = await page.evaluate("""
                () => Array.from(document.querySelectorAll('table')).map(t =>
                  Array.from(t.querySelectorAll('tr')).map(tr =>
                    Array.from(tr.querySelectorAll('th,td')).map(td => ({
                      text: (td.innerText || td.textContent || '').replace(/\\s+/g, ' ').trim(),
                      urls: Array.from(td.querySelectorAll('a[href]'))
                        .map(a => a.href)
                        .filter(h => h.startsWith('http'))
                    }))
                  )
                )
            """)

            await browser.close()

            out = []
            for table in tables:
                out.extend(parse_matrix(table))

            print(f"Playwright rows: {len(out)}")
            return out

    except Exception as e:
        print("Playwright failed:", e)
        return []


def dedupe(records):
    seen = set()
    result = []
    for r in records:
        key = norm(r["Scheme"])[:80] + "|" + norm(r["Agency"])
        if key in seen:
            continue
        seen.add(key)
        result.append(r)

    def sort_key(x):
        is_rolling = 1 if x["Deadline"] == "Rolling" else 0
        return (is_rolling, x["Deadline"] if not is_rolling else "", x["Scheme"].lower())

    result.sort(key=sort_key)
    return result


async def main():
    rows = []

    if async_playwright is not None:
        rows = await fetch_playwright()

    if not rows:
        try:
            rows = fetch_jina()
        except Exception as e:
            print("Jina failed:", e)

    if not rows:
        print("No rows fetched; keeping existing calls.json unchanged")
        return

    merged = dedupe(rows)

    if not merged:
        print("No valid active/rolling calls; keeping existing calls.json unchanged")
        return

    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(merged, f, indent=2, ensure_ascii=False)

    print(f"Wrote {len(merged)} calls to {OUT}")


if __name__ == "__main__":
    asyncio.run(main())
