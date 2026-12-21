#!/usr/bin/env python3
"""Food compare bot - live dish price ranking on Indian food delivery (Swiggy engine, v1).
Commands: /start /city <name> /compare <dish> | plain text, /trending /help"""
import json, os, time, re, html as H, threading, requests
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

# ---------------- Swiggy engine ----------------
_session_cache = {"s": None, "ts": 0}

def sw_session():
    if _session_cache["s"] and time.time() - _session_cache["ts"] < 1800:
        return _session_cache["s"]
    s = requests.Session()
    s.headers.update({
        "User-Agent": UA,
        "Accept": "*/*",
        "Accept-Language": "en-IN,en;q=0.9",
        "build-version": "2.180.0",
        "Origin": "https://www.swiggy.com",
        "Referer": "https://www.swiggy.com/",
        "x-requested-with": "XMLHttpRequest",
    })
    try:
        s.get("https://www.swiggy.com/", timeout=15)
    except Exception as e:
        print("warmup fail", e)
    _session_cache["s"] = s
    _session_cache["ts"] = time.time()
    return s

def sw_dish_search(lat, lng, q, city_slug):
    s = sw_session()
    url = "https://www.swiggy.com/dapi/restaurants/search/v3"
    params = {"lat": lat, "lng": lng, "str": q,
              "trackingId": f"TYPEAHEAD_QUERY_{q.upper().replace(' ', '_')}_0",
              "isMetadataResponse": "false"}
    s.headers["Referer"] = f"https://www.swiggy.com/city/{city_slug}/search?query={q}"
    last = None
    for attempt in range(3):
        try:
            r = s.get(url, params=params, timeout=25)
            if r.status_code == 429:
                time.sleep(3)
                continue
            d = r.json()
            if r.status_code == 200:
                return d
            last = r.status_code
        except Exception as e:
            last = e
        time.sleep(2)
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
        hit = sum(1 for t in toks if t in n)
        return hit
    scored = [(score(d), d) for d in dishes]
    matched = [d for s, d in scored if s >= 1] or [d for _, d in scored]
    matched.sort(key=lambda d: d["price"])
    # dedupe by (restaurant, dish) keep cheapest
    seen, uniq = set(), []
    for d in matched:
        k = (d["rest"].lower(), d["name"].lower())
        if k in seen:
            continue
        seen.add(k)
        uniq.append(d)
    return uniq[:limit]

def fmt(q, city, dishes, total):
    if not dishes:
        return None
    lines = [f'<b>\U0001F37D "{H.escape(q)}" in {city.title()} \u2014 prices live right now</b>',
             f'<i>{total} results, cheapest {len(dishes)} shown</i>', ""]
    for i, d in enumerate(dishes, 1):
        rat = f" \u2b50{H.escape(str(d['rating']))}" if d["rating"] else ""
        where = f", {H.escape(d['area'])}" if d["area"] and d["area"] != d["loc"] else ""
        loc = H.escape(d["loc"] or d["area"] or "")
        line = (f"{i}. <b>\u20b9{d['price']}</b> \u2014 <b>{H.escape(d['name'])}</b>"
                f"{rat}\n    <i>{H.escape(d['rest'])}</i>{f' ({loc}{where})' if loc else ''}")
        if d["link"]:
            line += f'\n    <a href="{d["link"]}">open on Swiggy \u2197</a>'
        lines.append(line)
    return "\n".join(lines)

def trending_kb():
    st = load_state()
    items = st.get("trending") or []
    if not items:
        return None
    return [[{"text": f"\U0001F525 {t}", "callback_data": f"cmp:{t}"}] for t in items[:6]]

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
        send_msg(chat_id,
            f"\U0001F44B <b>Food Price Compare</b>\n\nMain dish likho (e.g. <b>chicken biryani</b>) \u2014 "
            f"main live prices nikal ke cheapest se rank kar dunga.\n\n"
            f"/compare &lt;dish&gt; \u2014 price rank\n/trending \u2014 aaj ke viral dishes\n"
            f"/city &lt;name&gt; \u2014 city set (abhi: <b>{(ch.get('city') or 'bhubaneswar').title()}</b>)\n\n"
            f"City default: <b>Bhubaneswar</b>")
        return
    if low.startswith("/city"):
        parts = text.split(maxsplit=1)
        cname = parts[1].strip().lower() if len(parts) > 1 else ""
        if cname in CITIES:
            ch["city"] = cname
            st["chats"][str(chat_id)] = ch
            save_state(st)
            send_msg(chat_id, f"\u2705 city set: <b>{cname.title()}</b>")
        else:
            send_msg(chat_id, "\u2753 ye city nahi mili. /cities bhejo list ke liye.")
        return
    if low.startswith("/cities"):
        send_msg(chat_id, "<b>Cities:</b> " + ", ".join(sorted(CITIES)))
        return
    if low.startswith("/trending"):
        st2 = load_state()
        items = st2.get("trending") or []
        if not items:
            send_msg(chat_id, "\U0001F525 trending list abhi update ho rahi hai, thodi der mein try karo")
        else:
            send_msg(chat_id, "\U0001F525 <b>Aaj ke trending dishes:</b>\n" +
                     "\n".join(f"\u2022 <b>{H.escape(t)}</b>" for t in items) +
                     "\n\nkisi bhi dish ka naam bhejo, prices nikaal dunga", kb=trending_kb())
        return
    if low.startswith("/compare"):
        q = text.split(maxsplit=1)[1].strip() if len(text.split(maxsplit=1)) > 1 else ""
    elif low.startswith("/"):
        return
    else:
        q = text

    city = ch.get("city") or "bhubaneswar"
    if city not in CITIES:
        city = "bhubaneswar"
    lat, lng = CITIES[city]
    send_msg(chat_id, f"\U0001F50D <b>{H.escape(q)}</b> \u2014 {city.title()} pe live prices nikaal raha hoon\u2026")
    data = sw_dish_search(lat, lng, q, city)
    if "__fail__" in data:
        send_msg(chat_id, "\u26a0\ufe0f Swiggy ne abhi search block kar diya, 1-2 min mein dobara bhejo. "
                          "Ye data provider ki taraf se aata hai, bot ka code theek hai.")
        return
    dishes = parse_dishes(data)
    if not dishes:
        send_msg(chat_id, f"\U0001F62F <b>{H.escape(q)}</b> {city.title()} mein Swiggy pe nahi mila. "
                          "Spelling try karo (jaise 'chicken biryani', 'masala dosa').")
        return
    top = rank(q, dishes)
    body = fmt(q, city, top, len(dishes))
    if body:
        send_msg(chat_id, body)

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
