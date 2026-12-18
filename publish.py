"""Publishes today's approved RAJ NON WOVEN post to Instagram.

Runs in GitHub Actions at about 6 pm IST. Uses the official Instagram API
(Instagram Login). Token comes from the IG_TOKEN secret and is never stored
in this repo. Media is served from this repo's GitHub Pages site.

Usage: python publish.py [--date YYYY-MM-DD] [--dry-run] [--check]
"""
import json, os, sys, time, datetime, urllib.request, urllib.parse, urllib.error

API = "https://graph.instagram.com/v23.0"
ROOT = os.path.dirname(os.path.abspath(__file__))
SITE = os.environ.get("MEDIA_BASE", "https://juzermalek.github.io/raj-social")
IST = datetime.timezone(datetime.timedelta(hours=5, minutes=30))


def call(method, path, token, **params):
    params["access_token"] = token
    data = urllib.parse.urlencode(params).encode()
    url = f"{API}/{path}"
    if method == "GET":
        req = urllib.request.Request(url + "?" + data.decode())
    else:
        req = urllib.request.Request(url, data=data, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        body = e.read().decode(errors="replace")
        raise RuntimeError(f"{method} {path} -> {e.code}: {body}") from None


def wait_ready(cid, token, label):
    for _ in range(60):  # up to ~10 minutes
        st = call("GET", cid, token, fields="status_code,status")
        code = st.get("status_code")
        if code == "FINISHED":
            return
        if code in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"{label} processing failed: {st}")
        time.sleep(10)
    raise RuntimeError(f"{label} not ready after 10 minutes")


def url(day, name):
    return f"{SITE}/posts/{day}/{name}"


def create(uid, token, params, label, collab):
    """Create a container; retry without collaborators if they are refused."""
    if collab:
        try:
            return call("POST", f"{uid}/media", token, **params,
                        collaborators=json.dumps(collab))["id"]
        except RuntimeError as e:
            print(f"  collaborators refused for {label}, posting without: {e}")
    return call("POST", f"{uid}/media", token, **params)["id"]


def publish_entry(day, e, token, dry):
    caption = e["caption"]
    collab = e.get("collaborators", [])
    kind = e["type"]
    print(f"{day}: {kind}, {len(caption)} chars caption, collab={collab}")
    files = [e["media"]] if isinstance(e["media"], str) else e["media"]
    for f in files + e.get("stories", []):
        u = url(day, f)
        try:
            with urllib.request.urlopen(urllib.request.Request(u, method="HEAD"), timeout=30) as r:
                print(f"  ok {r.status} {u}")
        except Exception as ex:
            raise RuntimeError(f"media not reachable: {u} ({ex})")
    if dry:
        print("  dry run: nothing posted")
        return {}
    me = call("GET", "me", token, fields="user_id,username")
    uid = me["user_id"]
    print(f"  account @{me['username']}")
    result = {}
    if kind == "reel":
        p = dict(media_type="REELS", video_url=url(day, files[0]), caption=caption,
                 share_to_feed="true")
        if e.get("cover"):
            p["cover_url"] = url(day, e["cover"])
        cid = create(uid, token, p, "reel", collab)
        wait_ready(cid, token, "reel")
    elif kind == "carousel":
        kids = []
        for f in files:
            k = call("POST", f"{uid}/media", token, image_url=url(day, f),
                     is_carousel_item="true")["id"]
            kids.append(k)
        for k in kids:
            wait_ready(k, token, "slide")
        cid = create(uid, token, dict(media_type="CAROUSEL", children=",".join(kids),
                                      caption=caption), "carousel", collab)
        wait_ready(cid, token, "carousel")
    else:
        cid = create(uid, token, dict(image_url=url(day, files[0]), caption=caption),
                     "image", collab)
        wait_ready(cid, token, "image")
    media_id = call("POST", f"{uid}/media_publish", token, creation_id=cid)["id"]
    result["media_id"] = media_id
    print(f"  published {media_id}")
    if e.get("comment"):
        try:
            c = call("POST", f"{media_id}/comments", token, message=e["comment"])
            result["comment_id"] = c.get("id")
            print("  comment added (pin it from the app)")
        except RuntimeError as ex:
            print(f"  comment failed: {ex}")
    result["stories"] = []
    for s in e.get("stories", []):
        try:
            sid = call("POST", f"{uid}/media", token, media_type="STORIES",
                       image_url=url(day, s))["id"]
            wait_ready(sid, token, "story")
            result["stories"].append(call("POST", f"{uid}/media_publish", token,
                                          creation_id=sid)["id"])
            print(f"  story {s} published")
        except RuntimeError as ex:
            print(f"  story {s} failed: {ex}")
    return result


def main():
    args = sys.argv[1:]
    dry = "--dry-run" in args
    day = args[args.index("--date") + 1] if "--date" in args else \
        datetime.datetime.now(IST).date().isoformat()
    sched = json.load(open(f"{ROOT}/schedule.json"))
    state_f = f"{ROOT}/posted.json"
    state = json.load(open(state_f)) if os.path.exists(state_f) else {}
    token = os.environ.get("IG_TOKEN", "")
    if "--check" in args:
        me = call("GET", "me", token, fields="user_id,username,account_type")
        print(f"token works for @{me['username']} ({me.get('account_type')})")
        return
    e = sched.get(day)
    if not e:
        print(f"{day}: nothing scheduled"); return
    if day in state:
        print(f"{day}: already posted ({state[day].get('media_id')})"); return
    if not e.get("approved") and not dry:
        print(f"{day}: not approved yet, skipping"); return
    if not token and not dry:
        sys.exit("IG_TOKEN secret is missing")
    res = publish_entry(day, e, token, dry)
    if not dry:
        res["at"] = datetime.datetime.now(IST).isoformat(timespec="seconds")
        state[day] = res
        json.dump(state, open(state_f, "w"), indent=1)


if __name__ == "__main__":
    main()
