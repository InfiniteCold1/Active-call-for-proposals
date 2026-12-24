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


def get(url, timeout=45):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8-sig", errors="ignore")


def clean(s):
    return re.sub(r"\s+", " ", str(s or "")).strip()


def norm(s):
    return re.sub(r"[^a-z0-9]+", " ", clean(s).lower()).strip()


def parse_deadline(raw):
    """
    返回 ("rolling", None) / ("date", "YYYY-MM-DD") / (None, None)
    支持多种日期格式，包括 "30 Dec 2026"、"21 Jan 2027"、"Date(2026,11,30)" 等。
    """
    s = clean(raw)
    if not s:
        return None, None
    if ROLLING_RE.search(s):
        return "rolling", None
    if CLOSED_RE.search(s):
        return None, None

    # 去除前缀标签
    s2 = re.sub(
        r"^(deadline|last date|closing date|due date|closing|apply by)\s*[:\-]?\s*",
        "", s, flags=re.I
    ).strip()

    # 处理 "31st March 2026" → "31 March 2026"
    s2 = re.sub(r"(\d{1,2})(st|nd|rd|th)\b", r"\1", s2, flags=re.I)

    # 处理 "30-Dec-2026" → "30 Dec 2026"
    s2 = re.sub(r"(\d{1,2})-([A-Za-z]{3,9})-(\d{4})", r"\1 \2 \3", s2)

    # 1) Google Sheets Date(YYYY, M, D) — 月份是 0-based
    m = re.search(r"Date\((\d{4}),(\d{1,2}),(\d{1,2})\)", s2)
    if m:
        try:
            return "date", date(int(m.group(1)), int(m.group(2)) + 1, int(m.group(3))).isoformat()
        except Exception:
            pass

    # 2) ISO YYYY-MM-DD
    m = re.search(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})", s2)
    if m:
        try:
            return "date", date(int(m.group(1)), int(m.group(2)), int(m.group(3))).isoformat()
        except Exception:
            pass

    # 3) DD-MM-YYYY / DD/MM/YYYY
    m = re.search(r"(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})", s2)
    if m:
        d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        if mo > 12:
            d, mo = mo, d
        try:
            return "date", date(y, mo, d).isoformat()
        except Exception:
            pass

    # 4) "30 Dec 2026" / "30 December 2026"
    m = re.search(r"(\d{1,2})\s+([A-Za-z]{3,9}),?\s+(\d{4})", s2)
    if m:
        for fmt in ("%d %b %Y", "%d %B %Y"):
            try:
                dt = datetime.strptime(f"{m.group(1)} {m.group(2)} {m.group(3)}", fmt).date()
                if 2024 <= dt.year <= 2040:
                    return "date", dt.isoformat()
            except Exception:
                pass

    # 5) "Dec 30, 2026" / "December 30 2026"
    m = re.search(r"([A-Za-z]{3,9})\s+(\d{1,2}),?\s+(\d{4})", s2)
    if m:
        for fmt in ("%b %d %Y", "%B %d %Y"):
            try:
                dt = datetime.strptime(f"{m.group(1)} {m.group(2)} {m.group(3)}", fmt).date()
                if 2024 <= dt.year <= 2040:
                    return "date", dt.isoformat()
            except Exception:
                pass

    # 6) "July 31, 2024" 这种带逗号的月份格式，兜底再试一次
    for fmt in ("%B %d, %Y", "%b %d, %Y"):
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

def fetch_dharwad():
    out = []
    try:
        data = json.loads(get(DHARWAD_JSON))
        rows = data if isinstance(data, list) else []
    except Exception:
        rows = []
        try:
            rows = list(csv.DictReader(io.StringIO(get(DHARWAD_CSV))))
        except Exception:
            pass

    for r in rows:
        if not isinstance(r, dict):
            continue
        d = {clean(k).lower(): clean(v) for k, v in r.items()}
        scheme = d.get("scheme") or d.get("title") or ""
        raw_agency = d.get("agnecy") or d.get("agency") or ""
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
            "Agency": raw_agency or "—",
            "Deadline": deadline,
            "Link": link,
        })
    print(f"Dharwad active/rolling: {len(out)}")
    return out


# ---------------- BIT Mesra (Jina) ----------------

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
                return [clean(c) for c in line.strip().strip("|").split("|")]

            header = [h.lower() for h in split_row(lines[i])]
            j = i + 2

            # 找到 agency / deadline / scheme / link 列
            def find_col(include, exclude=()):
                for idx, h in enumerate(header):
                    if any(ex in h for ex in exclude):
                        continue
                    if any(k in h for k in include):
                        return idx
                return None

            a_col = find_col(["agency", "sponsor", "funder", "department", "ministry"])
            d_col = find_col(["last date", "deadline", "closing", "due", "date"])
            s_col = find_col(["scheme", "title", "proposal", "call", "programme", "program", "subject", "topic"],
                             exclude=["agency", "sponsor", "funder", "department", "ministry", "date", "deadline", "link", "url", "apply"])
            l_col = find_col(["link", "url", "apply", "details", "notification", "view", "download", "pdf"])

            while j < len(lines) and "|" in lines[j] and lines[j].strip():
                if re.match(r"^\s*\|?\s*:?-{2,}", lines[j]):
                    j += 1
                    continue
                cells = split_row(lines[j])
                joined = " ".join(cells)
                if CLOSED_RE.search(joined):
                    j += 1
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
                    j += 1
                    continue

                agency = cells[a_col] if a_col is not None and a_col < len(cells) else ""
                scheme = cells[s_col] if s_col is not None and s_col < len(cells) else ""
                if not scheme or len(scheme) < 10:
                    # 如果没有明确的 scheme 列，选最长的描述性单元格
                    candidates = [c for c in cells if c and len(c) > 15 and not parse_deadline(c)[0]]
                    if candidates:
                        scheme = max(candidates, key=len)

                link = ""
                if l_col is not None and l_col < len(cells):
                    urls = re.findall(r"https?://[^\s<>)\]\"']+", cells[l_col])
                    if urls:
                        link = urls[0]

                out.append({
                    "Scheme": scheme,
                    "Agency": agency or "—",
                    "Deadline": deadline,
                    "Link": link,
                })
                j += 1
            i = j
        else:
            i += 1

    print(f"BIT Mesra active/rolling: {len(out)}")
    return out


def dedupe(records):
    # 简单的基于标题的粗略去重
    seen = set()
    result = []
    for r in records:
        key = norm(r["Scheme"])[:60]
        if key in seen:
            continue
        seen.add(key)
        result.append(r)
    return result


def main():
    dharwad = fetch_dharwad()
    bitmesra = fetch_bitmesra()
    merged = dedupe(dharwad + bitmesra)

    # 排序：先带日期的（按日期升序），再 Rolling
    def sort_key(x):
        is_rolling = 1 if x["Deadline"] == "Rolling" else 0
        return (is_rolling, x["Deadline"] if not is_rolling else "", x["Scheme"].lower())

    merged.sort(key=sort_key)

    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(merged, f, indent=2, ensure_ascii=False)

    print(f"Wrote {len(merged)} unique active/rolling calls to {OUT}")


if __name__ == "__main__":
    main()
