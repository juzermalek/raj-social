"""Quick first reply to new Instagram comments on @raj_nonwoven.

Runs every ~10 minutes in GitHub Actions. Stateless: a comment counts as
answered once our account has replied under it, so nothing is replied to twice.

Rules:
- only comments from the last 7 days, on the 12 most recent posts
- never reply to our own comments, comments with links, or obvious spam
- enquiry words (rate, price, bag, order...) → WhatsApp reply with MOQ
- anything else → short thank-you that invites a WhatsApp chat
- replies vary so they don't look copy-pasted

Usage: python autoreply.py [--dry-run]
"""
import json, os, re, sys, time, datetime, hashlib
from publish import call

DAYS = int(os.environ.get("REPLY_DAYS", "7"))
MEDIA = 12
WA = "+91 84015 18084"

ENQUIRY = re.compile(
    r"\b(bag|bags|rate|rates|price|prices|cost|order|moq|detail|details|info|"
    r"interested|quotation|quote|sample|catalog|catalogue|kitna|kitne|kya|bhav|"
    r"how much|contact|number|whatsapp|dm|address|location|where|kaha|kahan|available|delivery|price\?)\b|पता|कहाँ|कहां|डिलीवरी|भाव|रेट|कीमत|कितन|ऑर्डर|आर्डर|थैली|बैग|"
    r"संपर्क|नंबर|जानकारी|दाम|ભાવ|કિંમત|ऑर्डर",
    re.I)
SPAM = re.compile(r"http|www\.|\.com|promot|followers|collab\?|dm for promo|earn money|crypto", re.I)

ENQUIRY_REPLIES = [
    "धन्यवाद @{u} 🙏 रेट और डिज़ाइन के लिए WhatsApp करें: {wa} (न्यूनतम ऑर्डर: हर साइज़ के 1000 बैग)",
    "@{u} जी, आपका स्वागत है! 🛍️ पूरी जानकारी और रेट के लिए WhatsApp कीजिए: {wa}",
    "Thank you @{u} 🙏 Please WhatsApp us at {wa} for rates and designs. MOQ 1000 bags per size.",
    "@{u} ज़रूर! अपना लोगो WhatsApp पर भेजिए, हम डिज़ाइन और रेट बताएँगे: {wa} 📲",
]
THANKS_REPLIES = [
    "धन्यवाद @{u} 🙏 कस्टम प्रिंटेड थैली के लिए WhatsApp करें: {wa}",
    "Thank you @{u}! 🙌 For custom printed bags, WhatsApp us at {wa}",
    "@{u} बहुत-बहुत धन्यवाद! 💚 पूरे भारत में डिलीवरी। WhatsApp: {wa}",
    "शुक्रिया @{u} 🙏 अपनी दुकान के नाम की थैली चाहिए? WhatsApp करें: {wa}",
]


def pick(options, key):
    h = int(hashlib.sha1(key.encode()).hexdigest(), 16)
    return options[h % len(options)]


def main():
    dry = "--dry-run" in sys.argv
    token = os.environ.get("PAGE_TOKEN", "")
    if not token:
        sys.exit("PAGE_TOKEN missing")
    page = call("GET", "me", token, fields="instagram_business_account{id,username}")
    ig = page["instagram_business_account"]
    me = ig["username"].lower()
    since = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=DAYS)
    media = call("GET", f"{ig['id']}/media", token, fields="id,timestamp,permalink",
                 limit=MEDIA).get("data", [])
    replied = 0
    for m in media:
        comments = call("GET", f"{m['id']}/comments", token,
                        fields="id,text,username,timestamp,replies{username}",
                        limit=50).get("data", [])
        for c in comments:
            user = (c.get("username") or "").lower()
            ts = datetime.datetime.strptime(c["timestamp"], "%Y-%m-%dT%H:%M:%S%z")
            if user == me or ts < since:
                continue
            reps = (c.get("replies") or {}).get("data", [])
            if any((r.get("username") or "").lower() == me for r in reps):
                continue
            text = c.get("text") or ""
            if SPAM.search(text):
                print(f"skip (spam/link) @{user}: {text[:60]!r}")
                continue
            opts = ENQUIRY_REPLIES if ENQUIRY.search(text) else THANKS_REPLIES
            msg = pick(opts, c["id"]).format(u=c.get("username", ""), wa=WA)
            print(f"{'WOULD REPLY' if dry else 'reply'} to @{user} on {m['permalink']}: "
                  f"{text[:60]!r} -> {msg}")
            if not dry:
                try:
                    call("POST", f"{c['id']}/replies", token, message=msg)
                    replied += 1
                    time.sleep(8)  # be gentle; avoid looking like a burst
                except RuntimeError as ex:
                    print(f"  failed: {ex}")
            if replied >= 15:  # cap per run
                print("cap reached for this run"); return
    print(f"done, {replied} replies sent")


if __name__ == "__main__":
    main()
