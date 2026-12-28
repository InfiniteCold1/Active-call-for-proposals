import asyncio
import json
import re
import sys
from datetime import date

try:
    from playwright.async_api import async_playwright
except Exception:
    async_playwright = None

SOURCE_URL = "https://rnd.iitdh.ac.in/"
OUT = "calls.json"

ROLLING_RE = re.compile(
    r"(rolling|throughout|year[- ]round|always\s+open|open\s*/\s*rolling|"
    r"available\s+anytime|ongoing|continuous|no\s+deadline)",
    re.I,
)
EXPIRED_RE = re.compile(r"\b(expired|closed|inactive)\b", re.I)


def clean(s):
    return re.sub(r"\s+", " ", str(s or "")).strip()


def norm(s):
    return re.sub(r"[^a-z0-9]+", " ", clean(s).lower()).strip()


def balance_brackets(s):
    out, depth = [], 0
    for ch in s:
        if ch == "(":
            depth += 1
            out.append(ch)
        elif ch == ")":
            if depth > 0:
                depth -= 1
                out.append(ch)
        else:
            out.append(ch)
    if depth > 0:
        out.append(")" * depth)
    return "".join(out)


def clean_title(raw):
    t = clean(raw)
    t = re.sub(r"\s*(Active|Expired|Apply Now|View Official.*)$", "", t, flags=re.I)
    t = t.strip(" -|•>.")
    t = balance_brackets(t)
    return clean(t)


def parse_deadline(raw):
    s = clean(raw)
    if not s:
        return None, None
    if ROLLING_RE.search(s):
        return "rolling", None
    if EXPIRED_RE.search(s):
        return None, None

    # Format like "Dec 31, 2026" or "Jan 11, 2027"
    m = re.search(r"([A-Za-z]{3,9})\s+(\d{1,2}),\s*(\d{4})", s)
    if m:
        month_map = {
            "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
            "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
        }
        mo = month_map.get(m.group(1)[:3].lower())
        if mo:
            try:
                return "date", date(int(m.group(3)), mo, int(m.group(2))).isoformat()
            except ValueError:
                pass

    m = re.search(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})", s)
    if m:
        try:
            return "date", date(int(m.group(1)), int(m.group(2)), int(m.group(3))).isoformat()
        except ValueError:
            pass

    m = re.search(r"(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})", s)
    if m:
        d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if mo > 12:
            d, mo = mo, d
        try:
            return "date", date(y, mo, d).isoformat()
        except ValueError:
            pass

    return None, None


def normalize_agency(raw, title="", link=""):
    blob = f"{raw} {title} {link}".lower()
    if "birac" in blob:
        return "BIRAC"
    if "anrf" in blob or "anusandhan" in blob or "ramanujan" in blob:
        return "ANRF"
    if "drdo" in blob or "dftm" in blob:
        return "DRDO"
    if "dst" in blob or "csri" in blob:
        return "DST"
    if "icssr" in blob:
        return "ICSSR"
    if "icmr" in blob:
        return "ICMR"
    if "dbt" in blob:
        return "DBT"
    if "csir" in blob:
        return "CSIR"
    if "embo" in blob:
        return "EMBO"
    if "igstc" in blob:
        return "IGSTC"
    return clean(raw)[:60] if clean(raw) else "—"


async def fetch_table():
    if async_playwright is None:
        print("Playwright not available")
        return []

    async with async_playwright() as p:
        browser = await p.chromium.launch(args=["--no-sandbox", "--disable-dev-shm-usage"])
        page = await browser.new_page(
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
        )
        await page.goto(SOURCE_URL, wait_until="networkidle", timeout=90000)
        await page.wait_for_timeout(5000)

        rows = await page.evaluate("""
            () => {
              const tables = Array.from(document.querySelectorAll('table'));
              for (const table of tables) {
                const trs = Array.from(table.querySelectorAll('tr'));
                if (trs.length < 2) continue;

                const headerText = (trs[0].innerText || '').toLowerCase();
                if (!headerText.includes('scheme') && !headerText.includes('proposal')) continue;

                return trs.slice(1).map(tr => {
                  const tds = Array.from(tr.querySelectorAll('td'));
                  // Extract text and ALL hrefs from every cell in the row
                  const cellTexts = tds.map(td => (td.innerText || td.textContent || '').replace(/\\s+/g, ' ').trim());
                  const rowLinks = [];
                  tds.forEach(td => {
                    td.querySelectorAll('a[href]').forEach(a => {
                      const h = (a.getAttribute('href') || '').trim();
                      if (h && !h.startsWith('javascript:') && !h.startsWith('#')) {
                        rowLinks.push(a.href || h);
                      }
                    });
                  });
                  return { cells: cellTexts, links: rowLinks };
                });
              }
              return [];
            }
        """)

        await browser.close()
        return rows


def main():
    rows = asyncio.run(fetch_table()) if async_playwright else []

    out = []
    for row in rows:
        cells = row.get("cells", [])
        if len(cells) < 3:
            continue

        title = clean_title(cells[0])
        agency_raw = clean(cells[1])
        deadline_raw = clean(cells[2])

        if not title:
            continue

        kind, iso = parse_deadline(deadline_raw)

        if kind == "rolling":
            deadline = "Rolling"
        elif kind == "date" and iso >= date.today().isoformat():
            deadline = iso
        else:
            continue

        # Pick the best link from the row
        links = row.get("links", [])
        link = links[0] if links else ""

        out.append({
            "Scheme": title,
            "Agency": normalize_agency(agency_raw, title, link),
            "Deadline": deadline,
            "Link": link,
        })

    if not out:
        print("No rows fetched; keeping existing calls.json unchanged.")
        sys.exit(0)

    seen = set()
    merged = []
    for r in out:
        key = norm(r["Scheme"])[:80] + "|" + norm(r["Agency"])
        if key in seen:
            continue
        seen.add(key)
        merged.append(r)

    def sort_key(x):
        dl = x["Deadline"]
        if re.match(r"^\d{4}-\d{2}-\d{2}$", dl):
            return (0, dl, x["Scheme"].lower())
        return (1, "", x["Scheme"].lower())

    merged.sort(key=sort_key)

    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(merged, f, indent=2, ensure_ascii=False)

    print(f"Wrote {len(merged)} IIT Dharwad calls with links to {OUT}")
    sys.exit(0)


if __name__ == "__main__":
    main()
