import csv, io, json, re, urllib.request
from datetime import date, datetime

DHARWAD_JSON = "https://opensheet.elk.sh/1t352KbG0gFpu_QK7BVjBrcwLy5Kthq4JmHRy_AtVHUM/Sheet1"
DHARWAD_CSV = "https://docs.google.com/spreadsheets/d/1t352KbG0gFpu_QK7BVjBrcwLy5Kthq4JmHRy_AtVHUM/gviz/tq?tqx=out:csv&sheet=Sheet1"
BITMESRA_JINA = "https://r.jina.ai/https://bitmesra.ac.in/Other-Department-Pages/content/1/202/698"
OUT = "calls.json"
UA = {"User-Agent": "Mozilla/5.0"}


def get(url):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=45) as r:
        return r.read().decode("utf-8", errors="ignore")


def parse_date(raw):
    s = str(raw or "").strip()
    if not s:
        return None
    if re.search(r"throughout|rolling|year", s, re.I):
        return "Rolling"
    for fmt in ("%d-%m-%Y", "%d/%m/%Y", "%Y-%m-%d", "%d %b %Y", "%d %B %Y"):
        try:
            return datetime.strptime(s, fmt).date().isoformat()
        except Exception:
            pass
    m = re.search(r"(\d{1,2})[/-](\d{1,2})[/-](\d{4})", s)
    if m:
        try:
            return datetime.strptime(
                f"{m.group(1)}-{m.group(2)}-{m.group(3)}", "%d-%m-%Y"
            ).date().isoformat()
        except Exception:
            pass
    return None


def is_valid(deadline):
    if deadline == "Rolling":
        return True
    try:
        return date.fromisoformat(deadline) >= date.today()
    except Exception:
        return False


def norm(s):
    return re.sub(r"[^a-z0-9]+", " ", str(s).lower()).strip()


def fetch_dharwad():
    rows = []
    try:
        data = json.loads(get(DHARWAD_JSON))
        if isinstance(data, list):
            rows = data
    except Exception:
        pass
    if not rows:
        try:
            for r in csv.DictReader(io.StringIO(get(DHARWAD_CSV))):
                rows.append(r)
        except Exception:
            pass

    out = []
    for r in rows:
        if not isinstance(r, dict):
            continue
        d = {str(k).strip().lower(): str(v or "").strip() for k, v in r.items()}
        scheme = d.get("scheme") or d.get("title") or ""
        agency = d.get("agnecy") or d.get("agency") or ""
        deadline = parse_date(d.get("deadline") or "")
        link = d.get("link") or d.get("url") or ""
        if scheme and deadline and is_valid(deadline):
            out.append({
                "Scheme": scheme,
                "Agency": agency or "—",
                "Deadline": deadline,
                "Link": link,
            })
    print(f"Dharwad: {len(out)} active calls")
    return out


def fetch_bitmesra():
    out = []
    try:
        text = get(BITMESRA_JINA)
        # Split the Jina output into individual call blocks using the ➡ marker
        blocks = re.split(r"➡\s*", text)
        for block in blocks[1:]:
            block = block.strip()
            if not block:
                continue

            # Match: <index> <agency> <date or rolling text> <scheme title>
            m = re.match(
                r"(\d+)\s+(.+?)\s+(\d{2}-\d{2}-\d{4}|Throughout the year)\s+(.+)",
                block,
                re.S | re.I,
            )
            if not m:
                continue

            agency = m.group(2).strip()
            raw_date = m.group(3).strip()
            rest = m.group(4).strip()

            # Scheme title is the first sentence before link markers or status
            title = re.split(r"\s*\[1\)|Active$", rest, maxsplit=1)[0].strip()
            title = re.sub(r"\s+", " ", title).rstrip(".")

            # Extract the first usable link from markdown syntax
            links = re.findall(r"\((https?://[^)\s]+)\)", rest)
            link = links[0] if links else ""

            deadline = parse_date(raw_date)
            if title and deadline and is_valid(deadline):
                out.append({
                    "Scheme": title,
                    "Agency": agency,
                    "Deadline": deadline,
                    "Link": link,
                })
    except Exception as e:
        print("bitmesra Jina parse error:", e)

    print(f"BIT Mesra: {len(out)} active calls")
    return out


def main():
    rows = fetch_dharwad() + fetch_bitmesra()
    seen = set()
    merged = []
    for r in rows:
        key = norm(r["Scheme"]) + "|" + norm(r["Agency"])
        if key in seen:
            continue
        seen.add(key)
        merged.append(r)

    merged.sort(key=lambda x: (x["Deadline"] == "Rolling", x["Deadline"]))

    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(merged, f, indent=2, ensure_ascii=False)

    print(f"Wrote {len(merged)} unique active calls to {OUT}")


if __name__ == "__main__":
    main()
