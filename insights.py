"""Collects Instagram numbers for the last post (~23 h after it went out) and recent baseline.

Writes metrics/history.json (all posts seen, latest numbers) and metrics/latest.md
(a short report vs targets). Read-only: never posts or changes anything.

Usage: python insights.py
"""
import json, os, datetime
from publish import call, ROOT, IST

TARGETS = {"views": 1500, "avg_watch_s": 5.0, "enquiry_comments": 1}
REEL_METRICS = ["views", "reach", "saved", "shares", "comments", "likes",
                "total_interactions", "ig_reels_avg_watch_time"]
FEED_METRICS = ["views", "reach", "saved", "shares", "comments", "likes", "total_interactions"]
ENQUIRY = ("bag", "rate", "price", "order", "kitna", "bhav", "भाव", "रेट", "कीमत", "ऑर्डर",
           "whatsapp", "address", "detail", "interested")


def metrics(mid, kind, token):
    out = {}
    names = REEL_METRICS if kind == "REELS" else FEED_METRICS
    for n in names:  # one at a time: a single unsupported metric must not hide the rest
        try:
            r = call("GET", f"{mid}/insights", token, metric=n)
            out[n] = r["data"][0]["values"][0]["value"]
        except Exception:
            pass
    if "ig_reels_avg_watch_time" in out:
        out["avg_watch_s"] = round(out.pop("ig_reels_avg_watch_time") / 1000, 1)
    return out


def main():
    token = os.environ["PAGE_TOKEN"]
    page = call("GET", "me", token, fields="instagram_business_account{id,username,followers_count}")
    ig = page["instagram_business_account"]
    now = datetime.datetime.now(IST)
    media = call("GET", f"{ig['id']}/media", token,
                 fields="id,caption,media_product_type,timestamp,permalink,like_count,comments_count",
                 limit=15).get("data", [])
    os.makedirs(f"{ROOT}/metrics", exist_ok=True)
    hist_f = f"{ROOT}/metrics/history.json"
    hist = json.load(open(hist_f)) if os.path.exists(hist_f) else {}
    posted = json.load(open(f"{ROOT}/posted.json")) if os.path.exists(f"{ROOT}/posted.json") else {}
    ours = {v.get("ig_media_id"): d for d, v in posted.items() if v.get("ig_media_id")}
    for m in media:
        ts = datetime.datetime.strptime(m["timestamp"], "%Y-%m-%dT%H:%M:%S%z")
        age_h = round((now - ts).total_seconds() / 3600, 1)
        rec = hist.get(m["id"], {})
        rec.update(id=m["id"], type=m.get("media_product_type"), posted_at=m["timestamp"],
                   permalink=m.get("permalink"), first_line=(m.get("caption") or "").split("\n")[0][:80],
                   schedule_day=ours.get(m["id"], rec.get("schedule_day")))
        snap = metrics(m["id"], m.get("media_product_type"), token)
        snap["age_h"] = age_h
        # enquiry comments (top-level, not ours)
        try:
            cs = call("GET", f"{m['id']}/comments", token, fields="text,username", limit=50).get("data", [])
            snap["enquiry_comments"] = sum(1 for c in cs if c.get("username") != ig["username"]
                                           and any(k in (c.get("text") or "").lower() for k in ENQUIRY))
        except Exception:
            pass
        rec["latest"] = snap
        if 20 <= age_h <= 30 and "day1" not in rec:
            rec["day1"] = snap  # the ~24 h snapshot used for decisions
        hist[m["id"]] = rec
    json.dump(hist, open(hist_f, "w"), indent=1, ensure_ascii=False)

    # account level (best effort)
    acct = {"followers": ig.get("followers_count")}
    for n in ("profile_views", "website_clicks", "follows_and_unfollows", "reach"):
        try:
            r = call("GET", f"{ig['id']}/insights", token, metric=n, period="day",
                     metric_type="total_value")
            acct[n] = r["data"][0].get("total_value", {}).get("value")
        except Exception:
            pass

    # report on the newest post that is 20-30 h old, else the newest one
    recs = sorted(hist.values(), key=lambda r: r["posted_at"], reverse=True)
    target = next((r for r in recs if 20 <= r["latest"].get("age_h", 0) <= 30), recs[0] if recs else None)
    reels = [r for r in recs if r["type"] == "REELS" and r is not target][:8]
    def avg(k):
        v = [r.get("day1", r["latest"]).get(k) for r in reels if r.get("day1", r["latest"]).get(k) is not None]
        return round(sum(v) / len(v), 1) if v else None
    lines = [f"# Daily numbers, {now:%a %d %b %Y, %I:%M %p} IST", "",
             f"Followers: {acct.get('followers')}  ·  profile views today: {acct.get('profile_views')}"
             f"  ·  account reach today: {acct.get('reach')}", ""]
    if target:
        s = target["latest"]
        lines += [f"## Last post ({s.get('age_h')} h old): {target['first_line']}", target.get("permalink") or "", ""]
        lines += ["| Metric | This post | Avg of last reels | Target |", "|---|---|---|---|"]
        for k, label in [("views", "Views"), ("reach", "Accounts reached"), ("avg_watch_s", "Avg watch (s)"),
                         ("likes", "Likes"), ("comments", "Comments"), ("enquiry_comments", "Enquiry comments"),
                         ("shares", "Shares"), ("saved", "Saves")]:
            t = TARGETS.get(k, "")
            lines.append(f"| {label} | {s.get(k, '–')} | {avg(k) if avg(k) is not None else '–'} | {t} |")
        verdict = []
        if s.get("views") is not None and s["views"] < TARGETS["views"]:
            verdict.append("views below target")
        if s.get("avg_watch_s") is not None and s["avg_watch_s"] < TARGETS["avg_watch_s"]:
            verdict.append("watch time below target (hook not holding)")
        if s.get("enquiry_comments", 0) < TARGETS["enquiry_comments"]:
            verdict.append("no enquiry comments yet")
        lines += ["", "**Verdict:** " + ("on target 👍" if not verdict else ", ".join(verdict))]
    open(f"{ROOT}/metrics/latest.md", "w").write("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
