import json
import re
import urllib.request
from datetime import date, datetime
from urllib.parse import urljoin

DHARWAD_JSON = "https://opensheet.elk.sh/1t352KbG0gFpu_QK7BVjBrcwLy5Kthq4JmHRy_AtVHUM/Sheet1"
BITMESRA_JINA = "https://r.jina.ai/https://bitmesra.ac.in/Other-Department-Pages/content/1/202/698"
OUT = "calls.json"

UA = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
}

ROLLING_RE = re.compile(
    r"(rolling|throughout|year[- ]round|always open|ongoing|continuous|open anytime|anytime|no deadline)",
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


def parse_deadline(raw):
    """Return ("rolling", None) / ("date", "YYYY-MM-DD") / (None, None)"""
    s = clean(raw)
    if not s:
        return None, None
    if ROLLING_RE.search(s):
        return "rolling", None

    # Remove prefixes
    s2 = re.sub(r"^(deadline|last date|closing date|due date|closing|apply by)\s*[:\-]?\s*", "", s, flags=re.I).strip()
    s2 = re.sub(r"(\d{1,2})(st|nd|rd|th)\b", r"\1", s2, flags=re.I)
    s2 = re.sub(r"(\d{1,2})-([A-Za-z]{3,9})-(\d{4})", r"\1 \2 \3", s2)

    # DD-MM-YYYY (BIT Mesra format like 20-01-2027)
    m = re.search(r"(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})", s2)
    if m:
        d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if mo > 12:
            d, mo = mo, d
        try:
            return "date", date(y, mo, d).isoformat()
        except Exception:
            pass

    # ISO YYYY-MM-DD
    m = re.search(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})", s2)
    if m:
        try:
            return "date", date(int(m.group(1)), int(m.group(2)), int(m.group(3))).isoformat()
        except Exception:
            pass

    # 30 Dec 2026 / 30 December 2026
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

    return None, None


def is_future_iso(iso):
    if not iso:
        return False
    try:
        return date.fromisoformat(iso) >= date.today()
    except Exception:
        return False


# ------------------- IIT Dharwad -------------------

def fetch_dharwad():
    try:
        data = json.loads(get(DHARWAD_JSON))
    except Exception as e:
        print("Dharwad fetch failed:", e)
        return []

    out = []
    for r in data:
        if not isinstance(r, dict):
            continue
        d = {clean(k).lower(): clean(v) for k, v in r.items()}
        scheme = d.get("scheme") or d.get("title") or ""
        agency = d.get("agnecy") or d.get("agency") or ""
        raw_dl = d.get("deadline") or ""
        link = d.get("link") or d.get("url") or ""
        if not scheme:
            continue

        kind, iso = parse_deadline(raw_dl)
        if kind == "rolling":
            deadline = "Rolling"
        elif kind == "date" and is_future_iso(iso):
            deadline = iso
        else:
            continue

        out.append({
            "Scheme": scheme,
            "Agency": agency or "—",
            "Deadline": deadline,
            "Link": link,
        })

    print(f"Dharwad active/rolling: {len(out)}")
    return out


# ------------------- BIT Mesra (Jina ➡ blocks) -------------------

def fetch_bitmesra():
    try:
        text = get(BITMESRA_JINA, timeout=60)
    except Exception as e:
        print("Jina fetch failed:", e)
        return []

    blocks = re.split(r"➡\s*", text)[1:]
    out = []

    for block in blocks:
        block = clean(block)
        if not block:
            continue

        # Format: <index> <Agency><DD-MM-YYYY or Throughout the year><Title>[links]Active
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

        kind, iso = parse_deadline(raw_date)
        if kind == "rolling":
            deadline = "Rolling"
        elif kind == "date" and is_future_iso(iso):
            deadline = iso
        else:
            continue

        # Extract title: cut at first link bracket or "Active"
        title = re.split(r"\[", rest, maxsplit=1)[0]
        title = re.sub(r"Active$", "", title, flags=re.I).strip(" -|.")
        if not title or len(title) < 8:
            continue

        # Extract first URL
        urls = re.findall(r"https?://[^\s<>)\]\"']+", block)
        link = urls[0].rstrip(".,;)]") if urls else ""

        # Clean agency
        agency = re.sub(r"\s+", " ", agency).strip()
        if len(agency) > 70:
            # Try to extract short code from parentheses
            m2 = re.search(r"\(([A-Z][A-Z0-9&./-]{1,12})\)", agency)
            agency = m2.group(1) if m2 else agency[:60]

        out.append({
            "Scheme": title,
            "Agency": agency or "—",
            "Deadline": deadline,
            "Link": link,
        })

    print(f"BIT Mesra active/rolling: {len(out)}")
    return out


# ------------------- Dedupe & Merge -------------------

def dedupe(records):
    seen = set()
    result = []
    for r in records:
        key = norm(r["Scheme"])[:80] + "|" + norm(r["Agency"])
        if key in seen:
            continue
        seen.add(key)
        result.append(r)

    # Sort: dated first by deadline, then rolling
    def sort_key(x):
        is_rolling = 1 if x["Deadline"] == "Rolling" else 0
        return (is_rolling, x["Deadline"] if not is_rolling else "", x["Scheme"].lower())

    result.sort(key=sort_key)
    return result


def main():
    dharwad = fetch_dharwad()
    bitmesra = fetch_bitmesra()
    merged = dedupe(dharwad + bitmesra)

    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(merged, f, indent=2, ensure_ascii=False)

    print(f"Wrote {len(merged)} unique active/rolling calls to {OUT}")


if __name__ == "__main__":
    main()
