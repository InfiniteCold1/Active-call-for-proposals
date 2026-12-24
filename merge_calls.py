import csv, io, json, re, urllib.request
from datetime import date, datetime

DHARWAD_JSON = "https://opensheet.elk.sh/1t352KbG0gFpu_QK7BVjBrcwLy5Kthq4JmHRy_AtVHUM/Sheet1"
DHARWAD_CSV = "https://docs.google.com/spreadsheets/d/1t352KbG0gFpu_QK7BVjBrcwLy5Kthq4JmHRy_AtVHUM/gviz/tq?tqx=out:csv&sheet=Sheet1"
BITMESRA_URL = "https://bitmesra.ac.in/Other-Department-Pages/content/1/202/698"
BITMESRA_JINA = "https://r.jina.ai/" + BITMESRA_URL
OUT = "calls.json"

UA = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
}

ROLLING_RE = re.compile(
    r"(rolling|throughout|year[- ]round|always open|ongoing|continuous|not specified|open anytime)",
    re.I,
)


def get(url, timeout=45):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", errors="ignore")


def clean(s):
    return re.sub(r"\s+", " ", str(s or "")).strip()


def norm(s):
    return re.sub(r"[^a-z0-9]+", " ", clean(s).lower()).strip()


def normalize_title(title):
    t = norm(title)
    t = re.sub(r"^call for proposals? ", "", t)
    t = re.sub(r"^call for ", "", t)
    t = re.sub(r"^invitation for ", "", t)
    t = re.sub(r"\bresearch proposals?\b", " ", t)
    t = re.sub(r"\bproposals?\b", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def extract_link(text):
    m = re.search(r"https?://[^\s<>)\]\"']+", str(text or ""))
    return m.group(0).rstrip(".,;)]") if m else ""


def parse_date(raw):
    s = clean(raw)
    if not s or ROLLING_RE.search(s):
        return None

    s2 = re.sub(r"^(deadline|last date|closing date|due date)\s*[:\-]?\s*", "", s, flags=re.I).strip()

    # Google Sheets Date(YYYY, M, D) — month is 0-based
    m = re.search(r"Date\((\d{4}),(\d{1,2}),(\d{1,2})\)", s2)
    if m:
        try:
            return date(int(m.group(1)), int(m.group(2)) + 1, int(m.group(3))).isoformat()
        except Exception:
            pass

    # YYYY-MM-DD or YYYY/MM/DD
    m = re.search(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})", s2)
    if m:
        try:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3))).isoformat()
        except Exception:
            pass

    # DD-MM-YYYY or DD/MM/YYYY
    m = re.search(r"(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})", s2)
    if m:
        d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if mo > 12:
            d, mo = mo, d
        try:
            return date(y, mo, d).isoformat()
        except Exception:
            pass

    # 30 Dec 2026 / 30th December 2026
    m = re.search(r"(\d{1,2})(?:st|nd|rd|th)?\s+([A-Za-z]{3,9}),?\s+(\d{4})", s2)
    if m:
        for fmt in ("%d %b %Y", "%d %B %Y"):
            try:
                return datetime.strptime(f"{m.group(1)} {m.group(2)} {m.group(3)}", fmt).date().isoformat()
            except Exception:
                pass

    # Dec 30, 2026
    m = re.search(r"([A-Za-z]{3,9})\s+(\d{1,2}),?\s+(\d{4})", s2)
    if m:
        for fmt in ("%b %d %Y", "%B %d %Y"):
            try:
                return datetime.strptime(f"{m.group(1)} {m.group(2)} {m.group(3)}", fmt).date().isoformat()
            except Exception:
                pass

    return None


def is_active(iso):
    if not iso:
        return False
    try:
        return date.fromisoformat(iso) >= date.today()
    except Exception:
        return False


def fetch_dharwad():
    rows = []
    try:
        data = json.loads(get(DHARWAD_JSON))
        if isinstance(data, list):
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
        d = {str(k).strip().lower(): clean(v) for k, v in r.items()}
        scheme = d.get("scheme") or d.get("title") or ""
        agency = d.get("agnecy") or d.get("agency") or ""
        raw_dl = d.get("deadline") or ""
        link = extract_link(d.get("link") or d.get("url") or "")

        iso = parse_date(raw_dl)
        if not scheme or not iso or not is_active(iso):
            continue

        out.append({
            "Scheme": scheme,
            "Agency": agency or "—",
            "Deadline": iso,
            "Link": link,
        })

    print(f"Dharwad active: {len(out)}")
    return out


def parse_bitmesra_jina():
    out = []
    try:
        text = get(BITMESRA_JINA, timeout=60)
    except Exception as e:
        print("BIT Mesra Jina fetch failed:", e)
        return out

    lines = text.splitlines()

    # 1) Parse Markdown tables if present
    i = 0
    while i < len(lines) - 1:
        if "|" in lines[i] and re.match(r"^\s*\|?\s*:?-{2,}", lines[i + 1]):
            def split_row(line):
                return [clean(c) for c in line.strip().strip("|").split("|")]

            headers = [h.lower() for h in split_row(lines[i])]
            j = i + 2
            while j < len(lines) and "|" in lines[j] and lines[j].strip():
                if re.match(r"^\s*\|?\s*:?-{2,}", lines[j]):
                    j += 1
                    continue
                cells = split_row(lines[j])
                row = dict(zip(headers, cells))

                def find_col(keys):
                    for k, v in row.items():
                        if any(key in k for key in keys):
                            return v
                    return ""

                scheme = find_col(["scheme", "title", "name", "programme", "program", "proposal"])
                agency = find_col(["agency", "sponsor", "department", "ministry", "funder", "organisation", "organization"])
                raw_dl = find_col(["deadline", "last date", "closing", "due"])
                link_cell = find_col(["link", "apply", "url", "website", "details"])

                iso = parse_date(raw_dl)
                if scheme and iso and is_active(iso):
                    out.append({
                        "Scheme": scheme,
                        "Agency": agency or "—",
                        "Deadline": iso,
                        "Link": extract_link(link_cell) or extract_link(lines[j]),
                    })
                j += 1
            i = j
        else:
            i += 1

    # 2) Fallback: scan lines for date + link
    if not out:
        for line in lines:
            iso = parse_date(line)
            if not iso or not is_active(iso):
                continue
            link = extract_link(line)
            if not link:
                continue
            title = re.sub(r"https?://\S+", "", line)
            title = re.sub(r"\b\d{1,2}[-/.]\d{1,2}[-/.]\d{4}\b", "", title)
            title = re.sub(r"\b\d{1,2}(st|nd|rd|th)?\s+[A-Za-z]{3,9},?\s+\d{4}\b", "", title)
            title = clean(title).strip(" -|•>[]()")
            if len(title) > 12:
                out.append({
                    "Scheme": title,
                    "Agency": "—",
                    "Deadline": iso,
                    "Link": link,
                })

    print(f"BIT Mesra active: {len(out)}")
    return out


def main():
    rows = fetch_dharwad() + parse_bitmesra_jina()

    seen_keys = set()
    seen_links = set()
    merged = []

    for r in rows:
        key = normalize_title(r["Scheme"]) + "|" + norm(r["Agency"])
        link = r.get("Link", "").lower()

        if key in seen_keys:
            continue
        if link and link in seen_links:
            continue

        seen_keys.add(key)
        if link:
            seen_links.add(link)
        merged.append(r)

    merged.sort(key=lambda x: (x["Deadline"], x["Scheme"].lower()))

    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(merged, f, indent=2, ensure_ascii=False)

    print(f"Wrote {len(merged)} unique active calls to {OUT}")


if __name__ == "__main__":
    main()
