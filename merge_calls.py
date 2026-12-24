import csv, io, json, re, urllib.request
from datetime import date, datetime

DHARWAD_JSON = "https://opensheet.elk.sh/1t352KbG0gFpu_QK7BVjBrcwLy5Kthq4JmHRy_AtVHUM/Sheet1"
DHARWAD_CSV = "https://docs.google.com/spreadsheets/d/1t352KbG0gFpu_QK7BVjBrcwLy5Kthq4JmHRy_AtVHUM/gviz/tq?tqx=out:csv&sheet=Sheet1"
BITMESRA_JINA = "https://r.jina.ai/https://bitmesra.ac.in/Other-Department-Pages/content/1/202/698"
OUT = "calls.json"
UA = {"User-Agent": "Mozilla/5.0"}

def get(url):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode("utf-8", errors="ignore")

def parse_date(raw):
    s = str(raw or "").strip()
    if not s: return None
    if re.search(r"rolling", s, re.I): return "Rolling"
    for fmt in ("%d/%m/%Y", "%d-%m-%Y", "%Y-%m-%d", "%d %b %Y", "%d %B %Y"):
        try: return datetime.strptime(s, fmt).date().isoformat()
        except: pass
    m = re.search(r"(\d{1,2})(?:st|nd|rd|th)?\s+([A-Za-z]+)\s+(\d{4})", s)
    if m:
        try: return datetime.strptime(f"{m.group(1)} {m.group(2)[:3]} {m.group(3)}", "%d %b %Y").date().isoformat()
        except: pass
    return s

def is_valid(deadline):
    if deadline == "Rolling": return True
    try: return date.fromisoformat(deadline) >= date.today()
    except: return True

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
            out.append({"Scheme": scheme, "Agency": agency or "—", "Deadline": deadline, "Link": link})
    return out

def fetch_bitmesra():
    out = []
    try:
        text = get(BITMESRA_JINA)
        lines = text.splitlines()
        i = 0
        while i < len(lines):
            if "|" in lines[i] and i + 1 < len(lines) and "---" in lines[i + 1]:
                hdr = [c.strip().lower() for c in lines[i].strip("|").split("|")]
                i += 2
                while i < len(lines) and "|" in lines[i]:
                    cells = [c.strip() for c in lines[i].strip("|").split("|")]
                    row = dict(zip(hdr, cells))
                    scheme = row.get("scheme") or row.get("title") or ""
                    agency = row.get("agency") or row.get("funding agency") or ""
                    deadline = parse_date(row.get("deadline") or row.get("last date") or "")
                    m = re.search(r"https?://[^\s)]+", lines[i])
                    link = m.group(0) if m else ""
                    if scheme and deadline and is_valid(deadline):
                        out.append({"Scheme": scheme, "Agency": agency or "—", "Deadline": deadline, "Link": link})
                    i += 1
            else:
                i += 1
    except Exception as e:
        print("bitmesra fallback error:", e)
    return out

def main():
    rows = fetch_dharwad() + fetch_bitmesra()
    seen = set()
    merged = []
    for r in rows:
        key = norm(r["Scheme"]) + "|" + norm(r["Agency"])
        if key in seen: continue
        seen.add(key)
        merged.append(r)
    merged.sort(key=lambda x: (x["Deadline"] == "Rolling", x["Deadline"]))
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(merged, f, indent=2, ensure_ascii=False)
    print(f"Wrote {len(merged)} calls")

if __name__ == "__main__":
    main()
