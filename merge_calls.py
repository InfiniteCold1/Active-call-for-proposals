import json
import re
import urllib.request
from datetime import date, datetime
from html.parser import HTMLParser

SOURCE_URL = "https://phdtalks.org/call-for-proposals"
OUT = "calls.json"

UA = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/120.0.0.0 Safari/537.36"
    )
}

ROLLING_TEXTS = {
    "throughout the year",
    "open throughout the year",
    "accepting",
    "rolling",
    "rolling call",
    "always open",
    "ongoing",
}


class TableParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tables = []
        self._cur_table = None
        self._cur_row = None
        self._cur_cell = None
        self._in_table = False
        self._in_cell = False

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        if tag == "table":
            self._in_table = True
            self._cur_table = []
        elif tag == "tr" and self._in_table:
            self._cur_row = []
        elif tag in ("td", "th") and self._in_table:
            self._in_cell = True
            self._cur_cell = {"text": "", "links": []}
        elif tag == "a" and self._in_cell:
            href = dict(attrs).get("href", "").strip()
            if href:
                self._cur_cell["links"].append(href)

    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag in ("td", "th") and self._in_cell:
            self._in_cell = False
            if self._cur_row is not None:
                self._cur_row.append(self._cur_cell)
            self._cur_cell = None
        elif tag == "tr" and self._cur_row is not None:
            if self._cur_table is not None:
                self._cur_table.append(self._cur_row)
            self._cur_row = None
        elif tag == "table" and self._in_table:
            self._in_table = False
            if self._cur_table:
                self.tables.append(self._cur_table)
            self._cur_table = None

    def handle_data(self, data):
        if self._in_cell and self._cur_cell is not None:
            self._cur_cell["text"] += data


def get(url, timeout=45):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8-sig", errors="ignore")


def clean(s):
    return re.sub(r"\s+", " ", str(s or "")).strip()


def norm(s):
    return re.sub(r"[^a-z0-9]+", " ", clean(s).lower()).strip()


def parse_date(raw):
    """
    Returns ("rolling", None), ("date", "YYYY-MM-DD"), or (None, None)
    """
    s = clean(raw).lower()
    if not s:
        return None, None
    if s in ("–", "-", "—", "n/a"):
        return "rolling", None
    if any(k in s for k in ROLLING_TEXTS):
        return "rolling", None

    # DD Month YYYY (e.g. 22 December 2026)
    for fmt in ("%d %B %Y", "%d %b %Y", "%d %b, %Y", "%d %B, %Y"):
        try:
            return "date", datetime.strptime(clean(raw), fmt).date().isoformat()
        except Exception:
            pass

    # Month DD, YYYY (e.g. June 30, 2026)
    for fmt in ("%B %d, %Y", "%b %d, %Y", "%B %d %Y", "%b %d %Y"):
        try:
            return "date", datetime.strptime(clean(raw), fmt).date().isoformat()
        except Exception:
            pass

    # ISO / numeric fallbacks
    m = re.search(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})", clean(raw))
    if m:
        try:
            return "date", date(int(m.group(1)), int(m.group(2)), int(m.group(3))).isoformat()
        except Exception:
            pass

    m = re.search(r"(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})", clean(raw))
    if m:
        d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if mo > 12:
            d, mo = mo, d
        try:
            return "date", date(y, mo, d).isoformat()
        except Exception:
            pass

    return None, None


def is_future(iso):
    try:
        return date.fromisoformat(iso) >= date.today()
    except Exception:
        return False


def normalize_agency(raw):
    s = clean(raw)
    low = s.lower()
    aliases = [
        ("indiaai", "IndiaAI"),
        ("ministry of earth sciences", "MoES"),
        ("ministry of home affairs", "MHA"),
        ("ministry of statistics", "MoSPI"),
        ("ministry of culture", "Ministry of Culture"),
        ("national centre for polar", "NCPOR"),
        ("national institute of disaster", "NIDM"),
        ("niEPA", "NIEPA"),
        ("ugc-dae", "UGC-DAE CSR"),
        ("csir-daad", "CSIR-DAAD"),
        ("dbt – birac", "DBT-BIRAC"),
        ("dbt-birac", "DBT-BIRAC"),
        ("icssr", "ICSSR"),
        ("icmr", "ICMR"),
        ("anrf", "ANRF"),
        ("dst", "DST"),
        ("dbt", "DBT"),
        ("drdo", "DRDO"),
        ("birac", "BIRAC"),
        ("csir", "CSIR"),
        ("ugc", "UGC"),
        ("mosPI", "MoSPI"),
        ("opcw", "OPCW"),
        ("google", "Google"),
        ("rn-cbm", "RN-CBM"),
        ("rohini nilekani", "RN-CBM"),
    ]
    for key, val in aliases:
        if key in low:
            return val
    return s[:60] if s else "—"


def extract_rows(html):
    parser = TableParser()
    parser.feed(html)
    rows = []
    for table in parser.tables:
        for row in table:
            if len(row) >= 3:
                cells = row[:3]
                title = clean(cells[0]["text"])
                agency = clean(cells[1]["text"])
                deadline_raw = clean(cells[2]["text"])
                links = cells[0]["links"] or cells[1]["links"] or cells[2]["links"]
                link = ""
                for u in links:
                    if u.startswith("http"):
                        link = u
                        break
                if title:
                    rows.append((title, agency, deadline_raw, link))
    return rows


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


def main():
    html = get(SOURCE_URL)
    rows = extract_rows(html)
    out = []

    for title, agency_raw, deadline_raw, link in rows:
        kind, iso = parse_date(deadline_raw)

        if kind == "rolling":
            deadline = "Rolling"
        elif kind == "date" and is_future(iso):
            deadline = iso
        else:
            continue

        out.append({
            "Scheme": title,
            "Agency": normalize_agency(agency_raw),
            "Deadline": deadline,
            "Link": link,
        })

    merged = dedupe(out)

    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(merged, f, indent=2, ensure_ascii=False)

    print(f"Parsed rows: {len(rows)}")
    print(f"Wrote {len(merged)} unique active/rolling calls to {OUT}")


if __name__ == "__main__":
    main()
