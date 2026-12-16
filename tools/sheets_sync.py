"""Turn the team's Google Sheets into dashboard data.

Usage: python3 tools/sheets_sync.py content_calendar.xlsx marketing_scorecard.xlsx out.json

content_calendar.xlsx  = "Content Calendar" (tabs "KPI Dashboard" and "NEW Angie's Content Calendar")
marketing_scorecard.xlsx = "MRG - Marketing Scorecard.xlsx" (tabs "Marketing Scorecard", "30-60-90 Checklist")
Writes {"updated", "kpi", "score", "checklist", "cal"} to out.json. Needs openpyxl.
"""
import json, re, sys, datetime as dt
import openpyxl

def sheet(wb, *names):
    norm = lambda s: re.sub(r"[^a-z0-9]", "", s.lower())
    want = [norm(n) for n in names]
    for ws in wb.worksheets:
        if norm(ws.title) in want:
            return ws
    for ws in wb.worksheets:
        if any(w in norm(ws.title) for w in want):
            return ws
    return None

def txt(v):
    if v is None: return ""
    if isinstance(v, float) and v.is_integer(): v = int(v)
    return str(v).strip()

def num(v):
    if isinstance(v, (int, float)) and not isinstance(v, bool): return v
    return None

def find(ws, label):
    for row in ws.iter_rows():
        for c in row:
            if isinstance(c.value, str) and c.value.strip().upper().startswith(label.upper()):
                return c
    return None

# ---------- KPI Dashboard ----------
def kpi(wb):
    ws = sheet(wb, "KPI Dashboard")
    if not ws: return None
    out = {"totals": {}, "months": [], "platforms": []}
    for lab, key in (("TOTAL SCHEDULED", "scheduled"), ("COMPLETED", "done"), ("OVERALL COMPLETION", "rate"), ("PENDING CONTENT", "pending")):
        c = find(ws, lab)
        if c: out["totals"][key] = num(ws.cell(c.row + 1, c.column).value)
    def table(title, cols):
        c = find(ws, title)
        if not c: return []
        rows, r = [], c.row + 2
        while r <= ws.max_row:
            first = ws.cell(r, c.column).value
            if first in (None, "") or (isinstance(first, str) and first.upper().startswith("TOTAL")): break
            rows.append([ws.cell(r, c.column + i).value for i in range(cols)])
            r += 1
        return rows
    for m in table("MONTHLY EXECUTION", 7):
        name = m[0].strftime("%B %Y") if isinstance(m[0], dt.datetime) else txt(m[0])
        start = m[1].strftime("%Y-%m-%d") if isinstance(m[1], dt.datetime) else ""
        out["months"].append({"m": name, "start": start, "sched": num(m[3]) or 0, "done": num(m[4]) or 0, "pend": num(m[5]) or 0, "rate": num(m[6]) or 0})
    for p in table("SOCIAL MEDIA PLATFORM", 5):
        out["platforms"].append({"p": re.sub(r"^[^A-Za-z]+", "", txt(p[0])).strip(), "sched": num(p[1]) or 0, "done": num(p[2]) or 0, "pend": num(p[3]) or 0, "rate": num(p[4]) or 0})
    return out

# ---------- Content calendar grid ----------
ICONS = [("📸", "Instagram"), ("👤", "Facebook"), ("🎵", "TikTok"), ("▶", "YouTube"), ("💼", "LinkedIn"), ("🌎", "Google"), ("🎥", "Reel")]
def cal(wb):
    ws = sheet(wb, "NEW Angie's Content Calendar", "NEW Angies Content Calendar")
    if not ws: return []
    seen, items = set(), []
    block_month, day_cols = None, []
    for r in range(1, ws.max_row + 1):
        row = [ws.cell(r, c).value for c in range(1, ws.max_column + 1)]
        dates = [(i, v) for i, v in enumerate(row) if isinstance(v, dt.datetime)]
        if len(dates) == 1 and dates[0][1].day == 1 and len([v for v in row if v not in (None, "")]) == 1:
            block_month = (dates[0][1].year, dates[0][1].month); day_cols = []; continue
        if len(dates) >= 5:
            day_cols = dates
            if block_month is None: block_month = (dates[-1][1].year, dates[-1][1].month)
            continue
        if not day_cols: continue
        for i, d in day_cols:
            text = txt(row[i + 1]) if i + 1 < len(row) else ""
            if not text: continue
            if block_month and (d.year, d.month) != block_month: continue
            done = row[i] is True or txt(row[i]).upper() == "TRUE"
            plats = [name for icon, name in ICONS if icon in text]
            clean = re.sub(r"[\U0001F300-\U0001FAFF☀-➿️▶]", "", text)
            clean = "\n".join(l.strip() for l in clean.splitlines() if l.strip())
            key = (d.strftime("%Y-%m-%d"), clean)
            if not clean or key in seen: continue
            seen.add(key)
            items.append({"d": key[0], "t": clean, "done": done, "pl": plats})
    items.sort(key=lambda x: x["d"])
    return items

# ---------- Marketing scorecard ----------
MET = [("views", r"views?"), ("reach", r"(?:reach|viewers|viwers)"), ("inter", r"content interactions?"), ("clicks", r"link clicks?"), ("visits", r"profile visits?"), ("follows", r"followers?")]
def parse_num(s):
    s = s.replace(",", "").strip()
    m = re.match(r"([\d.]+)\s*([kKmM]?)", s)
    if not m: return None
    v = float(m.group(1)) * {"": 1, "k": 1e3, "m": 1e6}[m.group(2).lower()]
    return int(round(v))
def metrics(text):
    out = {}
    for line in txt(text).replace('"', "").splitlines():
        for key, pat in MET:
            m = re.match(r"\s*([\d.,]+\s*[kKmM]?)\s+" + pat + r"\b", line)
            if m and key not in out:
                out[key] = parse_num(m.group(1)); break
    return out
COLS = {"week": "week of", "reelG": "reel goal", "reel": "reels posted", "carG": "carousels goal", "car": "carousels posted", "ttG": "tiktok goal", "tt": "tiktok posted",
        "liG": "linked-in post goal", "li": "linked-in post posted", "gG": "google post goal", "g": "google post posted", "fbG": "fb homesforsale post goal", "fb": "fb homesforsale post posted",
        "ytG": "youtube channel", "yt": "youtube posted", "fbM": "professional dashboard", "igM": "weekly recap", "igMonth": "monthly instagram", "gMonth": "monthly google",
        "email": "weekly email", "news": "newsletter sent", "goal": "total post goal", "total": "total posts", "pillars": "content pillars followed", "missing": "missing pillar",
        "offbrand": "off-brand", "dms": "dms initiated", "leads": "leads captured", "top": "top performing", "notes": "notes", "blockers": "blockers", "maria": "maria notes"}
def score(wb):
    ws = sheet(wb, "Marketing Scorecard")
    if not ws: return None
    hdr = None
    for r in range(1, 15):
        if txt(ws.cell(r, 1).value).lower().startswith("week of"): hdr = r; break
    if not hdr: return None
    col = {}
    for c in range(1, ws.max_column + 1):
        h = txt(ws.cell(hdr, c).value).lower()
        for k, lab in COLS.items():
            if k not in col and h.startswith(lab): col[k] = c
    weeks = []
    for r in range(hdr + 1, ws.max_row + 1):
        wk = txt(ws.cell(r, 1).value)
        if not wk: continue
        w = {}
        for k, c in col.items():
            v = ws.cell(r, c).value
            w[k] = v if isinstance(v, (int, float)) and not isinstance(v, bool) else txt(v)
        w["fbM"], w["fbRaw"] = metrics(w.get("fbM", "")), txt(w.get("fbM", ""))
        w["igM"], w["igRaw"] = metrics(w.get("igM", "")), txt(w.get("igM", ""))
        w["dmCount"] = sum(len([n for n in re.split(r"[,\n]", re.sub(r"^[A-Za-z]{2,3}:\s*", "", line)) if n.strip()]) for line in txt(w.get("dms", "")).splitlines() if line.strip())
        weeks.append(w)
    return weeks
def checklist(wb):
    ws = sheet(wb, "30-60-90 Checklist")
    if not ws: return []
    hdr = find(ws, "Milestone")
    if not hdr: return []
    out = []
    for r in range(hdr.row + 1, ws.max_row + 1):
        m = txt(ws.cell(r, hdr.column).value)
        if not m: continue
        d = ws.cell(r, hdr.column + 1).value
        out.append({"wk": txt(ws.cell(r, hdr.column - 1).value), "m": m, "done": d is True or txt(d).lower() in ("true", "yes", "y", "done", "✓", "✔", "x")})
    return out

def cc_rows(wb, first=270, last=420, cols=20):
    """Rows A270:T420 of the "Content Calendar" tab, written the way Google Sheets
    shows them (day numbers, "December 2026", TRUE/FALSE), for the Content board and calendar."""
    if "Content Calendar" not in wb.sheetnames:
        return []
    ws = wb["Content Calendar"]
    rows = []
    for r in range(first, last + 1):
        row = []
        for c in range(1, cols + 1):
            cell = ws.cell(r, c); v = cell.value; f = (cell.number_format or "").lower()
            if v is None: row.append("")
            elif isinstance(v, bool): row.append("TRUE" if v else "FALSE")
            elif isinstance(v, (dt.datetime, dt.date)):
                if "mmmm" in f: row.append(v.strftime("%B %Y"))
                elif f.strip() in ("d", "dd"): row.append(str(v.day))
                else: row.append(f"{v.month}/{v.day}/{v.year}")
            elif isinstance(v, float) and v.is_integer(): row.append(str(int(v)))
            else: row.append(str(v))
        while row and row[-1] == "": row.pop()
        rows.append(row)
    return rows

if __name__ == "__main__":
    cc = openpyxl.load_workbook(sys.argv[1], data_only=True)
    sc = openpyxl.load_workbook(sys.argv[2], data_only=True)
    res = {"updated": dt.datetime.now(dt.timezone.utc).isoformat(timespec="minutes"), "kpi": kpi(cc), "cal": cal(cc), "score": score(sc), "checklist": checklist(sc), "ccRows": cc_rows(cc)}
    json.dump(res, open(sys.argv[3], "w"), ensure_ascii=False)
    print("kpi months", len((res["kpi"] or {}).get("months", [])), "| calendar items", len(res["cal"]), "| scorecard weeks", len(res["score"] or []), "| checklist", len(res["checklist"]), "| content calendar rows", len(res["ccRows"]))
