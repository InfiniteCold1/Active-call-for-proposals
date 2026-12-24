import csv, io, json, re, urllib.request
from datetime import date, datetime

DHARWAD_JSON = "https://opensheet.elk.sh/1t352KbG0gFpu_QK7BVjBrcwLy5Kthq4JmHRy_AtVHUM/Sheet1"
DHARWAD_CSV = "https://docs.google.com/spreadsheets/d/1t352KbG0gFpu_QK7BVjBrcwLy5Kthq4JmHRy_AtVHUM/gviz/tq?tqx=out:csv&sheet=Sheet1"
BITMESRA_JINA = "https://r.jina.ai/https://bitmesra.ac.in/Other-Department-Pages/content/1/202/698"
OUT = "calls.json"
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}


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
            rows = list(csv.DictReader(io.StringIO(get(DHARWAD_CSV))))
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
        # Jina returns one arrow block per call:
        # ➡ 1 <Agency><DD-MM-YYYY or Throughout the year><Title>...Active
        pattern = re.compile(
            r"➡\s*\d+\s+(.+?)(\d{2}-\d{2}-\d{4}|Throughout the year)\s+(.+?)(?=Active|➡|$)",
            re.S | re.I,
        )

        for m in pattern.finditer(text):
            agency = re.sub(r"\s+", " ", m.group(1)).strip()
            raw_date = m.group(2).strip()
            rest = m.group(3).strip()

            # Title: cut at first link bracket or "View Official"
            title = re.split(r"\[1\)|View Official|Apply Online|Active", rest, maxsplit=1)[0]
            title = re.sub(r"\s+", " ", title).strip().rstrip(".")

            # First real link in the block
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
