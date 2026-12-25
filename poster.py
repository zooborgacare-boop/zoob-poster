#!/usr/bin/env python3
"""
ZOOB auto-poster: reads schedule.xlsx and publishes due posts to Instagram + Facebook Page.

Run by GitHub Actions every 10 minutes. Safe to run repeatedly: a post that already
succeeded on a platform is never posted twice on that platform.

Sheet columns: A Date | B Time | C Caption | D Post | E Files | F Scheduled? | G Instagram | H Facebook | I Note
Times in the sheet are read as Pakistan time (Asia/Karachi) unless TZ_NAME is set.
"""
import os, re, sys, json, time, argparse, datetime as dt
from pathlib import Path
from urllib.parse import quote
from zoneinfo import ZoneInfo

import requests
import openpyxl
from copy import copy

TZ = ZoneInfo(os.getenv("TZ_NAME", "Asia/Karachi"))
GRAPH = "https://graph.facebook.com/" + os.getenv("GRAPH_VERSION", "v27.0")
SHEET = Path(os.getenv("SHEET_PATH", "schedule.xlsx"))
CONTENT = Path(os.getenv("CONTENT_DIR", "content"))
MAX_LATE_H = float(os.getenv("MAX_LATE_HOURS", "12"))   # older than this = skipped as MISSED
TOKEN = os.getenv("META_TOKEN", "")
FB_PAGE = os.getenv("FB_PAGE_ID", "")
IG_USER = os.getenv("IG_USER_ID", "")
BASE_URL = os.getenv("PUBLIC_BASE_URL", "").rstrip("/")
ENABLE_IG = os.getenv("ENABLE_IG", "1") == "1"
ENABLE_FB = os.getenv("ENABLE_FB", "1") == "1"

COL = dict(date=1, time=2, caption=3, post=4, files=5, done=6, ig=7, fb=8, note=9)


# ------------------------------------------------------------------ sheet helpers
def load_sheet():
    wb = openpyxl.load_workbook(SHEET)
    ws = wb.active
    for col, title in ((7, "Instagram"), (8, "Facebook"), (9, "Note")):
        if ws.cell(1, col).value != title:
            ws.cell(1, col).value = title
            src = ws.cell(1, 6)
            c = ws.cell(1, col)
            c.font, c.fill, c.alignment, c.border = copy(src.font), copy(src.fill), copy(src.alignment), copy(src.border)
            ws.column_dimensions[openpyxl.utils.get_column_letter(col)].width = 26
    return wb, ws


def parse_when(date_v, time_v):
    if isinstance(date_v, dt.datetime): d = date_v.date()
    elif isinstance(date_v, dt.date): d = date_v
    else:
        dd, mm, yy = [int(x) for x in str(date_v).strip().split("/")]
        d = dt.date(yy, mm, dd)
    if isinstance(time_v, dt.time): t = time_v
    else:
        hh, mi = [int(x) for x in str(time_v).strip().split(":")[:2]]
        t = dt.time(hh, mi)
    return dt.datetime.combine(d, t, tzinfo=TZ)


def build_index():
    """filename -> path, for every file in any top-level folder whose name starts with "content"
    (any capitals, spaces allowed), e.g. content, CONTENT 25-31, content 2."""
    if os.getenv("CONTENT_DIR"):
        dirs = [Path(os.environ["CONTENT_DIR"])]
    else:
        dirs = sorted(p for p in Path(".").iterdir() if p.is_dir() and p.name.lower().startswith("content"))
    idx = {}
    for d in dirs:
        for p in d.rglob("*"):
            if p.is_file(): idx[p.name] = p
    return idx


def resolve_files(files_cell, idx):
    """returns (kind, [paths]) where kind is image | carousel | video"""
    s = str(files_cell).strip()
    m = re.match(r"(\S+)-slide1\.(\w+)\s+to\s+\S+-slide(\d+)\.\w+", s)
    names = [f"{m.group(1)}-slide{i}.{m.group(2)}" for i in range(1, int(m.group(3)) + 1)] if m else [s.split()[0]]
    paths = []
    for n in names:
        stem, ext = os.path.splitext(n)
        cands = [n] + ([stem + ".jpg", stem + ".jpeg"] if ext.lower() == ".png" else [])
        # Instagram only accepts JPEG: prefer the .jpg twin of a .png
        if ext.lower() == ".png": cands = cands[1:] + cands[:1]
        hit = next((idx[c] for c in cands if c in idx), None)
        if not hit: raise FileNotFoundError(f"file not found in any content folder: {n}")
        paths.append(hit)
    if paths[0].suffix.lower() in (".mp4", ".mov"): return "video", paths
    return ("carousel" if len(paths) > 1 else "image"), paths


def url_of(path):
    if not BASE_URL: raise RuntimeError("PUBLIC_BASE_URL is not set")
    return BASE_URL + "/" + quote(path.as_posix())


# ------------------------------------------------------------------ Graph API helpers
def api(method, path, **params):
    params["access_token"] = TOKEN
    last = None
    for attempt in range(3):
        try:
            r = requests.request(method, f"{GRAPH}/{path}", data=params if method == "POST" else None,
                                 params=params if method == "GET" else None, timeout=120)
            j = r.json()
        except Exception as e:  # network / bad json
            last = e; time.sleep(5); continue
        if "error" in j:
            err = j["error"]
            msg = f"{err.get('message')} (code {err.get('code')}, sub {err.get('error_subcode')})"
            if err.get("is_transient") or r.status_code >= 500:
                last = RuntimeError(msg); time.sleep(8); continue
            raise RuntimeError(msg)
        return j
    raise RuntimeError(f"Graph API call failed: {last}")


def wait_ready(container_id, timeout=900):
    t0 = time.time()
    while time.time() - t0 < timeout:
        j = api("GET", container_id, fields="status_code,status")
        sc = j.get("status_code")
        if sc == "FINISHED": return
        if sc in ("ERROR", "EXPIRED"): raise RuntimeError(f"Instagram media {sc}: {j.get('status')}")
        time.sleep(10)
    raise RuntimeError("Instagram media was not ready in time")


# ------------------------------------------------------------------ Instagram
def post_instagram(kind, paths, caption):
    if kind == "image":
        c = api("POST", f"{IG_USER}/media", image_url=url_of(paths[0]), caption=caption)["id"]
    elif kind == "video":
        c = api("POST", f"{IG_USER}/media", media_type="REELS", video_url=url_of(paths[0]),
                caption=caption, share_to_feed="true")["id"]
    else:
        kids = []
        for p in paths:
            kid = api("POST", f"{IG_USER}/media", image_url=url_of(p), is_carousel_item="true")["id"]
            wait_ready(kid); kids.append(kid)
        c = api("POST", f"{IG_USER}/media", media_type="CAROUSEL", children=",".join(kids), caption=caption)["id"]
    wait_ready(c)
    for attempt in range(6):
        try:
            return api("POST", f"{IG_USER}/media_publish", creation_id=c)["id"]
        except RuntimeError as e:
            if "code 9007" not in str(e) or attempt == 5:
                raise
            time.sleep(10)  # not ready yet: wait, then try again


# ------------------------------------------------------------------ Facebook Page
def post_facebook(kind, paths, caption):
    """Images and carousels are published as a normal FEED post (photo(s) uploaded unpublished, then attached
    to a /feed post). The plain /photos call only lands in a photo album and may not show in the main feed."""
    if kind == "video":
        return api("POST", f"{FB_PAGE}/videos", file_url=url_of(paths[0]), description=caption)["id"]
    ids = [api("POST", f"{FB_PAGE}/photos", url=url_of(p), published="false")["id"] for p in paths]
    extra = {f"attached_media[{i}]": json.dumps({"media_fbid": mid}) for i, mid in enumerate(ids)}
    return api("POST", f"{FB_PAGE}/feed", message=caption, **extra)["id"]


# ------------------------------------------------------------------ connection test (posts nothing)
def test_connection():
    bad = 0
    for label, node, fields, ident in (("Instagram", IG_USER, "username", "username"), ("Facebook Page", FB_PAGE, "name", "name")):
        if not node:
            print(f"{label}: ID secret is missing"); bad += 1; continue
        try:
            j = api("GET", node, fields=fields)
            print(f"{label}: OK  ({j.get(ident)})")
        except Exception as e:
            print(f"{label}: FAILED  {e}"); bad += 1
    print("Connection test passed. Nothing was posted." if not bad else "Connection test FAILED.")
    return 1 if bad else 0


# ------------------------------------------------------------------ main
def ok(v): return isinstance(v, str) and v.startswith("OK")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="show what would be posted; call nothing, change nothing")
    ap.add_argument("--check", action="store_true", help="check every file in the sheet exists, then exit")
    ap.add_argument("--now", help="pretend it is this Pakistan time, e.g. '2026-12-25 15:05'")
    ap.add_argument("--test-connection", action="store_true", help="check the Instagram and Facebook keys, post nothing")
    ap.add_argument("--limit", type=int, default=0, help="post at most N posts this run (good for the first test)")
    a = ap.parse_args()
    # the GitHub "Run workflow" form passes these as environment variables
    if os.getenv("TEST_CONNECTION", "").lower() == "true": a.test_connection = True
    test_row = 0
    pt = os.getenv("PRETEND_TIME", "").strip()
    if pt.lower().startswith("row"):          # e.g. "row 3": post exactly that sheet row now, as a test
        test_row = int(pt.split()[1])
    elif pt:
        a.now = pt; a.limit = a.limit or 1
    if a.test_connection:
        return test_connection()

    wb, ws = load_sheet()
    idx = build_index()

    if a.check:
        bad = 0
        for r in range(2, ws.max_row + 1):
            if not ws.cell(r, 1).value: continue
            try: kind, paths = resolve_files(ws.cell(r, COL["files"]).value, idx)
            except Exception as e: bad += 1; print(f"row {r}: {e}")
            cap = ws.cell(r, 3).value or ""
            if len(cap) > 2200: bad += 1; print(f"row {r}: caption is {len(cap)} chars, Instagram max is 2200")
        print("All files found." if not bad else f"{bad} problem(s).")
        return 1 if bad else 0

    now = dt.datetime.strptime(a.now, "%Y-%m-%d %H:%M").replace(tzinfo=TZ) if a.now else dt.datetime.now(TZ)
    if not a.dry_run and not (TOKEN and BASE_URL and ((IG_USER and ENABLE_IG) or (FB_PAGE and ENABLE_FB))):
        print("Missing META_TOKEN / PUBLIC_BASE_URL / IG_USER_ID / FB_PAGE_ID."); return 1

    rows = []
    for r in range(2, ws.max_row + 1):
        if ws.cell(r, 1).value: rows.append((parse_when(ws.cell(r, 1).value, ws.cell(r, 2).value), r))
    rows.sort()

    posted = 0
    dirty = False
    pretend = bool(a.now) or bool(test_row)   # test with --now / PRETEND_TIME: post for real, but do NOT write the result into the sheet
    for when, r in rows:
        if test_row:
            if r != test_row: continue
        elif when > now: continue
        ig_done = ok(ws.cell(r, COL["ig"]).value) or not (ENABLE_IG and (IG_USER or a.dry_run))
        fb_done = ok(ws.cell(r, COL["fb"]).value) or not (ENABLE_FB and (FB_PAGE or a.dry_run))
        if not test_row and (ws.cell(r, COL["done"]).value is True or (ig_done and fb_done)): continue
        if not test_row and str(ws.cell(r, COL["note"]).value or "").startswith("MISSED"): continue
        if not test_row and (now - when).total_seconds() > MAX_LATE_H * 3600:
            ws.cell(r, COL["note"]).value = f"MISSED: more than {MAX_LATE_H:g}h late, not posted"; dirty = True
            print(f"row {r}: {when:%d %b %H:%M} missed, skipped"); continue

        caption = ws.cell(r, 3).value or ""
        title = ws.cell(r, 4).value
        try:
            kind, paths = resolve_files(ws.cell(r, COL["files"]).value, idx)
        except Exception as e:
            ws.cell(r, COL["note"]).value = f"ERROR: {e}"; dirty = True; print(f"row {r}: {e}"); continue

        print(f"\nrow {r} | {when:%a %d %b %H:%M} | {title} | {kind} x{len(paths)}")
        if a.dry_run:
            for p in paths: print("   ", url_of(p) if BASE_URL else p)
            print("    caption:", caption.split("\n")[0][:80], "...")
            posted += 1
            if a.limit and posted >= a.limit: break
            continue

        for plat, col, fn, enabled, done in (("Instagram", COL["ig"], post_instagram, ENABLE_IG and IG_USER, ig_done and not test_row),
                                             ("Facebook", COL["fb"], post_facebook, ENABLE_FB and FB_PAGE, fb_done and not test_row)):
            if not enabled or done: continue
            try:
                pid = fn(kind, paths, caption)
                ws.cell(r, col).value = f"OK {pid}"; print(f"    {plat}: posted {pid}")
            except Exception as e:
                ws.cell(r, col).value = f"ERROR {dt.datetime.now(TZ):%d %b %H:%M}: {e}"[:250]
                print(f"    {plat}: FAILED {e}")
        ig_ok = ok(ws.cell(r, COL["ig"]).value) or not (ENABLE_IG and IG_USER)
        fb_ok = ok(ws.cell(r, COL["fb"]).value) or not (ENABLE_FB and FB_PAGE)
        if ig_ok and fb_ok:
            ws.cell(r, COL["done"]).value = True; ws.cell(r, COL["note"]).value = None
        dirty = True
        if not pretend: wb.save(SHEET)
        posted += 1
        if a.limit and posted >= a.limit: break

    if dirty and not a.dry_run and not pretend: wb.save(SHEET)
    if pretend and not a.dry_run: print('TEST MODE: the sheet was NOT changed, so this post will be published again at its real scheduled time.')
    print(f"\nDone. {posted} post(s) handled at {now:%Y-%m-%d %H:%M} {TZ.key}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
