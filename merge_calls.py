import csv
import io
import json
import re
import urllib.request
from datetime import date, datetime
from urllib.parse import urljoin

DHARWAD_JSON = "https://opensheet.elk.sh/1t352KbG0gFpu_QK7BVjBrcwLy5Kthq4JmHRy_AtVHUM/Sheet1"
DHARWAD_CSV = "https://docs.google.com/spreadsheets/d/1t352KbG0gFpu_QK7BVjBrcwLy5Kthq4JmHRy_AtVHUM/gviz/tq?tqx=out:csv&sheet=Sheet1"
BITMESRA_URL = "https://bitmesra.ac.in/Other-Department-Pages/content/1/202/698"
BITMESRA_BASE = "https://bitmesra.ac.in"
BITMESRA_JINA = "https://r.jina.ai/" + BITMESRA_URL
OUT = "calls.json"

UA = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/120.0.0.0 Safari/537.36"
    )
}

ROLLING_RE = re.compile(
    r"(rolling|throughout|year[- ]round|always open|ongoing|"
    r"continuous|open anytime|anytime|no deadline)",
    re.I,
)
CLOSED_RE = re.compile(r"\b(expired|closed|inactive|link expired)\b", re.I)
BAD_TITLE_RE = re.compile(
    r"(view official|eligibility\s*\(pdf\)|click here|download\s*pdf|"
    r"read more|view pdf|notification\s*pdf|apply online|advertisement|circular)",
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


def strip_markdown(s):
    s = clean(s)
    s = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", s)
    s = s.replace("**", "").replace("__", "").replace("`", "")
    return clean(s)


def clean_scheme_title(s):
    t = strip_markdown(s)
    if not t or (BAD_TITLE_RE.search(t) and len(t) < 70):
        return ""
    t = re.sub(r"\s*(Active|Expired|Apply Now|View Official.*|Apply Online.*)\s*$", "", t, flags=re.I)
    t = t.strip(" -|•>[]()")
    m = re.split(
        r"\.\s+(?=(Follow-on|Investigator|Applications|Subject|The\s|This\s|Research subject|Eligibility))",
        t, maxsplit=1, flags=re.I,
    )
    if m and len(m[0]) >= 15:
        t = m[0].strip()
    m2 = re.split(r"\s+[–-]\s+(?=[a-z])", t, maxsplit=1)
    if m2 and len(m2[0]) >= 12:
        t = m2[0].strip()
    t = re.sub(r"\s*(Active|Expired|View Official.*|Apply Now.*)\s*$", "", t, flags=re.I)
    t = clean(t).strip(" -|•>[]()")
    if len(t) > 140:
        t = t[:137].rstrip() + "…"
    return t


def infer_agency(text, link=""):
    blob = (clean(text) + " " + clean(link)).lower()
    if ("icssr" in blob or "social science research" in blob) and ("adbi" in blob or "asian development bank" in blob):
        return "ICSSR & ADBI"
    if ("dst" in blob or "department of science" in blob) and ("snsf" in blob or "swiss" in blob):
        return "DST-SNSF"
    if "birac" in blob or "biotechnology industry research assistance" in blob:
        return "BIRAC"
    if "icmr" in blob or "indian council of medical research" in blob or "icmr.gov.in" in blob:
        return "ICMR"
    if "icssr" in blob or "indian council of social science" in blob or "icssr.org" in blob:
        return "ICSSR"
    if "anrf" in blob or "anusandhan national research" in blob or "ramanujan" in blob or "anrf.gov.in" in blob:
        return "ANRF"
    if "igstc" in blob or "indo-german science and technology" in blob:
        return "IGSTC"
    if "embo" in blob or "european molecular biology" in blob or "embo.org" in blob:
        return "EMBO"
    if "drdo" in blob or "defence research" in blob or "dftm" in blob or "drdo.gov.in" in blob:
        return "DRDO"
    if "nbhm" in blob or "atomic energy" in blob:
        return "NBHM"
    if "brns" in blob or "board of research in nuclear" in blob:
        return "BRNS"
    if "dbt" in blob or "department of biotechnology" in blob or "dbtindia.gov.in" in blob:
        return "DBT"
    if "dst" in blob or "department of science" in blob or "dst.gov.in" in blob:
        return "DST"
    if "csir" in blob or "council of scientific" in blob or "csir.res.in" in blob:
        return "CSIR"
    if "meity" in blob or "electronics & information technology" in blob:
        return "MeitY"
    if "ministry of steel" in blob:
        return "Ministry of Steel"
    if "mnre" in blob or "new and renewable energy" in blob:
        return "MNRE"
    if "cefipra" in blob or "indo-french" in blob:
        return "CEFIPRA"
    if "ugc" in blob:
        return "UGC"
    if "aicte" in blob:
        return "AICTE"
    if "isro" in blob or "ursc" in blob:
        return "ISRO"
    return ""


def normalize_agency(agency, title="", link=""):
    s = clean(agency)
    low = s.lower()
    if ("icssr" in low or "social science" in low) and ("adbi" in low or "asian development bank" in low):
        return "ICSSR & ADBI"
    if ("dst" in low or "science & technology" in low or "science and technology" in low) and ("snsf" in low or "swiss" in low or "switzerland" in low):
        return "DST-SNSF"
    aliases = [
        ("swiss national science foundation", "DST-SNSF"),
        ("snsf", "DST-SNSF"),
        ("biotechnology industry research assistance council", "BIRAC"),
        ("indian council of medical research", "ICMR"),
        ("indian council of social science research", "ICSSR"),
        ("anusandhan national research foundation", "ANRF"),
        ("indo-german science and technology centre", "IGSTC"),
        ("department of biotechnology", "DBT"),
        ("department of science & technology", "DST"),
        ("department of science and technology", "DST"),
        ("defence research and development organisation", "DRDO"),
        ("defence research and development organization", "DRDO"),
        ("european molecular biology organization", "EMBO"),
        ("european molecular biology organisation", "EMBO"),
        ("ministry of steel", "Ministry of Steel"),
        ("igstc", "IGSTC"),
        ("embo", "EMBO"),
        ("nbhm", "NBHM"),
        ("brns", "BRNS"),
        ("anrf", "ANRF"),
        ("birac", "BIRAC"),
        ("icmr", "ICMR"),
        ("icssr", "ICSSR"),
        ("adbi", "ADBI"),
        ("drdo", "DRDO"),
        ("dst", "DST"),
        ("dbt", "DBT"),
        ("csir", "CSIR"),
        ("meity", "MeitY"),
        ("mnre", "MNRE"),
        ("cefipra", "CEFIPRA"),
        ("ugc", "UGC"),
        ("aicte", "AICTE"),
    ]
    for key, val in aliases:
        if key in low:
            return val
    m = re.search(r"\(([A-Z][A-Z0-9&./-]{1,12})\)", s)
    if m:
        return m.group(1)
    if not s or s == "—" or len(s) > 120:
        inferred = infer_agency(title, link)
        if inferred:
            return inferred
    inferred = infer_agency(s, "")
    if inferred and (not s or len(s) > 60):
        return inferred
    return s[:60] if s else (infer_agency(title, link) or "—")


def is_agency_like(text):
    t = clean(text)
    low = t.lower()
    if not t or len(low) > 180:
        return False
    if "icssr" in low and ("adbi" in low or "asian development bank" in low):
        return True
    if ("dst" in low or "science" in low) and ("snsf" in low or "swiss" in low):
        return True
    keywords = [
        "agency", "council", "department", "ministry", "foundation",
        "organization", "organisation", "commission", "board", "institute",
        "birac", "icmr", "icssr", "anrf", "dst", "dbt", "drdo", "csir",
        "embo", "igstc", "nbhm", "brns", "meity", "mnre", "adbi", "snsf",
        "steel", "science and technology", "biotechnology", "medical research",
        "social science", "defence research", "atomic energy"
    ]
    if any(k in low for k in keywords):
        if len(low) <= 110:
            return True
    return False


def extract_urls(text):
    s = str(text or "")
    urls = re.findall(r"https?://[^\s<>)\]\"']+", s)
    urls += re.findall(r"\[[^\]]*\]\(([^)\s]+)\)", s)
    urls += re.findall(r"href=[\"']([^\"']+)[\"']", s, flags=re.I)
    out = []
    for u in urls:
        u = u.rstrip(".,;)]")
        if u.startswith("http"):
            out.append(u)
        elif u.startswith("/"):
            out.append(urljoin(BITMESRA_BASE, u))
    return out


def parse_deadline(raw):
    s = clean(raw)
    if not s:
        return None, None
    if ROLLING_RE.search(s):
        return "rolling", None
    if CLOSED_RE.search(s):
        return None, None
    s2 = re.sub(r"^(deadline|last date|closing date|due date|closing|apply by)\s*[:\-]?\s*", "", s, flags=re.I).strip()
    s2 = re.sub(r"(\d{1,2})(st|nd|rd|th)\b", r"\1", s2, flags=re.I)
    s2 = re.sub(r"(\d{1,2})-([A-Za-z]{3,9})-(\d{4})", r"\1 \2 \3", s2)

    m = re.search(r"Date\((\d{4}),(\d{1,2}),(\d{1,2})\)", s2)
    if m:
        try:
            return "date", date(int(m.group(1)), int(m.group(2)) + 1, int(m.group(3))).isoformat()
        except Exception:
            pass

    m = re.search(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})", s2)
    if m:
        try:
            return "date", date(int(m.group(1)), int(m.group(2)), int(m.group(3))).isoformat()
        except Exception:
            pass

    m = re.search(r"(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})", s2)
    if m:
        d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if mo > 12:
            d, mo = mo, d
        try:
            return "date", date(y, mo, d).isoformat()
        except Exception:
            pass

    for fmt in ("%d %b %Y", "%d %B %Y", "%b %d %Y", "%B %d %Y"):
        try:
            dt = datetime.strptime(s2, fmt).date()
            if 2024 <= dt.year <= 2040:
                return "date", dt.isoformat()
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


# ---------------- IIT Dharwad ----------------

def parse_dharwad_rows(rows):
    out = []
    for r in rows:
        if not isinstance(r, dict):
            continue
        d = {clean(k).lower(): clean(v) for k, v in r.items()}
        scheme = clean_scheme_title(d.get("scheme") or d.get("title") or d.get("name") or "")
        raw_agency = d.get("agnecy") or d.get("agency") or d.get("sponsor") or ""
        raw_dl = d.get("deadline") or d.get("last date") or ""
        urls = extract_urls(d.get("link") or d.get("url") or "")
        link = urls[0] if urls else ""
        if not scheme:
            continue
        kind, iso = parse_deadline(raw_dl)
        if kind == "rolling":
            deadline = "Rolling"
        elif kind == "date" and is_future_iso(iso):
            deadline = iso
        else:
            continue
        agency = normalize_agency(raw_agency, scheme, link)
        out.append({"Scheme": scheme, "Agency": agency or "—", "Deadline": deadline, "Link": link})
    print(f"Dharwad active/rolling calls: {len(out)}")
    return out


def fetch_dharwad():
    try:
        data = json.loads(get(DHARWAD_JSON))
        if isinstance(data, list) and data:
            return parse_dharwad_rows(data)
    except Exception as e:
        print("Dharwad JSON failed:", e)
    try:
        rows = list(csv.DictReader(io.StringIO(get(DHARWAD_CSV))))
        if rows:
            return parse_dharwad_rows(rows)
    except Exception as e:
        print("Dharwad CSV failed:", e)
    print("Dharwad active/rolling calls: 0")
    return []


# ---------------- BIT Mesra (Jina) ----------------

def parse_bitmesra_rows(rows):
    if not rows or len(rows) < 2:
        return []
    header_idx = 0
    for i, row in enumerate(rows[:8]):
        joined = " ".join(clean(c.get("text", "")).lower() for c in row)
        if sum(1 for kw in ["agency", "deadline", "last date", "scheme", "title", "link", "call", "proposal"] if kw in joined) >= 2:
            header_idx = i
            break
    headers = [clean(c.get("text", "")).lower() for c in rows[header_idx]]

    def find_col(include, exclude=()):
        for i, h in enumerate(headers):
            if any(ex in h for ex in exclude):
                continue
            if any(k in h for k in include):
                return i
        return None

    a_col = find_col(["agency", "sponsor", "funder", "department", "ministry", "organization", "organisation"])
    d_col = find_col(["last date", "deadline", "closing", "due", "date"])
    s_col = find_col(
        ["scheme", "title", "proposal", "call", "programme", "program", "subject", "topic"],
        exclude=["agency", "sponsor", "funder", "department", "ministry", "organization", "organisation", "date", "deadline", "last", "closing", "link", "url", "apply"],
    )
    l_col = find_col(["link", "url", "apply", "details", "notification", "view", "download", "pdf", "document", "click", "form"])

    out = []
    for row in rows[header_idx + 1:]:
        cells = [strip_markdown(c.get("text", "")) for c in row]
        if not any(cells):
            continue
        joined = " ".join(cells)
        if CLOSED_RE.search(joined):
            continue
        kind, iso = None, None
        if d_col is not None and d_col < len(cells):
            kind, iso = parse_deadline(cells[d_col])
        if kind is None:
            for c in cells:
                kind, iso = parse_deadline(c)
                if kind:
                    break
        if kind == "rolling":
            deadline = "Rolling"
        elif kind == "date" and is_future_iso(iso):
            deadline = iso
        else:
            continue
        agency_raw = ""
        if a_col is not None and a_col < len(cells):
            agency_raw = cells[a_col]
            if not is_agency_like(agency_raw):
                agency_raw = ""
        if not agency_raw:
            for c in cells:
                if c and is_agency_like(c):
                    agency_raw = c
                    break
        scheme_raw = cells[s_col] if s_col is not None and s_col < len(cells) else ""
        scheme = clean_scheme_title(scheme_raw)
        if not scheme or BAD_TITLE_RE.search(scheme):
            candidates = []
            for idx, c in enumerate(cells):
                if idx in {a_col, d_col, l_col}:
                    continue
                if not c or len(c) < 10:
                    continue
                if BAD_TITLE_RE.search(c) or parse_deadline(c)[0] or is_agency_like(c):
                    continue
                cleaned = clean_scheme_title(c)
                if cleaned and not BAD_TITLE_RE.search(cleaned):
                    candidates.append((len(cleaned), cleaned))
            if candidates:
                candidates.sort(reverse=True)
                scheme = candidates[0][1]
        if not scheme or BAD_TITLE_RE.search(scheme):
            continue
        link = ""
        if l_col is not None and l_col < len(row):
            urls = row[l_col].get("urls") or []
            if urls:
                link = urls[0]
        if not link:
            for cobj in row:
                urls = cobj.get("urls") or []
                if urls:
                    link = urls[0]
                    break
        if not link:
            urls = extract_urls(joined)
            if urls:
                link = urls[0]
        agency = normalize_agency(agency_raw, scheme, link)
        out.append({"Scheme": scheme, "Agency": agency or "—", "Deadline": deadline, "Link": link})
    print(f"BIT Mesra active/rolling calls: {len(out)}")
    return out


def fetch_bitmesra():
    try:
        text = get(BITMESRA_JINA, timeout=60)
    except Exception as e:
        print("Jina failed:", e)
        return []
    lines = text.splitlines()
    out = []
    i = 0
    while i < len(lines) - 1:
        if "|" in lines[i] and re.match(r"^\s*\|?\s*:?-{2,}", lines[i + 1]):
            def split_row(line):
                return [strip_markdown(c) for c in line.strip().strip("|").split("|")]
            header = split_row(lines[i])
            table_cells = [[{"text": h, "urls": extract_urls(h)} for h in header]]
            j = i + 2
            while j < len(lines) and "|" in lines[j] and lines[j].strip():
                if re.match(r"^\s*\|?\s*:?-{2,}", lines[j]):
                    j += 1
                    continue
                cells = split_row(lines[j])
                row_urls = extract_urls(lines[j])
                if not row_urls and j + 1 < len(lines):
                    row_urls = extract_urls(lines[j + 1])
                row_objs = [{"text": c, "urls": extract_urls(c) or row_urls} for c in cells]
                table_cells.append(row_objs)
                j += 1
            if len(table_cells) >= 2:
                out.extend(parse_bitmesra_rows(table_cells))
            i = j
        else:
            i += 1
    return out


# ---------------- Dedupe ----------------

STOP_WORDS = {
    "call", "for", "proposal", "proposals", "research", "scheme", "programme",
    "program", "under", "the", "of", "and", "in", "to", "on", "a", "an", "by",
    "with", "from", "at"
}


def core_title(title):
    t = norm(title)
    t = re.sub(r"\([^)]*\)", " ", t)
    words = [w for w in t.split() if w not in STOP_WORDS]
    return " ".join(words).strip()


def is_duplicate_title(t1, t2):
    if not t1 or not t2:
        return False
    if t1 == t2:
        return True
    if len(t1) >= 15 and len(t2) >= 15 and (t1 in t2 or t2 in t1):
        return True
    return False


def dedupe(records):
    result = []
    for r in records:
        dup_idx = -1
        r_key = core_title(r["Scheme"])
        r_norm = norm(r["Scheme"])
        r_link = r["Link"].lower()
        for idx, old in enumerate(result):
            old_key = core_title(old["Scheme"])
            old_norm = norm(old["Scheme"])
            old_link = old["Link"].lower()
            same_agency = norm(old["Agency"]) == norm(r["Agency"]) or old["Agency"] == "—" or r["Agency"] == "—"
            same_link = bool(r_link and old_link and len(r_link) > 30 and r_link == old_link)
            if same_link or (same_agency and (is_duplicate_title(r_key, old_key) or is_duplicate_title(r_norm, old_norm))):
                dup_idx = idx
                break
        if dup_idx == -1:
            result.append(r)
        else:
            old = result[dup_idx]
            if old["Agency"] == "—" and r["Agency"] != "—":
                old["Agency"] = r["Agency"]
            if not old["Link"] and r["Link"]:
                old["Link"] = r["Link"]
            if len(r["Scheme"]) < len(old["Scheme"]) and len(r["Scheme"]) >= 12:
                old["Scheme"] = r["Scheme"]
            if old["Deadline"] == "Rolling" and r["Deadline"] != "Rolling":
                old["Deadline"] = r["Deadline"]
            elif r["Deadline"] != "Rolling" and old["Deadline"] != "Rolling" and r["Deadline"] < old["Deadline"]:
                old["Deadline"] = r["Deadline"]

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
