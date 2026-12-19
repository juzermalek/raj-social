"""Publishes today's approved RAJ NON WOVEN post to Instagram + Facebook.

Runs in GitHub Actions at about 6 pm IST, using Meta's official Graph API with a
Facebook Page token (secret PAGE_TOKEN, never stored in this repo). Media is
served from this repo's GitHub Pages site.

Every day: Instagram feed post (reel or carousel) + Instagram Stories
+ Facebook Page post, with the location tag from schedule.json settings.

Usage: python publish.py [--date YYYY-MM-DD] [--dry-run] [--check]
"""
import json, os, re, sys, time, datetime, urllib.request, urllib.parse, urllib.error

VER = "v23.0"
API = f"https://graph.facebook.com/{VER}"
ROOT = os.path.dirname(os.path.abspath(__file__))
SITE = os.environ.get("MEDIA_BASE", "https://juzermalek.github.io/raj-social")
IST = datetime.timezone(datetime.timedelta(hours=5, minutes=30))
WINDOW = ((17, 25), (21, 30))  # only post between 5:25 pm and 9:30 pm IST


def call(method, path, token, base=API, headers=None, **params):
    params["access_token"] = token
    data = urllib.parse.urlencode(params).encode()
    url = f"{base}/{path}"
    if method == "GET":
        req = urllib.request.Request(url + "?" + data.decode(), headers=headers or {})
    else:
        req = urllib.request.Request(url, data=data, method="POST", headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=180) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        body = e.read().decode(errors="replace")
        raise RuntimeError(f"{method} {path} -> {e.code}: {body}") from None


def wait_ready(cid, token, label):
    for _ in range(60):  # up to ~10 minutes
        st = call("GET", cid, token, fields="status_code,status")
        code = st.get("status_code")
        if code in ("FINISHED", "PUBLISHED"):
            return
        if code in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"{label} processing failed: {st}")
        time.sleep(10)
    raise RuntimeError(f"{label} not ready after 10 minutes")


def url(day, name):
    return f"{SITE}/posts/{day}/{name}"


def ig_container(ig, token, params, label, collab, location, tags=None, safe=None):
    """Create an IG container; drop collaborators/tags/location if Meta refuses them.
    If the collaborator list is refused, retry first with only the known partners."""
    extras = {}
    if collab:
        extras["collaborators"] = json.dumps(collab[:3])
    if tags:
        extras["user_tags"] = json.dumps(tags)
    if location:
        extras["location_id"] = location
    while True:
        try:
            return call("POST", f"{ig}/media", token, **params, **extras)["id"]
        except RuntimeError as e:
            if not extras:
                raise
            bad = re.findall(r"cannot be accessed: ([\w., ]+?)\"", str(e))
            bad = {u.strip().lower() for part in bad for u in part.split(",") if u.strip()}
            if bad:
                print(f"  {label}: removing inaccessible account(s) {sorted(bad)} and retrying")
                for k in ("collaborators", "user_tags"):
                    if k in extras:
                        lst = [x for x in json.loads(extras[k])
                               if (x if isinstance(x, str) else x.get("username", "")).lower() not in bad]
                        if lst:
                            extras[k] = json.dumps(lst)
                        else:
                            extras.pop(k)
                if safe:
                    safe = [x for x in safe if x.lower() not in bad]
                continue
            msg = str(e).lower()
            hint = ("collaborators" if "collab" in msg else "user_tags" if "tag" in msg
                    else "location_id" if "location" in msg else None)
            drop = hint if hint in extras else next(
                k for k in ("collaborators", "user_tags", "location_id") if k in extras)
            if drop == "collaborators" and safe and json.loads(extras[drop]) != safe:
                print(f"  {label}: collaborators refused, retrying with partners only ({e})")
                extras[drop] = json.dumps(safe)
                continue
            print(f"  {label}: {drop} refused, retrying without it ({e})")
            extras.pop(drop)


def tag_list(names, image):
    """Reels take plain usernames; photos need a position, spread across the bottom."""
    if not image:
        return [{"username": n} for n in names]
    n = len(names)
    return [{"username": u, "x": round((i + 1) / (n + 1), 2), "y": 0.85}
            for i, u in enumerate(names)]


def post_instagram(day, e, files, ig, token, loc, res, tags=()):
    collab = e.get("collaborators", [])
    safe = e.get("collaborators_safe")
    if e["type"] == "reel":
        p = dict(media_type="REELS", video_url=url(day, files[0]), caption=e["caption"],
                 share_to_feed="true")
        if e.get("cover"):
            p["cover_url"] = url(day, e["cover"])
        cid = ig_container(ig, token, p, "reel", collab, loc,
                           tag_list(tags, False) if tags else None, safe)
    else:
        kids = []
        for i, f in enumerate(files):
            p = dict(image_url=url(day, f), is_carousel_item="true")
            if i == 0 and tags:
                try:
                    kids.append(call("POST", f"{ig}/media", token, **p,
                                     user_tags=json.dumps(tag_list(tags, True)))["id"])
                    continue
                except RuntimeError as ex:
                    print(f"  tags refused on slide 1, posting without ({ex})")
            kids.append(call("POST", f"{ig}/media", token, **p)["id"])
        for k in kids:
            wait_ready(k, token, "slide")
        cid = ig_container(ig, token, dict(media_type="CAROUSEL", children=",".join(kids),
                                           caption=e["caption"]), "carousel", collab, loc, None, safe)
    wait_ready(cid, token, "instagram post")
    mid = call("POST", f"{ig}/media_publish", token, creation_id=cid)["id"]
    res["ig_media_id"] = mid
    print(f"  instagram post published {mid}")
    if e.get("comment"):
        try:
            res["ig_comment_id"] = call("POST", f"{mid}/comments", token,
                                        message=e["comment"]).get("id")
            print("  instagram comment added (pin it from the app)")
        except RuntimeError as ex:
            print(f"  instagram comment failed: {ex}")


def post_ig_stories(day, e, ig, token, res, key="ig_stories"):
    res[key] = []
    for s in e.get("stories", []):
        try:
            sid = call("POST", f"{ig}/media", token, media_type="STORIES",
                       image_url=url(day, s))["id"]
            wait_ready(sid, token, "story")
            res[key].append(call("POST", f"{ig}/media_publish", token,
                                          creation_id=sid)["id"])
            print(f"  instagram story {s} published")
        except RuntimeError as ex:
            print(f"  instagram story {s} failed: {ex}")


def post_facebook(day, e, files, page, token, place, res):
    msg = e.get("fb_caption", e["caption"])
    if e["type"] == "reel":
        start = call("POST", f"{page}/video_reels", token, upload_phase="start")
        vid = start["video_id"]
        req = urllib.request.Request(
            f"https://rupload.facebook.com/video-upload/{VER}/{vid}", method="POST",
            headers={"Authorization": f"OAuth {token}", "file_url": url(day, files[0])})
        with urllib.request.urlopen(req, timeout=300) as r:
            json.load(r)
        p = dict(upload_phase="finish", video_id=vid, video_state="PUBLISHED",
                 description=msg)
        if place:
            p["place"] = place
        try:
            call("POST", f"{page}/video_reels", token, **p)
        except RuntimeError as ex:
            if not place:
                raise
            print(f"  facebook place refused, retrying without it ({ex})")
            p.pop("place"); call("POST", f"{page}/video_reels", token, **p)
        res["fb_video_id"] = vid
        print(f"  facebook reel published {vid}")
    else:
        ids = [call("POST", f"{page}/photos", token, url=url(day, f),
                    published="false")["id"] for f in files]
        p = {"message": msg}
        for i, pid in enumerate(ids):
            p[f"attached_media[{i}]"] = json.dumps({"media_fbid": pid})
        if place:
            p["place"] = place
        try:
            r = call("POST", f"{page}/feed", token, **p)
        except RuntimeError as ex:
            if not place:
                raise
            print(f"  facebook place refused, retrying without it ({ex})")
            p.pop("place"); r = call("POST", f"{page}/feed", token, **p)
        res["fb_post_id"] = r["id"]
        print(f"  facebook post published {r['id']}")


def accounts(token):
    pg = call("GET", "me", token, fields="id,name,instagram_business_account{id,username}")
    ig = (pg.get("instagram_business_account") or {})
    if not ig:
        raise RuntimeError("this Facebook Page has no linked Instagram business account")
    return pg, ig


def main():
    args = sys.argv[1:]
    dry = "--dry-run" in args
    day = args[args.index("--date") + 1] if "--date" in args else \
        datetime.datetime.now(IST).date().isoformat()
    cfg = json.load(open(f"{ROOT}/schedule.json"))
    settings, sched = cfg.get("settings", {}), cfg["days"]
    state_f = f"{ROOT}/posted.json"
    state = json.load(open(state_f)) if os.path.exists(state_f) else {}
    token = os.environ.get("PAGE_TOKEN", "")
    if "--check" in args:
        pg, ig = accounts(token)
        print(f"token works: page '{pg['name']}' + instagram @{ig['username']}")
        return
    now = datetime.datetime.now(IST)
    if "--date" not in args and not dry and not (WINDOW[0] <= (now.hour, now.minute) <= WINDOW[1]):
        # GitHub can run scheduled jobs hours late; never post outside the evening window
        print(f"{now:%H:%M} IST is outside the posting window "
              f"{WINDOW[0][0]}:{WINDOW[0][1]:02d}-{WINDOW[1][0]}:{WINDOW[1][1]:02d}, skipping")
        return
    e = sched.get(day)
    if not e:
        print(f"{day}: nothing scheduled"); return
    done = state.get(day, {})
    if e.get("approved") is not True and not dry:
        print(f"{day}: not approved yet, skipping"); return
    files = [e["media"]] if isinstance(e["media"], str) else e["media"]
    print(f"{day}: {e['type']} '{e.get('title')}', caption {len(e['caption'])} chars")
    for f in files + e.get("stories", []) + e.get("extra_stories", []):
        u = url(day, f)
        for attempt in range(6):  # GitHub Pages can briefly return 503 while deploying
            try:
                urllib.request.urlopen(urllib.request.Request(u, method="HEAD"), timeout=30)
                break
            except Exception as ex:
                if attempt == 5:
                    sys.exit(f"media not reachable: {u} ({ex})")
                time.sleep(20)
    print("  all media reachable")
    if dry:
        print("  dry run: nothing posted"); return
    if not token:
        sys.exit("PAGE_TOKEN secret is missing")
    pg, ig = accounts(token)
    print(f"  page '{pg['name']}', instagram @{ig['username']}")
    loc = settings.get("location_id")
    res = dict(done)
    steps = [("ig", lambda: post_instagram(day, e, files, ig["id"], token, loc, res,
                                                   settings.get("user_tags", []))),
             ("ig_stories", lambda: post_ig_stories(day, e, ig["id"], token, res)),
             ("fb", lambda: post_facebook(day, e, files, pg["id"], token, loc, res))]
    if e.get("extra_stories"):
        steps.append(("extra_stories", lambda: post_ig_stories(
            day, {"stories": e["extra_stories"]}, ig["id"], token, res, key="ig_extra_stories")))
    failed = False
    for name, fn in steps:
        if res.get(f"{name}_done"):
            print(f"  {name}: already done"); continue
        try:
            fn(); res[f"{name}_done"] = True
        except Exception as ex:
            failed = True
            print(f"  {name} FAILED: {ex}")
        res["at"] = datetime.datetime.now(IST).isoformat(timespec="seconds")
        state[day] = res
        json.dump(state, open(state_f, "w"), indent=1)
    if failed:
        sys.exit(1)


if __name__ == "__main__":
    main()
