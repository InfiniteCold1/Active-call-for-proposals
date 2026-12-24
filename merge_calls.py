import csv, io, json, re, urllib.request
from datetime import date, datetime
from playwright.async_api import async_playwright

# 数据源
DHARWAD_JSON = "https://opensheet.elk.sh/1t352KbG0gFpu_QK7BVjBrcwLy5Kthq4JmHRy_AtVHUM/Sheet1?raw=true"
BITMESRA_URL = "https://bitmesra.ac.in/Other-Department-Pages/content/1/202/698"
OUT = "calls.json"

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}

ROLLING_RE = re.compile(r"(rolling|throughout|year[- ]round|always open|ongoing|continuous|not specified|open anytime)", re.I)

def clean(s):
    return re.sub(r"\s+", " ", str(s or "")).strip()

def norm(s):
    return re.sub(r"[^a-z0-9]+", " ", clean(s).lower()).strip()

def normalize_title(title):
    t = norm(title)
    t = re.sub(r"^(call for proposals? |call for |invitation for )", "", t)
    t = re.sub(r"\b(research )?proposals?\b", "", t)
    return re.sub(r"\s+", " ", t).strip()

def extract_link(text):
    m = re.search(r"https?://[^\s<>)\]\"']+", str(text or ""))
    return m.group(0).rstrip(".,;)]") if m else ""

def parse_date(raw):
    s = clean(raw)
    if not s or ROLLING_RE.search(s):
        return None
    s2 = re.sub(r"^(deadline|last date|closing date|due date)\s*[:\-]?\s*", "", s, flags=re.I).strip()

    # Google Sheets Date(YYYY, M, D) - month is 0-based
    m = re.search(r"Date\((\d{4}),(\d{1,2}),(\d{1,2})\)", s2)
    if m:
        try: return date(int(m.group(1)), int(m.group(2)) + 1, int(m.group(3))).isoformat()
        except Exception: pass
    # YYYY-MM-DD or YYYY/MM/DD
    m = re.search(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})", s2)
    if m:
        try: return date(int(m.group(1)), int(m.group(2)), int(m.group(3))).isoformat()
        except Exception: pass
    # DD-MM-YYYY or DD/MM/YYYY
    m = re.search(r"(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})", s2)
    if m:
        d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if mo > 12: d, mo = mo, d
        try: return date(y, mo, d).isoformat()
        except Exception: pass
    # 30 Dec 2026 / 30th December 2026
    m = re.search(r"(\d{1,2})(?:st|nd|rd|th)?\s+([A-Za-z]{3,9}),?\s+(\d{4})", s2)
    if m:
        for fmt in ("%d %b %Y", "%d %B %Y"):
            try: return datetime.strptime(f"{m.group(1)} {m.group(2)} {m.group(3)}", fmt).date().isoformat()
            except Exception: pass
    return None

def is_active(iso):
    if not iso: return False
    try: return date.fromisoformat(iso) >= date.today()
    except Exception: return False

async def fetch_dharwad():
    # 尝试从 opensheet 直接获取 JSON
    try:
        req = urllib.request.Request(DHARWAD_JSON, headers=UA)
        with urllib.request.urlopen(req, timeout=30) as r:
            data = json.loads(r.read().decode('utf-8'))
            rows = data if isinstance(data, list) else []
            print(f"Dharwad JSON rows: {len(rows)}")
            return parse_dharwad_rows(rows)
    except Exception as e:
        print("Dharwad JSON failed:", e)
        return []

def parse_dharwad_rows(rows):
    out = []
    for r in rows:
        d = {str(k).strip().lower(): clean(v) for k, v in r.items()}
        scheme = d.get("scheme") or d.get("title") or ""
        agency = d.get("agnecy") or d.get("agency") or ""
        raw_dl = d.get("deadline") or ""
        link = extract_link(d.get("link") or d.get("url") or "")
        iso = parse_date(raw_dl)
        if scheme and iso and is_active(iso):
            out.append({"Scheme": scheme, "Agency": agency or "—", "Deadline": iso, "Link": link})
    print(f"Dharwad active: {len(out)}")
    return out

async def fetch_bitmesra_playwright():
    print("Fetching BIT Mesra with Playwright...")
    try:
        async with async_playwright() as p:
            browser = await p.chromium.launch(args=["--no-sandbox", "--disable-dev-shm-usage"])
            page = await browser.new_page(user_agent=UA["User-Agent"])
            await page.goto(BITMESRA_URL, wait_until="networkidle", timeout=60000)
            await page.wait_for_timeout(5000)

            # 提取表格行
            rows = await page.evaluate("""
                () => {
                    const table = document.querySelector('table');
                    if (!table) return [];
                    return Array.from(table.querySelectorAll('tr')).map(tr =>
                        Array.from(tr.querySelectorAll('th,td')).map(td => td.innerText.trim())
                    );
                }
            """)
            await browser.close()
            return parse_bitmesra_rows(rows)
    except Exception as e:
        print("Playwright failed:", e)
        return []

def parse_bitmesra_rows(rows):
    if not rows: return []
    headers = [h.lower() for h in rows[0]]
    out = []

    def find_col(keys):
        for i, h in enumerate(headers):
            if any(k in h for k in keys): return i
        return None

    s_col = find_col(["scheme", "title", "name", "programme", "program", "proposal"])
    a_col = find_col(["agency", "sponsor", "department", "ministry", "funder", "organisation", "organization"])
    d_col = find_col(["deadline", "last date", "closing", "due"])
    l_col = find_col(["link", "apply", "url", "website", "details"])

    for row in rows[1:]:
        if len(row) < 2: continue
        scheme = row[s_col] if s_col is not None and s_col < len(row) else ""
        agency = row[a_col] if a_col is not None and a_col < len(row) else ""
        raw_dl = row[d_col] if d_col is not None and d_col < len(row) else ""
        link_cell = row[l_col] if l_col is not None and l_col < len(row) else ""

        iso = parse_date(raw_dl)
        if scheme and iso and is_active(iso):
            out.append({"Scheme": scheme, "Agency": agency or "—", "Deadline": iso, "Link": extract_link(link_cell)})

    print(f"BIT Mesra active: {len(out)}")
    return out

async def main():
    dharwad_calls = await fetch_dharwad()
    bitmesra_calls = await fetch_bitmesra_playwright()
    all_calls = dharwad_calls + bitmesra_calls

    seen_keys, seen_links = set(), set()
    merged = []
    for r in all_calls:
        key = normalize_title(r["Scheme"]) + "|" + norm(r["Agency"])
        link = r.get("Link", "").lower()
        if key in seen_keys or (link and link in seen_links):
            continue
        seen_keys.add(key)
        if link: seen_links.add(link)
        merged.append(r)

    merged.sort(key=lambda x: (x["Deadline"], x["Scheme"].lower()))

    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(merged, f, indent=2, ensure_ascii=False)
    print(f"Wrote {len(merged)} unique active calls to {OUT}")

if __name__ == "__main__":
    import asyncio
    asyncio.run(main())
