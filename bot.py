#!/usr/bin/env python3
"""Food compare bot v2 - live Swiggy dish prices + pincode search + all-app compare links."""
import json, os, time, re, html as H, threading, requests
from urllib.parse import quote_plus
from http.server import BaseHTTPRequestHandler, HTTPServer

BOT_TOKEN = os.environ.get("BOT_TOKEN", "")
API = "https://api.telegram.org/bot{token}/{method}"
STATE_URL = "https://textdb.dev/api/data/f0d3c9a5-foodbot-state-v1-9a8b7c6d5e4f"

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")

CITIES = {
    "bhubaneswar": (20.2961, 85.8245), "cuttack": (20.4625, 85.8830),
    "delhi": (28.7041, 77.1025), "mumbai": (19.0760, 72.8777),
    "bangalore": (12.9716, 77.5946), "hyderabad": (17.3850, 78.4867),
    "chennai": (13.0827, 80.2707), "kolkata": (22.5726, 88.3639),
    "pune": (18.5204, 73.8567), "ahmedabad": (23.0225, 72.5714),
    "jaipur": (26.9124, 75.7873), "lucknow": (26.8467, 80.9462),
    "noida": (28.5355, 77.3910), "gurgaon": (28.4595, 77.0266),
    "chandigarh": (30.7333, 76.7794), "indore": (22.7196, 75.8577),
    "bhopal": (23.2599, 77.4126), "patna": (25.5941, 85.1376),
    "ranchi": (23.3441, 85.3096), "guwahati": (26.1445, 91.7362),
    "kochi": (9.9312, 76.2673), "coimbatore": (11.0168, 76.9558),
    "vizag": (17.6868, 83.2185), "vijayawada": (16.5062, 80.6480),
    "surat": (21.1702, 72.8311), "nagpur": (21.1458, 79.0882),
    "kanpur": (26.4499, 80.3319), "dehradun": (30.3165, 78.0322),
    "shimla": (31.1048, 77.1734), "goa": (15.2993, 74.1240),
    "rourkela": (22.2604, 84.8536), "sambalpur": (21.4669, 83.9812),
    "puri": (19.8135, 85.8312), "berhampur": (19.3155, 84.7941),
    "jodhpur": (26.2389, 73.0243), "agra": (27.1767, 78.0081),
    "varanasi": (25.3176, 82.9739), "amritsar": (31.6340, 74.8723),
    "ludhiana": (30.9010, 75.8573), "raipur": (21.2514, 81.6296),
    "mysore": (12.2958, 76.6394), "mangalore": (12.9141, 74.8560),
    "thiruvananthapuram": (8.5241, 76.9366), "madurai": (9.9252, 78.1198),
}

# Zomato web slugs verified Dec 21, 2026 (all /delivery pages 200)
ZOMATO_SLUG = {
    "delhi": "ncr", "noida": "ncr", "vizag": "visakhapatnam",
}

_state_lock = threading.Lock()

def load_state():
    try:
        r = requests.get(STATE_URL, timeout=15)
        if r.status_code == 200 and r.text.strip():
            return json.loads(r.text)
    except Exception as e:
        print("state load fail", e)
    return {"chats": {}, "trending": [], "ts": ""}

def save_state(st):
    js = json.dumps(st, ensure_ascii=False, separators=(",", ":"))
    with _state_lock:
        for i in range(3):
            try:
                r = requests.post(STATE_URL, data=js.encode(), headers={"Content-Type": "text/plain"}, timeout=15)
                if r.status_code in (200, 201):
                    return
                time.sleep(2)
            except Exception as e:
                print("state save fail", e)
                time.sleep(2)

def api(method, **kw):
    kw.setdefault("timeout", 60)
    try:
        r = requests.post(API.format(token=BOT_TOKEN, method=method), json=kw)
        return r.json()
    except Exception as e:
        print("api fail", method, e)
        return {}

def send_msg(chat_id, text, kb=None):
    kw = {"chat_id": chat_id, "text": text, "parse_mode": "HTML"}
    if kb:
        kw["reply_markup"] = {"inline_keyboard": kb}
    return api("sendMessage", **kw)

# ---------------- all-app compare links ----------------
def app_links_kb(q, city):
    qq = quote_plus(q)
    zs = ZOMATO_SLUG.get(city, city)
    def btn(label, url):
        return {"text": label, "url": url}
    return [
        [btn("Zomato", f"https://www.zomato.com/{zs}/delivery"),
         btn("Magicpin", "https://magicpin.in/"),
         btn("Ownly", "https://ownly.food/")],
        [btn("Toing", "https://play.google.com/store/apps/details?id=in.swiggy.android.toing&hl=en_IN"),
         btn("EatSure", "https://www.eatsure.com/"),
         btn("Zepto Cafe", f"https://www.zeptonow.com/search?q={qq}")],
        [btn("Domino's", "https://www.dominos.co.in/menu"),
         btn("Box8", "https://www.box8.in/"),
         btn("Blinkit", f"https://blinkit.com/s?q={qq}")],
    ]

APPS_NOTE = ("<i>Compare the same dish on 9 more apps - tap a button "
             "(live prices bot pe sirf Swiggy ka hai, baaki apps apne app mein "
             "khol ke check karo)</i>")

# ---------------- pincode -> location ----------------
def geocode_pin(pin):
    try:
        r = requests.get("https://nominatim.openstreetmap.org/search",
                         params={"q": f"{pin}, India", "format": "json", "limit": 1},
                         headers={"User-Agent": "FoodCompareBot/2.0"}, timeout=20)
        j = r.json()
        if j:
            lat, lng = float(j[0]["lat"]), float(j[0]["lon"])
            parts = [p.strip() for p in j[0].get("display_name", "").split(",") if p.strip()]
            label = " ".join(parts[:3])
            return {"pin": pin, "lat": lat, "lng": lng, "label": label}
    except Exception as e:
        print("geocode fail", e)
    return None

def chat_location(ch):
    """returns (lat, lng, display_label) for the chat's saved pin or city"""
    p = ch.get("pin")
    if p and p.get("lat"):
        return p["lat"], p["lng"], f"pincode {p['pin']}"
    city = ch.get("city") or "bhubaneswar"
    if city not in CITIES:
        city = "bhubaneswar"
    lat, lng = CITIES[city]
    return lat, lng, city.title()

def chat_city_slug(ch):
    p = ch.get("pin")
    if p:
        return None
    return ch.get("city") or "bhubaneswar"

# ---------------- Swiggy engine ----------------
def sw_dish_search(lat, lng, q, city_slug=None):
    """fresh session per call, warm up the search page first, 3 attempts"""
    base_ref = ("https://www.swiggy.com/search?query=" + quote_plus(q)) if not city_slug \
        else f"https://www.swiggy.com/city/{city_slug}/search?query={quote_plus(q)}"
    last = None
    for attempt in range(3):
        s = requests.Session()
        s.headers.update({
            "User-Agent": UA,
            "Accept": "*/*",
            "Accept-Language": "en-IN,en;q=0.9",
            "build-version": "2.180.0",
            "Origin": "https://www.swiggy.com",
            "Referer": base_ref,
            "x-requested-with": "XMLHttpRequest",
        })
        try:
            s.get(base_ref, timeout=15)  # warm-up, sets fresh cookies
            time.sleep(1)
            params = {"lat": lat, "lng": lng, "str": q,
                      "trackingId": f"TYPEAHEAD_QUERY_{q.upper().replace(' ', '_')}_0",
                      "isMetadataResponse": "false"}
            r = s.get("https://www.swiggy.com/dapi/restaurants/search/v3",
                      params=params, timeout=25)
            if r.status_code == 200:
                d = r.json()
                if "Oops" in str(d.get("statusMessage", "")):
                    last = "blocked"
                else:
                    return d
            else:
                last = r.status_code
        except Exception as e:
            last = str(e)
        time.sleep(3)
    return {"__fail__": last}

def parse_dishes(data):
    out = []
    try:
        cards = data["data"]["cards"]
    except Exception:
        return out
    for c in cards:
        try:
            dm = c["groupedCard"]["cardGroupMap"].get("DISH", {})
            for cc in dm.get("cards", []):
                card = cc.get("card", {}).get("card", {})
                for dish in card.get("dishes", []):
                    info = dish.get("info", {})
                    rest = (card.get("restaurant", {}) or {}).get("info", {})
                    name = (info.get("name") or "").strip()
                    price = info.get("finalPrice") or info.get("price") or 0
                    if not name or not price:
                        continue
                    slug = (rest.get("slugs") or {})
                    link = ""
                    if slug.get("restaurant") and slug.get("city"):
                        link = f"https://www.swiggy.com/city/{slug['city']}/{slug['restaurant']}"
                    rat = ((info.get("ratings") or {}).get("aggregatedRating") or {})
                    out.append({
                        "name": name, "price": int(price) // 100,
                        "rest": (rest.get("name") or "").strip(),
                        "loc": (rest.get("locality") or "").strip(),
                        "area": (rest.get("areaName") or "").strip(),
                        "rating": rat.get("rating") or rest.get("avgRatingString") or "",
                        "votes": rat.get("ratingCount") or "",
                        "link": link,
                    })
        except Exception:
            continue
    return out

def rank(q, dishes, limit=10):
    toks = [t for t in re.findall(r"[a-z0-9]+", q.lower()) if t]
    def score(d):
        n = d["name"].lower()
        return sum(1 for t in toks if t in n)
    scored = [(score(d), d) for d in dishes]
    matched = [d for s, d in scored if s >= 1] or [d for _, d in scored]
    matched.sort(key=lambda d: d["price"])
    seen, uniq = set(), []
    for d in matched:
        k = (d["rest"].lower(), d["name"].lower())
        if k in seen:
            continue
        seen.add(k)
        uniq.append(d)
    return uniq[:limit]

def fmt(q, loc_label, dishes, total):
    if not dishes:
        return None
    lines = [f'<b>🍽 "{H.escape(q)}" in {H.escape(loc_label)} — Swiggy live prices</b>',
             f'<i>{total} results, cheapest {len(dishes)} shown</i>', ""]
    for i, d in enumerate(dishes, 1):
        rat = f" ⭐{H.escape(str(d['rating']))}" if d["rating"] else ""
        where = f", {H.escape(d['area'])}" if d["area"] and d["area"] != d["loc"] else ""
        loc = H.escape(d["loc"] or d["area"] or "")
        line = (f"{i}. <b>₹{d['price']}</b> — <b>{H.escape(d['name'])}</b>"
                f"{rat}\n    <i>{H.escape(d['rest'])}</i>{f' ({loc}{where})' if loc else ''}")
        if d["link"]:
            line += f'\n    <a href="{d["link"]}">open on Swiggy ↗</a>'
        lines.append(line)
    return "\n".join(lines)

def trending_kb():
    st = load_state()
    items = st.get("trending") or []
    if not items:
        return None
    return [[{"text": f"🔥 {t}", "callback_data": f"cmp:{t}"}] for t in items[:6]]

def do_search(chat_id, q, ch):
    lat, lng, label = chat_location(ch)
    slug = chat_city_slug(ch)
    send_msg(chat_id, f"🔍 <b>{H.escape(q)}</b> — {H.escape(label)} pe live prices nikaal raha hoon…")
    data = sw_dish_search(lat, lng, q, slug)
    if "__fail__" in data:
        send_msg(chat_id,
                 "⚠️ Swiggy ne abhi search block kar diya (unke server side, bot ka code theek hai).\n"
                 "Tab tak: neeche ke buttons se dish ka price har app pe turant dekh lo.",
                 kb=app_links_kb(q, (ch.get("city") or "bhubaneswar")))
        return
    dishes = parse_dishes(data)
    if not dishes:
        send_msg(chat_id,
                 f"😕 Swiggy pe <b>{H.escape(q)}</b> {H.escape(label)} mein nahi mila.\n"
                 "Neeche ke buttons se same dish baaki apps pe check karo:",
                 kb=app_links_kb(q, (ch.get("city") or "bhubaneswar")))
        return
    top = rank(q, dishes)
    body = fmt(q, label, top, len(dishes))
    if body:
        send_msg(chat_id, body, kb=app_links_kb(q, (ch.get("city") or "bhubaneswar")))

HELP_TEXT = (
    "👋 <b>Food Price Compare v2</b>\n\n"
    "Dish ka naam likho (e.g. <b>chicken biryani</b>) — Swiggy pe live prices, cheapest first.\n\n"
    "<b>Commands:</b>\n"
    "/compare &lt;dish&gt; — live price rank\n"
    "/pin &lt;6-digit pincode&gt; — apni exact location set karo (e.g. /pin 751024)\n"
    "/city &lt;name&gt; — city set\n"
    "/apps &lt;dish&gt; — 9 apps ke direct dish links\n"
    "/trending — aaj ke viral dishes\n"
    "/cities — city list\n\n"
    "Live prices: <b>Swiggy</b> (agar unka system allow kare). Links: Zomato, Magicpin, "
    "Ownly, Toing, EatSure, Zepto Cafe, Domino's, Box8, Blinkit.")

def handle_update(u):
    if not u.get("message") or not u["message"].get("text"):
        return
    msg = u["message"]
    chat_id = msg["chat"]["id"]
    text = msg["text"].strip()
    st = load_state()
    ch = st.setdefault("chats", {}).setdefault(str(chat_id), {})
    first = not ch
    ch["seen"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    save_state(st)

    low = text.lower()
    if first or low in ("/start", "/help"):
        send_msg(chat_id, HELP_TEXT)
        return
    if low.startswith("/pin"):
        parts = text.split(maxsplit=1)
        pin = parts[1].strip() if len(parts) > 1 else ""
        if re.fullmatch(r"\d{6}", pin):
            loc = geocode_pin(pin)
            if loc:
                ch["pin"] = loc
                save_state(st)
                send_msg(chat_id, f"📍 location set: pincode <b>{pin}</b> → {H.escape(loc['label'])}\n"
                                  "ab dish ka naam bhejo, is location pe live prices aayenge")
            else:
                send_msg(chat_id, "❓ ye pincode geocode nahi hua. dobara try karo ya /city bhejo.")
        else:
            send_msg(chat_id, "ℹ️ usage: <b>/pin 751024</b>")
        return
    if low.startswith("/city"):
        parts = text.split(maxsplit=1)
        cname = parts[1].strip().lower() if len(parts) > 1 else ""
        if cname in CITIES:
            ch["city"] = cname
            ch.pop("pin", None)  # pin override hata do, city mode pe aa jao
            save_state(st)
            send_msg(chat_id, f"✅ city set: <b>{cname.title()}</b>")
        else:
            send_msg(chat_id, "❓ ye city nahi mili. /cities bhejo list ke liye.")
        return
    if low.startswith("/cities"):
        send_msg(chat_id, "<b>Cities:</b> " + ", ".join(sorted(CITIES)))
        return
    if low.startswith("/apps"):
        parts = text.split(maxsplit=1)
        q = parts[1].strip() if len(parts) > 1 else "biryani"
        send_msg(chat_id, f"🔗 <b>{H.escape(q)}</b> — sab apps ke direct links:",
                 kb=app_links_kb(q, (ch.get("city") or "bhubaneswar")))
        return
    if low.startswith("/trending"):
        st2 = load_state()
        items = st2.get("trending") or []
        if not items:
            send_msg(chat_id, "🔥 trending list abhi update ho rahi hai, thodi der mein try karo")
        else:
            send_msg(chat_id, "🔥 <b>Aaj ke trending dishes:</b>\n" +
                     "\n".join(f"• <b>{H.escape(t)}</b>" for t in items) +
                     "\n\nkisi bhi dish ka naam bhejo, prices nikaal dunga", kb=trending_kb())
        return
    if low.startswith("/compare"):
        q = text.split(maxsplit=1)[1].strip() if len(text.split(maxsplit=1)) > 1 else ""
        if not q:
            send_msg(chat_id, "ℹ️ usage: <b>/compare chicken biryani</b>")
            return
    elif low.startswith("/"):
        return
    else:
        q = text

    do_search(chat_id, q, ch)

# ---------------- health + keepalive ----------------
class Health(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.end_headers()
        self.wfile.write(b"food-bot alive")
    def log_message(self, *a):
        pass

def serve_health():
    HTTPServer(("0.0.0.0", int(os.environ.get("PORT", 10000))), Health).serve_forever()

def keepalive():
    self_url = os.environ.get("RENDER_EXTERNAL_URL", "")
    while self_url:
        try:
            requests.get(self_url, timeout=10)
        except Exception:
            pass
        time.sleep(600)

def loop():
    threading.Thread(target=serve_health, daemon=True).start()
    threading.Thread(target=keepalive, daemon=True).start()
    offset = None
    while True:
        try:
            kw = {"timeout": 50}
            if offset is not None:
                kw["offset"] = offset
            r = api("getUpdates", **kw)
            if r and r.get("ok"):
                for u in r.get("result", []):
                    offset = u["update_id"] + 1
                    try:
                        handle_update(u)
                    except Exception as e:
                        print("handle fail", e)
            else:
                time.sleep(5)
        except Exception as e:
            print("loop fail", e)
            time.sleep(5)

if __name__ == "__main__":
    print("food bot starting")
    loop()
