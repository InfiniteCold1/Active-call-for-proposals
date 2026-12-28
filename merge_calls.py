import csv
import io
import json
import re
import urllib.request
from datetime import date

# IIT Dharwad Call for proposals Google Sheet feed
DHARWAD_JSON = "https://opensheet.elk.sh/1t352KbG0gFpu_QK7BVjBrcwLy5Kthq4JmHRy_AtVHUM/Sheet1"
DHARWAD_CSV = "https://docs.google.com/spreadsheets/d/1t352KbG0gFpu_QK7BVjBrcwLy5Kthq4JmHRy_AtVHUM/gviz/tq?tqx=out:csv&sheet=Sheet1"
OUT = "calls.json"
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}

ROLLING_RE = re.compile(
    r"(rolling|throughout|year[- ]round|always\s+open|open\s*/\s*rolling|"
    r"available\s+anytime|ongoing|continuous|no\s+deadline)",
    re.I,
)
EXPIRED_RE = re.compile(r"\b(expired|closed|inactive)\b", re.I)


def get(url, timeout=45):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8-sig", errors="ignore")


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
    t = t.replace("**", "").replace("__", "").replace("`", "")
    t = re.sub(r"\s*(Active|Expired|Apply Now|View Official.*)$", "", t, flags=re.I)
    t = t.strip(" -|•>.")
    t = balance_brackets(t)
    if len(t) > 140:
        t = t[:137].rsplit(" ", 1)[0] + "…"
    return clean(t)


def parse_deadline(raw):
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

    # Google Sheets Date(YYYY, M, D)
    m = re.search(r"Date\((\d{4}),\s*(\d{1,2}),\s*(\d{1,2})\)", s)
    if m:
        try:
            return "date", date(int(m.group(1)), int(m.group(2)) + 1, int(m.group(3))).isoformat()
        except Exception:
            pass

    # YYYY-MM-DD
    m = re.search(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})", s)
    if m:
        try:
            return "date", date(int(m.group(1)), int(m.group(2)), int(m.group(3))).isoformat()
        except Exception:
            pass

    # DD-MM-YYYY / DD/MM/YYYY
    m = re.search(r"(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})", s)
    if m:
        d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if mo > 12:
            d, mo = mo, d
        try:
            return "date", date(y, mo, d).isoformat()
        except Exception:
            pass

    # 30 Dec 2026 / Dec 30, 2026
    for fmt in ("%d %b %Y", "%d %B %Y", "%b %d, %Y", "%B %d, %Y"):
        try:
            from datetime import datetime
            return "date", datetime.strptime(s, fmt).date().isoformat()
        except Exception:
            pass

    return "text", s


def is_future(iso):
    try:
        return date.fromisoformat(iso) >= date.today()
    except Exception:
        return False


def normalize_agency(raw, title="", link=""):
    blob = f"{raw} {title} {link}".lower()
    if "anrf" in blob or "anusandhan" in blob:
        return "ANRF"
    if "birac" in blob:
        return "BIRAC"
    if "icmr" in blob:
        return "ICMR"
    if "dst" in blob:
        return "DST"
    if "dbt" in blob:
        return "DBT"
    if "drdo" in blob:
        return "DRDO"
    if "csir" in blob:
        return "CSIR"
    if "embo" in blob:
        return "EMBO"
    if "igstc" in blob:
        return "IGSTC"
    if "icssr" in blob:
        return "ICSSR"
    return clean(raw)[:60] if clean(raw) else "—"


def fetch_dharwad():
    rows = []
    try:
        data = json.loads(get(DHARWAD_JSON))
        if isinstance(data, list) and data:
            rows = data
    except Exception as e:
        print(f"JSON failed: {e}")

    if not rows:
        try:
            rows = list(csv.DictReader(io.StringIO(get(DHARWAD_CSV))))
        except Exception as e:
            print(f"CSV failed: {e}")

    out = []
    for r in rows:
        if not isinstance(r, dict):
            continue
        d = {clean(k).lower(): clean(v) for k, v in r.items()}
        scheme = clean_title(d.get("scheme") or d.get("title") or "")
        if not scheme:
            continue

        raw_dl = d.get("deadline") or ""
        link = d.get("link") or d.get("url") or ""
        agency_raw = d.get("agnecy") or d.get("agency") or ""

        kind, val = parse_deadline(raw_dl)

        if kind == "rolling":
            deadline = "Rolling"
        elif kind == "date" and is_future(val):
            deadline = val
        elif kind == "text" and val:
            deadline = val
        else:
            continue

        out.append({
            "Scheme": scheme,
            "Agency": normalize_agency(agency_raw, scheme, link),
            "Deadline": deadline,
            "Link": link,
        })

    print(f"IIT Dharwad rows: {len(out)}")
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
        dl = x["Deadline"]
        if re.match(r"^\d{4}-\d{2}-\d{2}$", dl):
            return (0, dl, x["Scheme"].lower())
        if dl.lower() != "rolling":
            return (1, dl.lower(), x["Scheme"].lower())
        return (2, "", x["Scheme"].lower())

    result.sort(key=sort_key)
    return result


def main():
    rows = fetch_dharwad()
    if not rows:
        print("No rows fetched; keeping existing calls.json unchanged.")
        return

    merged = dedupe(rows)

    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(merged, f, indent=2, ensure_ascii=False)

    print(f"Wrote {len(merged)} IIT Dharwad calls to {OUT}")


if __name__ == "__main__":
    main()
