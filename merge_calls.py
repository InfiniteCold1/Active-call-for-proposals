import json
import re
import urllib.request
from datetime import date, datetime
from html.parser import HTMLParser

# 数据源
PHDPTALKS_URL = "https://phdtalks.org/call-for-proposals"
DHARWAD_JSON = "https://opensheet.elk.sh/1t352KbG0gFpu_QK7BVjBrcwLy5Kthq4JmHRy_AtVHUM/Sheet1"
OUT = "calls.json"

UA = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/120.0.0.0 Safari/537.36"
    )
}

ROLLING_RE = re.compile(
    r"(rolling|throughout|year[- ]round|always open|open throughout|"
    r"ongoing|continuous|accepting|not specified|anytime|–|—)",
    re.I,
)
EXPIRED_RE = re.compile(r"(link\s*expired|\bexpired\b|\bclosed\b|\binactive\b)", re.I)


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


def parse_date_any(raw):
    s = clean(raw).lower()
    if not s or s in ("–", "-", "—", "n/a"):
        return "rolling"
    if any(k in s for k in ["rolling", "throughout", "always open", "accepting", "ongoing"]):
        return "rolling"

    for fmt in ("%d %B %Y", "%d %b %Y", "%d %b, %Y", "%d %B, %Y",
                "%B %d, %Y", "%b %d, %Y", "%B %d %Y", "%b %d %Y"):
        try:
            return datetime.strptime(clean(raw), fmt).date().isoformat()
        except Exception:
            pass

    m = re.search(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})", clean(raw))
    if m:
        try:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3))).isoformat()
        except Exception:
            pass

    m = re.search(r"(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})", clean(raw))
    if m:
        d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if mo > 12:
            d, mo = mo, d
        try:
            return date(y, mo, d).isoformat()
        except Exception:
            pass

    return None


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
        ("opcw", "OPCW"),
        ("google", "Google"),
        ("rohini nilekani", "RN-CBM"),
    ]
    for key, val in aliases:
        if key in low:
            return val
    return s[:60] if s else "—"


def fetch_phdtalks():
    html = get(PHDPTALKS_URL)
    parser = TableParser()
    parser.feed(html)
    out = []
    for table in parser.tables:
        for row in table:
            if len(row) < 3:
                continue
            title = clean(row[0]["text"])
            agency = clean(row[1]["text"])
            deadline_raw = clean(row[2]["text"])
            links = row[0]["links"] or row[1]["links"] or row[2]["links"]
            link = next((u for u in links if u.startswith("http")), "")
            if not title or EXPIRED_RE.search(title):
                continue

            parsed = parse_date_any(deadline_raw)
            if parsed == "rolling":
                deadline = "Rolling"
            elif parsed and is_future(parsed):
                deadline = parsed
            else:
                continue  # 过去日期或无法解析的日期，跳过

            out.append({
                "Scheme": title,
                "Agency": normalize_agency(agency),
                "Deadline": deadline,
                "Link": link,
            })
    print(f"PhDTalks: {len(out)} active/rolling calls")
    return out


def fetch_dharwad():
    out = []
    try:
        data = json.loads(get(DHARWAD_JSON))
        if not isinstance(data, list):
            data = []
    except Exception as e:
        print("Dharwad fetch failed:", e)
        return []

    for r in data:
        if not isinstance(r, dict):
            continue
        d = {clean(k).lower(): clean(v) for k, v in r.items()}
        scheme = clean(d.get("scheme") or d.get("title") or "")
        if not scheme:
            continue
        agency_raw = d.get("agnecy") or d.get("agency") or "IIT Dharwad"
        raw_dl = d.get("deadline") or ""
        link = d.get("link") or d.get("url") or ""

        if EXPIRED_RE.search(raw_dl) or EXPIRED_RE.search(scheme):
            continue

        parsed = parse_date_any(raw_dl)
        if parsed == "rolling":
            deadline = "Rolling"
        elif parsed and is_future(parsed):
            deadline = parsed
        else:
            # 未写标准日期但标注“活跃/开放”的条目也保留为 Rolling
            if re.search(r"(active|open|accepting)", raw_dl + " " + scheme, re.I):
                deadline = "Rolling"
            else:
                continue

        out.append({
            "Scheme": scheme,
            "Agency": normalize_agency(agency_raw),
            "Deadline": deadline,
            "Link": link,
        })
    print(f"IIT Dharwad: {len(out)} active/rolling calls")
    return out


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
    phd = fetch_phdtalks()
    dharwad = fetch_dharwad()
    merged = dedupe(phd + dharwad)

    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(merged, f, indent=2, ensure_ascii=False)

    print(f"Wrote {len(merged)} unique active/rolling calls to {OUT}")


if __name__ == "__main__":
    main()
