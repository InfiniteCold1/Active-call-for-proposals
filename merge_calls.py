import json
import re
import urllib.request
from datetime import date, datetime

DHARWAD_JSON = "https://opensheet.elk.sh/1t352KbG0gFpu_QK7BVjBrcwLy5Kthq4JmHRy_AtVHUM/Sheet1"
BITMESRA_JINA = "https://r.jina.ai/https://bitmesra.ac.in/Other-Department-Pages/content/1/202/698"
OUT = "calls.json"

UA = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/120.0.0.0 Safari/537.36"
    )
}

EXPIRED_RE = re.compile(r"(link\s*expired|\bexpired\b|\bclosed\b|\binactive\b)", re.I)
ROLLING_RE = re.compile(
    r"(throughout\s+the\s+year|rolling\s+call|rolling|always\s+open|"
    r"open\s*/\s*rolling|available\s+anytime|not\s+specified|ongoing|"
    r"year[- ]round|no\s+deadline)",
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


def parse_dd_mm_yyyy(s):
    m = re.search(r"\b(\d{2})-(\d{2})-(\d{4})\b", clean(s))
    if not m:
        return None
    try:
        return date(int(m.group(3)), int(m.group(2)), int(m.group(1))).isoformat()
    except Exception:
        return None


def parse_date_any(raw):
    s = clean(raw)
    if not s:
        return None
    if EXPIRED_RE.search(s) or ROLLING_RE.search(s):
        return None

    m = re.search(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})", s)
    if m:
        try:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3))).isoformat()
        except Exception:
            pass

    m = re.search(r"(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})", s)
    if m:
        d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if mo > 12:
            d, mo = mo, d
        try:
            return date(y, mo, d).isoformat()
        except Exception:
            pass

    m = re.search(r"Date\((\d{4}),(\d{1,2}),(\d{1,2})\)", s)
    if m:
        try:
            return date(int(m.group(1)), int(m.group(2)) + 1, int(m.group(3))).isoformat()
        except Exception:
            pass

    for fmt in ("%d %b %Y", "%d %B %Y", "%b %d, %Y", "%B %d, %Y", "%b %d %Y", "%B %d %Y"):
        try:
            return datetime.strptime(s, fmt).date().isoformat()
        except Exception:
            pass

    m = re.search(r"(\d{1,2})\s+([A-Za-z]{3,9}),?\s+(\d{4})", s)
    if m:
        for fmt in ("%d %b %Y", "%d %B %Y"):
            try:
                return datetime.strptime(f"{m.group(1)} {m.group(2)} {m.group(3)}", fmt).date().isoformat()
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

    if ("icssr" in low or "social science" in low) and ("adbi" in low or "asian development bank" in low):
        return "ICSSR & ADBI"
    if ("icssr" in low or "social science" in low) and ("dfg" in low or "german research" in low):
        return "ICSSR-DFG"
    if ("dst" in low or "science" in low) and ("snsf" in low or "swiss" in low):
        return "DST-SNSF"
    if "birac" in low or "biotechnology industry research" in low:
        return "BIRAC"
    if "icmr" in low or "medical research" in low:
        return "ICMR"
    if "icssr" in low or "social science research" in low:
        return "ICSSR"
    if "anrf" in low or "anusandhan" in low:
        return "ANRF"
    if "igstc" in low or "indo-german science" in low:
        return "IGSTC"
    if "embo" in low or "molecular biology" in low:
        return "EMBO"
    if "drdo" in low or "dia-coes" in low:
        return "DRDO"
    if "nbhm" in low or "atomic energy" in low:
        return "NBHM"
    if "brns" in low or "nuclear" in low:
        return "BRNS"
    if "mospi" in low or "statistics" in low:
        return "MoSPI"
    if "ministry of steel" in low or "steel" in low:
        return "Ministry of Steel"
    if "bilink" in low or "industry linkage" in low:
        return "BILINK"
    if "neograf" in low:
        return "NeoGraf"
    if "dbt" in low or "department of biotechnology" in low:
        return "DBT"
    if "dst" in low or "department of science" in low:
        return "DST"
    if "csir" in low:
        return "CSIR"
    if "meity" in low:
        return "MeitY"
    if "mnre" in low or "renewable energy" in low:
        return "MNRE"

    m = re.search(r"\(([A-Z][A-Z0-9&./-]{1,12})\)", s)
    if m:
        return m.group(1)
    return s[:60] if s else "—"


def clean_title(raw):
    t = clean(raw)
    # Cut before first markdown link [text](url)
    t = re.split(r"\[[^\]]+\]\(https?://", t, maxsplit=1)[0].strip()
    # Remove trailing Active / Expired
    t = re.sub(r"\s*(Active|Expired)\s*$", "", t, flags=re.I).strip(" -|.")
    # Cut after first sentence period if followed by explanation
    t = re.split(r"\.\s+(?=(Investigator|Follow-on|Applications|Subject|The\s|This\s|Covers|Research subject|Indian\s|Letter\s|Refer\s))", t, maxsplit=1, flags=re.I)[0].strip()
    # Cut at ", including ..."
    t = re.split(r",\s+including\s+", t, maxsplit=1, flags=re.I)[0].strip()
    # Cut at " – description" if prefix is descriptive (>= 20 chars)
    parts = re.split(r"\s+[–-]\s+", t, maxsplit=1)
    if len(parts) == 2 and len(parts[0]) >= 20:
        t = parts[0].strip()
    # Cut at " – lowercase description" for shorter prefixes like "Postdoctoral Fellowships – internationally..."
    m = re.match(r"^(.+?)\s+[–-]\s+([a-z].*)$", t)
    if m and len(m.group(1)) >= 10:
        t = m.group(1).strip()
    return t.strip(" -|.")


def extract_link(block):
    md_links = re.findall(r"\[([^\]]+)\]\((https?://[^)\s]+)\)", block)
    for label, url in md_links:
        if re.search(r"apply|submit|application|letter of intent|portal|login", label, re.I):
            return url.rstrip(".,;)")
    if md_links:
        return md_links[0][1].rstrip(".,;)")
    raw = re.search(r"https?://[^\s<>)\]\"']+", block)
    return raw.group(0).rstrip(".,;)") if raw else ""


def fetch_dharwad():
    out = []
    try:
        data = json.loads(get(DHARWAD_JSON))
        if not isinstance(data, list):
            data = []
    except Exception as e:
        print("Dharwad fetch failed:", e)
        data = []

    for r in data:
        if not isinstance(r, dict):
            continue
        d = {clean(k).lower(): clean(v) for k, v in r.items()}
        scheme = clean(d.get("scheme") or d.get("title") or "")
        if not scheme:
            continue
        agency = normalize_agency(d.get("agnecy") or d.get("agency") or "IIT Dharwad")
        raw_dl = d.get("deadline") or ""
        link = d.get("link") or d.get("url") or ""
        if ROLLING_RE.search(raw_dl):
            out.append({"Scheme": scheme, "Agency": agency, "Deadline": "Rolling", "Link": link})
            continue
        iso = parse_date_any(raw_dl)
        if iso and is_future(iso):
            out.append({"Scheme": scheme, "Agency": agency, "Deadline": iso, "Link": link})

    print(f"Dharwad kept: {len(out)}")
    return out


def fetch_bitmesra():
    try:
        text = get(BITMESRA_JINA, timeout=60)
    except Exception as e:
        print("Jina fetch failed:", e)
        return []

    blocks = re.split(r"➡\s*\d+\s*", text)[1:]
    out = []

    for block in blocks:
        block = clean(block)
        if not block or EXPIRED_RE.search(block):
            continue

        # Find date or rolling token in the block
        m_date = re.search(r"\b(\d{2}-\d{2}-\d{4})\b", block)
        m_roll = re.search(
            r"(Throughout\s+the\s+[Yy]ear|Rolling\s+call|Rolling|Always\s+Open|Open\s*/\s*Rolling|Available\s+Anytime|Not\s+specified)",
            block, re.I
        )

        pos_date = m_date.start() if m_date else 10**9
        pos_roll = m_roll.start() if m_roll else 10**9
        pos = min(pos_date, pos_roll)

        if pos == 10**9:
            # Active block without date token (e.g. SRTMI/Maharashtra/etc.)
            if re.search(r"\bActive\b", block, re.I):
                agency_raw = ""
                title_raw = block
                deadline = "Rolling"
            else:
                continue
        else:
            agency_raw = block[:pos].strip()
            title_raw = block[pos:].strip()
            if pos_roll < pos_date:
                deadline = "Rolling"
                title_raw = re.sub(
                    r"^(Throughout\s+the\s+[Yy]ear|Rolling\s+call|Rolling|Always\s+Open|Open\s*/\s*Rolling|Available\s+Anytime|Not\s+specified)\s*",
                    "", title_raw, flags=re.I
                )
            else:
                iso = parse_dd_mm_yyyy(m_date.group(1))
                title_raw = re.sub(r"^\d{2}-\d{2}-\d{4}\s*", "", title_raw)
                if not iso or not is_future(iso):
                    continue
                deadline = iso

        title = clean_title(title_raw)
        if not title or len(title) < 5:
            continue

        link = extract_link(block)
        agency = normalize_agency(agency_raw)

        out.append({
            "Scheme": title,
            "Agency": agency,
            "Deadline": deadline,
            "Link": link,
        })

    print(f"BIT Mesra kept: {len(out)}")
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
    dharwad = fetch_dharwad()
    bitmesra = fetch_bitmesra()
    merged = dedupe(dharwad + bitmesra)
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(merged, f, indent=2, ensure_ascii=False)
    print(f"Wrote {len(merged)} calls to {OUT}")


if __name__ == "__main__":
    main()
