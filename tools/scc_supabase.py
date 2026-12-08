"""Reel worker helper for the GitHub site's Develop page (Supabase backend).

Lives in C:\\Users\\Usuario\\MRG-Reels\\tools. Reads settings from ..\\supabase.env:
  SB_URL=https://gacavjhunnodylajcnkg.supabase.co
  SB_KEY=<publishable key>
  SB_EMAIL=marketing@mariarochagroup.com
  SB_PASSWORD=<team password>
Standard library only. Every command prints JSON.

Commands
  pending                     jobs (not done) + unhandled messages from the team
  job <id>                    one job with its whole chat
  lock <id> <status>          lock 45 min, set status, needs_user=false
  unlock <id>                 lock_until=0
  update <id> <json>          patch the job; <json> is a JSON string or @file.json (snake_case columns:
                              status, status_text, needs_user, storyboard, video_path, files, lock_until)
  download <id> <outdir>      download every clip (joins its 45 MB pieces), check sizes; add --delete-parts to
                              remove the pieces from storage afterwards and record local paths on the job
  upload <id> <file> [name]   upload a file (max 50 MB) to out/<id>/<name>; prints its storage path
  msg <id> <text>             post a chat reply from Claude
  handled <msg_id> ...        mark team messages as handled
  delete <path> ...           delete storage objects (paths as stored, e.g. out/<id>/x.jpg)
  list <prefix>               list storage objects under a prefix (raw/, out/)
  progress <id> <text> [--done]  show a live progress line on the page: marks earlier steps done and this one
                              in progress (--done marks it finished too); --reset starts a new list
  cleanup                     delete leftover raw pieces of jobs that are done
  haswork                     prints {"work": true|false}: unhandled team messages or requested/approved jobs not locked
"""
import json, os, sys, time, urllib.request, urllib.error, urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))

def env():
    cfg = {}
    for p in (os.path.join(HERE, "..", "supabase.env"), os.path.join(HERE, "supabase.env")):
        if os.path.exists(p):
            for line in open(p, encoding="utf-8"):
                if "=" in line and not line.strip().startswith("#"):
                    k, v = line.strip().split("=", 1)
                    cfg[k.strip()] = v.strip()
            break
    for k in ("SB_URL", "SB_KEY", "SB_EMAIL", "SB_PASSWORD"):
        cfg[k] = os.environ.get(k, cfg.get(k, ""))
        if not cfg[k]:
            die(f"missing {k} in supabase.env")
    return cfg

def die(msg):
    print(json.dumps({"ok": False, "error": msg}))
    sys.exit(1)

CFG = None
TOKEN = None

def req(method, path, body=None, headers=None, raw=False, auth=True, timeout=300):
    url = CFG["SB_URL"].rstrip("/") + path
    h = {"apikey": CFG["SB_KEY"]}
    if auth:
        h["Authorization"] = "Bearer " + TOKEN
    data = None
    if body is not None:
        if isinstance(body, (bytes, bytearray)):
            data = bytes(body)
        else:
            data = json.dumps(body).encode()
            h["Content-Type"] = "application/json"
    h.update(headers or {})
    r = urllib.request.Request(url, data=data, method=method, headers=h)
    for attempt in range(3):
        try:
            with urllib.request.urlopen(r, timeout=timeout) as resp:
                out = resp.read()
                if raw:
                    return out
                return json.loads(out) if out else None
        except urllib.error.HTTPError as e:
            msg = e.read().decode(errors="replace")[:500]
            if e.code >= 500 and attempt < 2:
                time.sleep(3); continue
            die(f"{method} {path} -> {e.code}: {msg}")
        except urllib.error.URLError as e:
            if attempt < 2:
                time.sleep(3); continue
            die(f"{method} {path} -> network error: {e}")

def login():
    global TOKEN
    r = req("POST", "/auth/v1/token?grant_type=password", {"email": CFG["SB_EMAIL"], "password": CFG["SB_PASSWORD"]}, auth=False)
    TOKEN = r["access_token"]

now = lambda: int(time.time() * 1000)
def q(v): return urllib.parse.quote(str(v), safe="")

def get_job(jid):
    rows = req("GET", f"/rest/v1/video_jobs?id=eq.{q(jid)}&select=*")
    if not rows:
        die("job not found: " + jid)
    return rows[0]

def patch(jid, data):
    data = dict(data); data["updated"] = now()
    return req("PATCH", f"/rest/v1/video_jobs?id=eq.{q(jid)}", data, {"Prefer": "return=representation"})

def obj_path(p): return "/".join(q(s) for s in p.split("/"))

def main():
    global CFG
    a = sys.argv[1:]
    if not a:
        print(__doc__); return
    CFG = env(); login()
    cmd = a[0]
    if cmd == "pending":
        jobs = req("GET", "/rest/v1/video_jobs?status=neq.done&select=id,acc,title,status,due,needs_user,lock_until,created,updated&order=created.asc")
        msgs = req("GET", "/rest/v1/video_msgs?sender=eq.you&handled=eq.false&select=*&order=created.asc")
        t = now()
        for j in jobs:
            j["locked"] = (j.get("lock_until") or 0) > t
        print(json.dumps({"ok": True, "now": t, "jobs": jobs, "msgs": msgs}, ensure_ascii=False))
    elif cmd == "job":
        j = get_job(a[1])
        j["chat"] = req("GET", f"/rest/v1/video_msgs?job_id=eq.{q(a[1])}&select=*&order=created.asc")
        print(json.dumps({"ok": True, "job": j}, ensure_ascii=False))
    elif cmd == "lock":
        status = a[2] if len(a) > 2 else "working"
        patch(a[1], {"lock_until": now() + 45 * 60 * 1000, "status": status, "needs_user": False})
        print(json.dumps({"ok": True}))
    elif cmd == "unlock":
        patch(a[1], {"lock_until": 0}); print(json.dumps({"ok": True}))
    elif cmd == "update":
        s = a[2]
        data = json.load(open(s[1:], encoding="utf-8")) if s.startswith("@") else json.loads(s)
        r = patch(a[1], data); print(json.dumps({"ok": True, "job": r[0] if r else None}, ensure_ascii=False))
    elif cmd == "download":
        j = get_job(a[1]); outdir = a[2]; os.makedirs(outdir, exist_ok=True)
        dele = "--delete-parts" in a
        files, done = j.get("files") or [], []
        for f in files:
            dest = os.path.join(outdir, os.path.basename(f["name"]))
            if not f.get("parts") and f.get("local") and os.path.exists(f["local"]):
                done.append({"name": f["name"], "path": f["local"], "size": os.path.getsize(f["local"])}); continue
            with open(dest, "wb") as out:
                for p in f.get("parts") or []:
                    out.write(req("GET", "/storage/v1/object/authenticated/scc/" + obj_path(p), raw=True, timeout=900))
            size = os.path.getsize(dest)
            if size != int(f["size"]):
                die(f"size mismatch for {f['name']}: got {size}, expected {f['size']}")
            done.append({"name": f["name"], "path": dest, "size": size})
        if dele:
            parts = [p for f in files for p in (f.get("parts") or [])]
            if parts:
                req("DELETE", "/storage/v1/object/scc", {"prefixes": parts})
            newf = []
            for f, d in zip(files, done):
                g = dict(f); g["parts"] = []; g["local"] = d["path"]; newf.append(g)
            patch(a[1], {"files": newf})
        print(json.dumps({"ok": True, "files": done}, ensure_ascii=False))
    elif cmd == "upload":
        src = a[2]; name = a[3] if len(a) > 3 else os.path.basename(src)
        if os.path.getsize(src) > 50 * 1048576:
            die("file over 50 MB; compress it first")
        ext = os.path.splitext(name)[1].lower()
        ctype = {".mp4": "video/mp4", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".webm": "video/webm"}.get(ext, "application/octet-stream")
        path = f"out/{a[1]}/{name}"
        req("POST", "/storage/v1/object/scc/" + obj_path(path), open(src, "rb").read(), {"Content-Type": ctype, "x-upsert": "true"}, timeout=900)
        print(json.dumps({"ok": True, "path": path}))
    elif cmd == "msg":
        j = get_job(a[1])
        r = req("POST", "/rest/v1/video_msgs", {"job_id": a[1], "acc": j.get("acc"), "sender": "claude", "text": " ".join(a[2:]), "handled": True, "created": now()}, {"Prefer": "return=representation"})
        print(json.dumps({"ok": True, "id": r[0]["id"]}))
    elif cmd == "handled":
        for mid in a[1:]:
            req("PATCH", f"/rest/v1/video_msgs?id=eq.{q(mid)}", {"handled": True})
        print(json.dumps({"ok": True}))
    elif cmd == "delete":
        req("DELETE", "/storage/v1/object/scc", {"prefixes": a[1:]}); print(json.dumps({"ok": True}))
    elif cmd == "list":
        r = req("POST", "/storage/v1/object/list/scc", {"prefix": a[1] if len(a) > 1 else "", "limit": 1000})
        print(json.dumps({"ok": True, "items": r}, ensure_ascii=False))
    elif cmd == "progress":
        flags = [x for x in a[2:] if x.startswith("--")]
        text = " ".join(x for x in a[2:] if not x.startswith("--")).strip()
        j = get_job(a[1])
        prog = [] if "--reset" in flags else list(j.get("progress") or [])
        prog = [dict(x, s="done") if x.get("s") == "doing" else x for x in prog]
        if text:
            prog.append({"t": text, "s": "done" if "--done" in flags else "doing"})
        patch(a[1], {"progress": prog[-12:]})
        print(json.dumps({"ok": True, "progress": prog[-12:]}, ensure_ascii=False))
    elif cmd == "cleanup":
        jobs = req("GET", "/rest/v1/video_jobs?status=eq.done&select=id,files")
        n = 0
        for j in jobs:
            parts = [p for f in (j.get("files") or []) for p in (f.get("parts") or [])]
            if parts:
                req("DELETE", "/storage/v1/object/scc", {"prefixes": parts})
                patch(j["id"], {"files": [dict(f, parts=[]) for f in j["files"]]}); n += len(parts)
        print(json.dumps({"ok": True, "deleted_pieces": n}))
    elif cmd == "haswork":
        t = now()
        jobs = req("GET", "/rest/v1/video_jobs?status=in.(requested,approved)&select=id,lock_until")
        msgs = req("GET", "/rest/v1/video_msgs?sender=eq.you&handled=eq.false&select=id&limit=1")
        work = bool(msgs) or any((j.get("lock_until") or 0) <= t for j in jobs)
        print(json.dumps({"ok": True, "work": work}))
    else:
        die("unknown command " + cmd)

if __name__ == "__main__":
    main()
