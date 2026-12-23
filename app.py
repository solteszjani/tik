"""BRFK TIK – Tevékenység Irányítási Központ (Flask backend). Indítás: python app.py → http://127.0.0.1:5000"""
import json, os, threading, time, uuid, secrets
from io import BytesIO
from functools import wraps
from werkzeug.security import generate_password_hash, check_password_hash
from flask import session, g, has_request_context
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from flask import Flask, jsonify, request, send_file

BASE = os.path.dirname(os.path.abspath(__file__))
DB = os.path.join(BASE, "data.json")
COLS = ["officers", "cars", "shifts", "callsigns", "departments", "units", "folders", "contacts", "log", "archive", "ranks", "regions", "plans"]
# Személyes adminisztrációs elemek: minden rekord a létrehozó felhasználóhoz kötődik.
USER_SCOPED_COLS = {"officers", "cars", "shifts", "callsigns", "departments", "units", "folders", "contacts", "plans"}
ST = {"kuldheto": "Küldhető", "intezkedik": "Intézkedik", "szuneten": "Szüneten", "egyeb": "Egyéb feladat"}
app = Flask(__name__, static_folder=os.path.join(BASE, "static"), static_url_path="/static")
app.secret_key = os.environ.get("SECRET_KEY", "brfk-tik-local-secret-change-this")
app.config.update(SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax")
LOCK = threading.Lock()
DEFAULT_RANKS = ["r. örm.", "r. törm.", "r. ftörm.", "r. azls.", "r. zls.", "r. tzls.", "r. ftzls.", "r. hdgy.", "r. fhdgy.", "r. szds.", "r. őrgy.", "r. alez.", "r. ezds."]

def current_user():
    uid = session.get("user_id")
    if not uid: return None
    d = load()
    return next((u for u in d.get("users", []) if u.get("id") == uid), None)

def require_login(fn):
    @wraps(fn)
    def wrapped(*args, **kwargs):
        if not current_user(): return jsonify({"error": "Bejelentkezés szükséges."}), 401
        return fn(*args, **kwargs)
    return wrapped

@app.before_request
def protect_api():
    if request.path.startswith("/api/") and request.path not in ("/api/auth/login", "/api/auth/register", "/api/auth/me", "/api/public/ranks"):
        if not current_user(): return jsonify({"error": "Bejelentkezés szükséges."}), 401



def now():
    return int(time.time() * 1000)


def _neon_url():
    return os.environ.get("DATABASE_URL") or os.environ.get("NEON_DATABASE_URL")


_NEON_READY = False
_NEON_LOCK = threading.Lock()


def _neon_connect():
    try:
        import psycopg
    except ImportError as exc:
        raise RuntimeError("Neon SQL használatához telepítsd: pip install 'psycopg[binary]' ") from exc
    return psycopg.connect(_neon_url(), sslmode="require")


def _ensure_neon():
    global _NEON_READY
    if _NEON_READY:
        return
    with _NEON_LOCK:
        if _NEON_READY:
            return
        with _neon_connect() as conn:
            conn.execute("CREATE TABLE IF NOT EXISTS brfk_tik_state (id SMALLINT PRIMARY KEY CHECK (id = 1), data JSONB NOT NULL, updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW())")
        _NEON_READY = True


def _default_state():
    d = {c: [] for c in COLS}
    d["users"] = []
    d["ranks"] = DEFAULT_RANKS.copy()
    d["regions"] = [{"id": "region-unassigned", "name": "Régió nélkül"}]
    return d


def load():
    # Egy HTTP-kérésen belül csak egyszer olvassuk be a teljes állapotot.
    if has_request_context() and hasattr(g, '_brfk_state'):
        return g._brfk_state
    if _neon_url():
        _ensure_neon()
        with _neon_connect() as conn:
            row = conn.execute("SELECT data FROM brfk_tik_state WHERE id=1").fetchone()
        d = row[0] if row else _default_state()
        if not row:
            save(d)
    else:
        d = {}
        if os.path.exists(DB):
            with open(DB, encoding="utf-8") as f:
                d = json.load(f)
        for c in COLS: d.setdefault(c, [])
        d.setdefault("users", [])
        d.setdefault("ranks", DEFAULT_RANKS.copy())
        if not d.get("regions"):
            d["regions"] = [{"id": "region-unassigned", "name": "Régió nélkül"}]
    for c in COLS: d.setdefault(c, [])
    d.setdefault("users", [])
    d.setdefault("ranks", DEFAULT_RANKS.copy())
    if not d.get("regions"):
        d["regions"] = [{"id": "region-unassigned", "name": "Régió nélkül"}]
    for unit in d.get("units", []):
        if not unit.get("region_id") or not any(r.get("id") == unit.get("region_id") for r in d["regions"]):
            unit["region_id"] = d["regions"][0]["id"]
    normalized_ranks = []
    for item in d.get("ranks", []):
        value = str(item.get("name", "")).strip() if isinstance(item, dict) else str(item).strip()
        if value and value not in normalized_ranks: normalized_ranks.append(value)
    d["ranks"] = normalized_ranks or DEFAULT_RANKS.copy()
    for item in d.get("log", []): item.setdefault("actor", "Korábbi rendszerbejegyzés")
    for unit in d.get("units", []):
        unit.setdefault("status_history", [])
        if not unit["status_history"]:
            unit["status_history"].append({"status": unit.get("status", "kuldheto"), "at": unit.get("since", unit.get("created", now())), "actor": "Rendszer (korábbi adat)"})
    if has_request_context():
        g._brfk_state = d
    return d


def save(d):
    if _neon_url():
        _ensure_neon()
        from psycopg.types.json import Jsonb
        with _neon_connect() as conn:
            conn.execute("INSERT INTO brfk_tik_state (id, data, updated_at) VALUES (1, %s, NOW()) ON CONFLICT (id) DO UPDATE SET data=EXCLUDED.data, updated_at=NOW()", (Jsonb(d),))
        if has_request_context(): g._brfk_state = d
        return
    with open(DB + ".tmp", "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=1)
    os.replace(DB + ".tmp", DB)
    if has_request_context(): g._brfk_state = d


def uname(d, u):
    c = next((x for x in d["callsigns"] if x["id"] == u.get("callsign")), None)
    return c["name"] if c else u.get("label") or u.get("code", "törölt hívónév")


def log(d, text, unit="", kind="status"):
    actor = current_user()
    actor_name = actor.get("name") if actor else "Rendszer"
    d["log"].append({"id": uuid.uuid4().hex[:8], "ts": now(), "unit": unit, "text": text, "kind": kind, "actor": actor_name})
    d["log"] = d["log"][-1500:]


def shift_end(d, sid, ref=None):
    """A kiválasztott szolgálati idő tényleges lejárata (ms), Budapest időzónában."""
    sh = next((x for x in d["shifts"] if str(x["id"]) == str(sid)), None)
    if not sh:
        return None
    tz = ZoneInfo("Europe/Budapest")
    # Vercel futtatókörnyezete jellemzően UTC; a szolgálati időket magyar helyi
    # idő szerint kell értelmezni, nem a szerver helyi időzónája szerint.
    if ref is None:
        ref = datetime.now(tz)
    elif isinstance(ref, (int, float)):
        ref = datetime.fromtimestamp(ref / 1000, tz)
    elif ref.tzinfo is None:
        ref = ref.replace(tzinfo=tz)
    else:
        ref = ref.astimezone(tz)
    (h1, m1), (h2, m2) = [map(int, sh[k].split(":")) for k in ("from", "to")]
    for off in (-1, 0, 1):
        start = (ref + timedelta(days=off)).replace(hour=h1, minute=m1, second=0, microsecond=0)
        end = start.replace(hour=h2, minute=m2)
        if end <= start:
            end += timedelta(days=1)
        if end > ref:
            return int(end.timestamp() * 1000)
    return None


def archive_unit(d, u, reason, ts=None):
    ts = ts or now()
    g = lambda c, i: next((x for x in d[c] if x["id"] == i), {})
    person = lambda o: {"name": o.get("name", "—"), "rank": o.get("rank", ""), "perms": o.get("perms", [])}
    sh, name = g("shifts", u.get("shift")), uname(d, u)
    d["archive"].append({
        "id": uuid.uuid4().hex[:8], "ts": ts, "date": datetime.fromtimestamp(ts / 1000).strftime("%Y-%m-%d"),
        "reason": reason, "unitName": name, "code": u.get("code", ""), "status": u["status"],
        "leader": person(g("officers", u.get("leader"))), "partner": person(g("officers", u.get("partner"))),
        "shift": f"{sh.get('from', '?')}-{sh.get('to', '?')}", "car": g("cars", u.get("car")).get("plate", "—"),
        "loc": u.get("loc", ""), "note": u.get("note", ""), "report": u.get("report", ""),
        "owner_id": u.get("owner_id"), "owner_name": next((x.get("name") for x in d.get("users", []) if x.get("id") == u.get("owner_id")), "Ismeretlen"),
        "region_id": u.get("region_id"), "region_name": next((r.get("name") for r in d.get("regions", []) if r.get("id") == u.get("region_id")), "Régió nélkül"),
        "events": [{"ts": l["ts"], "kind": l["kind"], "text": l["text"], "actor": l.get("actor", "Rendszer")} for l in d["log"]
                   if l["unit"] == name and l["ts"] >= u.get("created", 0)],
        "src": {k: u.get(k) for k in ("code", "callsign", "leader", "partner", "shift", "car", "owner_id", "region_id")},
        "vehicle_data": dict(g("cars", u.get("car"))),
        "shift_data": dict(sh) if sh else {},
        "leader_data": dict(g("officers", u.get("leader"))),
        "partner_data": dict(g("officers", u.get("partner"))),
    })
    # Teljes egységpillanatkép: a PDF-ben a régebbi és az újonnan archivált
    # egységek összes rendelkezésre álló mezője megjeleníthető.
    d["archive"][-1]["unit_data"] = dict(u)
    d["units"] = [x for x in d["units"] if x["id"] != u["id"]]
    log(d, f"Archiválva: {reason}.", name)
    actor = current_user()
    d["archive"][-1]["archived_by"] = actor.get("name") if actor else "Rendszer"
    d["archive"][-1]["events"].append({
        "ts": ts, "kind": "archive", "text": f"Egység archiválva: {reason}.",
        "actor": d["archive"][-1]["archived_by"]
    })


def sweep(d):
    """Lejárt szolgálatok archiválása és tervezett éjszakai egységek automatikus aktiválása."""
    ch = False
    # Tervezetből egység 1 perccel a szolgálat kezdete előtt automatikusan aktiválódik.
    for plan in list(d.get("plans", [])):
        if not plan.get("activated") and plan.get("activationAt", 0) <= now():
            actor_id = plan.get("owner_id")
            region_id = plan.get("region_id") or d.get("regions", [{}])[0].get("id", "region-unassigned")
            d["seq"] = d.get("seq", 0) + 1
            u = {"id": uuid.uuid4().hex[:8], "code": f"ÉJSZAKAI-{d['seq']:03d}",
                 "callsign": plan.get("callsign") or None, "leader": plan.get("leader") or None, "partner": plan.get("partner") or None, "shift": plan.get("shift") or None, "car": plan.get("car") or None,
                 "status": "kuldheto", "report": "", "note": "Éjszakai szolgálat", "loc": "",
                 "breakEnd": None, "since": plan["activationAt"], "created": plan["activationAt"],
                 "endAt": plan["endAt"], "owner_id": actor_id, "region_id": region_id,
                 "night_plan": True, "label": "Éjszakai szolgálat", "planned_from": plan["from"], "planned_to": plan["to"],
                 "status_history": [{"status":"kuldheto", "at":plan["activationAt"], "actor":"Rendszer", "details":"Tervezet automatikus aktiválása"}]}
            d["units"].append(u)
            plan["activated"] = True; plan["unit_id"] = u["id"]
            log(d, "Tervezet automatikusan aktív egységgé vált: Éjszakai szolgálat.", "Éjszakai szolgálat")
            ch = True
    for u in list(d["units"]):
        if not u.get("endAt"):
            u["endAt"] = shift_end(d, u.get("shift"))
            ch = ch or bool(u["endAt"])
        if u.get("endAt") and u["endAt"] <= now():
            archive_unit(d, u, "Szolgálati idő lejárt", u["endAt"])
            ch = True
    return ch


def descendants(items, key, root):
    ids, grew = {root}, True
    while grew:
        grew = False
        for x in items:
            if x.get(key) in ids and x["id"] not in ids:
                ids.add(x["id"])
                grew = True
    return ids


@app.get("/api/public/ranks")
def public_ranks():
    # A nyilvános regisztrációs lista mindig egyszerű szöveges neveket ad vissza.
    ranks = load().get("ranks", DEFAULT_RANKS)
    return jsonify([str(x.get("name", "")) if isinstance(x, dict) else str(x) for x in ranks if (x.get("name") if isinstance(x, dict) else x)])

@app.get("/api/auth/me")
def auth_me():
    u = current_user()
    if not u: return jsonify({"authenticated": False})
    return jsonify({"authenticated": True, "user": {k: u.get(k) for k in ("id", "name", "rank", "department", "created")}})

@app.post("/api/auth/register")
def auth_register():
    b = request.get_json(force=True)
    name = str(b.get("name", "")).strip(); rank = str(b.get("rank", "")).strip()
    department = str(b.get("department", "")).strip(); password = str(b.get("password", ""))
    if not all((name, rank, department, password)): return jsonify({"error": "Minden mező kitöltése kötelező."}), 400
    if department not in {"I.", "II.", "III.", "IV."}: return jsonify({"error": "Érvénytelen osztály. Válassz az I., II., III. vagy IV. osztály közül."}), 400
    if len(password) < 8: return jsonify({"error": "A jelszó legalább 8 karakter legyen."}), 400
    with LOCK:
        d = load()
        if any(x.get("name", "").casefold() == name.casefold() for x in d["users"]): return jsonify({"error": "Ezzel a névvel már létezik felhasználó."}), 409
        if rank not in d["ranks"]: return jsonify({"error": "Érvénytelen rendfokozat."}), 400
        u = {"id": uuid.uuid4().hex, "name": name, "rank": rank, "department": department, "password": generate_password_hash(password), "created": now()}
        d["users"].append(u);
        for unit in d.get("units", []):
            if not unit.get("owner_id"): unit["owner_id"] = u["id"]
        save(d); session["user_id"] = u["id"]
        return jsonify({"ok": True, "user": {k:u[k] for k in ("id","name","rank","department")}})

@app.post("/api/auth/login")
def auth_login():
    b = request.get_json(force=True); name = str(b.get("name", "")).strip(); password = str(b.get("password", ""))
    d = load(); u = next((x for x in d["users"] if x.get("name", "").casefold() == name.casefold()), None)
    if not u or not check_password_hash(u.get("password", ""), password): return jsonify({"error": "Hibás név vagy jelszó."}), 401
    session.clear(); session["user_id"] = u["id"]
    return jsonify({"ok": True, "user": {k:u[k] for k in ("id","name","rank","department")}})

@app.post("/api/auth/profile")
def auth_profile_update():
    actor = current_user()
    if not actor:
        return jsonify({"error": "Bejelentkezés szükséges."}), 401
    b = request.get_json(force=True)
    name = str(b.get("name", "")).strip()
    rank = str(b.get("rank", "")).strip()
    department = str(b.get("department", "")).strip()
    new_password = str(b.get("new_password", ""))
    current_password = str(b.get("current_password", ""))
    if not all((name, rank, department)):
        return jsonify({"error": "A név, rendfokozat és osztály megadása kötelező."}), 400
    if department not in {"I.", "II.", "III.", "IV."}:
        return jsonify({"error": "Érvénytelen osztály."}), 400
    with LOCK:
        d = load()
        user = next((x for x in d.get("users", []) if x.get("id") == actor.get("id")), None)
        if not user:
            return jsonify({"error": "A felhasználói fiók nem található."}), 404
        if rank not in d.get("ranks", DEFAULT_RANKS):
            return jsonify({"error": "Érvénytelen rendfokozat."}), 400
        if any(x.get("id") != user.get("id") and x.get("name", "").casefold() == name.casefold() for x in d.get("users", [])):
            return jsonify({"error": "Ezzel a névvel már létezik felhasználó."}), 409
        if new_password:
            if not check_password_hash(user.get("password", ""), current_password):
                return jsonify({"error": "A jelszó módosításához add meg a jelenlegi jelszavad."}), 403
            if len(new_password) < 8:
                return jsonify({"error": "Az új jelszó legalább 8 karakter legyen."}), 400
            user["password"] = generate_password_hash(new_password)
        user.update(name=name, rank=rank, department=department)
        save(d)
        return jsonify({"ok": True, "user": {k: user.get(k) for k in ("id", "name", "rank", "department", "created")}})

@app.post("/api/auth/logout")
def auth_logout():
    session.clear(); return jsonify({"ok": True})

@app.get("/service-worker.js")
def service_worker():
    return "self.addEventListener('fetch', () => {});", 200, {"Content-Type": "application/javascript"}

@app.get("/")
def index():
    return app.send_static_file("index.html")


@app.get("/api/state")
def state():
    with LOCK:
        d = load()
        changed = False
        for u in d["units"]:  # lejárt szünet -> automatikusan küldhető
            if u["status"] == "szuneten" and u.get("breakEnd") and u["breakEnd"] <= now():
                u.update(status="kuldheto", breakEnd=None, since=now())
                log(d, "A 45 perces szünet lejárt, az egység automatikusan Küldhető státuszba került.", uname(d, u))
                changed = True
        changed |= sweep(d)
        if changed:
            save(d)
        d["now"] = now()
        actor = current_user()
        # A személyes adminisztrációs listák csak a belépett felhasználó saját rekordjait adják vissza.
        if actor:
            for col in USER_SCOPED_COLS:
                d[col] = [item for item in d.get(col, []) if item.get("owner_id") == actor.get("id")]
        d["users"] = [{k:u.get(k) for k in ("id","name","rank","department")} for u in d.get("users", [])]
        d["ranks"] = [{"id": str(i), "name": r} if isinstance(r, str) else r for i, r in enumerate(d.get("ranks", []))]
        return jsonify(d)


@app.post("/api/<col>")
def add(col):
    if col not in COLS:
        return {"error": "ismeretlen"}, 404
    b = request.get_json(force=True)
    with LOCK:
        d = load()
        b["id"] = uuid.uuid4().hex[:8]
        actor = current_user()
        if col in USER_SCOPED_COLS and col != "units":
            b["owner_id"] = actor.get("id") if actor else None
        if col == "regions":
            name = str(b.get("name", "")).strip()
            if not name or any(x.get("name", "").casefold() == name.casefold() for x in d["regions"]): return jsonify({"error": "Üres vagy már létező régiónév."}), 400
            d["regions"].append({"id": b["id"], "name": name}); save(d); return jsonify(d["regions"][-1])
        if col == "ranks":
            name = str(b.get("name", "")).strip()
            if not name or name in d["ranks"]: return jsonify({"error": "Üres vagy már létező rendfokozat."}), 400
            d["ranks"].append(name); save(d); return jsonify({"id": str(len(d["ranks"])-1), "name": name})
        if col == "plans":
            actor = current_user()
            # Kezdési/befejezési időt a kiválasztott szolgálati időből veszünk,
            # kézi időmező nincs. Ha nincs kiválasztva, éjszakai alapértelmezés: 18:00–06:00.
            selected_shift = next((x for x in d.get("shifts", []) if str(x.get("id")) == str(b.get("shift", ""))), None)
            start_s = (selected_shift or {}).get("from", "18:00")
            end_s = (selected_shift or {}).get("to", "06:00")
            try:
                tz = ZoneInfo("Europe/Budapest")
                today = datetime.now(tz).date()
                start_dt = datetime.strptime(start_s, "%H:%M").replace(year=today.year, month=today.month, day=today.day, tzinfo=tz)
                if start_dt <= datetime.now(tz): start_dt += timedelta(days=1)
                end_dt = datetime.strptime(end_s, "%H:%M").replace(year=start_dt.year, month=start_dt.month, day=start_dt.day, tzinfo=tz)
                if end_dt <= start_dt: end_dt += timedelta(days=1)
            except Exception: return jsonify({"error":"A kiválasztott szolgálati idő érvénytelen."}), 400
            b.update({"owner_id":actor.get("id"), "from":start_s, "to":end_s, "startAt":int(start_dt.timestamp()*1000), "endAt":int(end_dt.timestamp()*1000), "activationAt":int(start_dt.timestamp()*1000)-60000, "activated":False, "created":now()})
            d["plans"].append(b); save(d); return jsonify(b)
        if col == "units":
            region_id = str(b.get("region_id", ""))
            if not any(r.get("id") == region_id for r in d.get("regions", [])):
                return jsonify({"error": "Válassz érvényes régiót az egységhez."}), 400
            actor = current_user()
            b["owner_id"] = actor["id"] if actor else None
            b["region_id"] = region_id
            d["seq"] = d.get("seq", 0) + 1
            b.update(code=f"EGYSÉG-{d['seq']:03d}", status="kuldheto", report="", note="", loc="", breakEnd=None, since=now(), created=now(), endAt=shift_end(d, b.get("shift")))
            log(d, "Az egység szolgálatba állt (Küldhető).", uname(d, b))
        if col == "log":
            actor = current_user()
            b.update(ts=now(), kind="note", actor=actor.get("name") if actor else "Rendszer")
        else:
            d[col].append(b)
        if col == "log":
            d["log"].append(b)
        save(d)
        return jsonify(b)


@app.put("/api/<col>/<i>")
def update(col, i):
    if col not in COLS:
        return {"error": "ismeretlen"}, 404
    b = request.get_json(force=True)
    b.pop("id", None)
    with LOCK:
        d = load()
        if col == "regions":
            o = next((x for x in d["regions"] if x["id"] == i), None)
            if not o: return jsonify({"error": "Nincs ilyen régió."}), 404
            name = str(b.get("name", "")).strip()
            if not name: return jsonify({"error": "A régió neve kötelező."}), 400
            if any(x["id"] != i and x.get("name", "").casefold() == name.casefold() for x in d["regions"]): return jsonify({"error": "Ilyen nevű régió már létezik."}), 400
            o["name"] = name; save(d); return jsonify(o)
        if col == "ranks":
            try: ix = int(i)
            except: return {"error":"Érvénytelen rendfokozat"}, 404
            if ix < 0 or ix >= len(d["ranks"]): return {"error":"Nincs ilyen rendfokozat"}, 404
            name = str(b.get("name", "")).strip()
            if not name: return {"error":"A megnevezés kötelező"}, 400
            old = d["ranks"][ix]; d["ranks"][ix] = name
            for user in d.get("users", []):
                if user.get("rank") == old: user["rank"] = name
            save(d); return jsonify({"id":i,"name":name})
        o = next((x for x in d[col] if x["id"] == i), None)
        if not o:
            return {"error": "nincs ilyen elem"}, 404
        actor = current_user()
        if col in USER_SCOPED_COLS and (not actor or o.get("owner_id") != actor.get("id")):
            return jsonify({"error": "Ez a rekord nem a saját adminisztrációs adataid közé tartozik."}), 403
        if col == "units":
            if "region_id" in b and not any(r.get("id") == b["region_id"] for r in d.get("regions", [])):
                return jsonify({"error": "Érvénytelen régió."}), 400
            old, new = o["status"], b.get("status", o["status"])
            if "shift" in b and b["shift"] != o.get("shift"):
                b["endAt"] = shift_end(d, b["shift"])
            if "status" in b:
                if new == "szuneten":
                    if old != "szuneten":
                        b["breakEnd"] = now() + 45 * 60 * 1000  # 45 perc
                else:
                    b["breakEnd"] = None
                if new not in ("intezkedik", "egyeb"):
                    b.setdefault("note", "")
                if new != "intezkedik":
                    b.setdefault("loc", "")
            if new != old:
                b["since"] = now()
                o.setdefault("status_history", []).append({"status": new, "at": b["since"], "actor": current_user().get("name", "Ismeretlen") if current_user() else "Ismeretlen", "details": " – ".join(x for x in (b.get("loc"), b.get("note")) if x)})
                det = " – ".join(x for x in (b.get("loc"), b.get("note")) if x)
                log(d, f"Státusz: {ST[old]} → {ST[new]}" + (f" ({det})" if det else "") + ".", uname(d, o))
            elif new in ("intezkedik", "egyeb") and ("note" in b or "loc" in b):
                log(d, "A feladat adatai módosultak: " + " – ".join(x for x in (b.get("loc"), b.get("note")) if x) + ".", uname(d, o))
            if b.get("report") and b["report"] != o.get("report"):
                log(d, "Visszajelentés: " + b["report"], uname(d, o), "report")
        if col == "plans" and not o.get("activated") and "shift" in b:
            try:
                tz = ZoneInfo("Europe/Budapest")
                selected_shift = next((x for x in d.get("shifts", []) if str(x.get("id")) == str(b.get("shift", ""))), None)
                start_s = (selected_shift or {}).get("from", "18:00")
                end_s = (selected_shift or {}).get("to", "06:00")
                today = datetime.now(tz).date()
                start_dt = datetime.strptime(start_s, "%H:%M").replace(year=today.year, month=today.month, day=today.day, tzinfo=tz)
                if start_dt <= datetime.now(tz): start_dt += timedelta(days=1)
                end_dt = datetime.strptime(end_s, "%H:%M").replace(year=start_dt.year, month=start_dt.month, day=start_dt.day, tzinfo=tz)
                if end_dt <= start_dt: end_dt += timedelta(days=1)
                b.update({"from":start_s, "to":end_s, "startAt": int(start_dt.timestamp()*1000), "endAt": int(end_dt.timestamp()*1000), "activationAt": int(start_dt.timestamp()*1000)-60000})
            except Exception:
                return jsonify({"error": "A kiválasztott szolgálati idő érvénytelen."}), 400
        o.update(b)
        save(d)
        return jsonify(o)


@app.delete("/api/<col>/<i>")
def delete(col, i):
    if col not in COLS:
        return {"error": "ismeretlen"}, 404
    with LOCK:
        d = load()
        actor = current_user()
        if col in USER_SCOPED_COLS:
            owned = next((x for x in d.get(col, []) if x.get("id") == i), None)
            if not owned:
                return jsonify({"error": "Nincs ilyen saját rekord."}), 404
            if not actor or owned.get("owner_id") != actor.get("id"):
                return jsonify({"error": "Ez a rekord nem a saját adminisztrációs adataid közé tartozik."}), 403
        if col == "regions":
            if any(u.get("region_id") == i for u in d.get("units", [])):
                return jsonify({"error": "A régió nem törölhető, mert aktív egységek tartoznak hozzá. Helyezd át őket előbb."}), 409
            if len(d.get("regions", [])) <= 1:
                return jsonify({"error": "Legalább egy régiónak maradnia kell."}), 400
            d["regions"] = [r for r in d["regions"] if r.get("id") != i]
            save(d); return {"ok": True}
        if col == "ranks":
            try: ix = int(i)
            except: return {"error":"Érvénytelen rendfokozat"}, 404
            if ix < 0 or ix >= len(d["ranks"]): return {"error":"Nincs ilyen rendfokozat"}, 404
            d["ranks"].pop(ix); save(d); return {"ok":True}
        if col == "folders":
            ids = descendants(d["folders"], "parent", i)
            d["folders"] = [x for x in d["folders"] if x["id"] not in ids]
            d["contacts"] = [x for x in d["contacts"] if x.get("folder") not in ids]
        elif col == "departments":
            ids = descendants(d["departments"], "parent", i)
            d["departments"] = [x for x in d["departments"] if x["id"] not in ids]
            for o in d["officers"]:
                if o.get("dept") in ids:
                    o["dept"] = ""
        else:
            if col == "units":
                u = next((x for x in d["units"] if x["id"] == i), None)
                if u:
                    log(d, "Az egység kikerült a szolgálatból (törölve).", uname(d, u))
            d[col] = [x for x in d[col] if x["id"] != i]
        save(d)
        return {"ok": True}


@app.post("/api/units/<i>/archive")
def manual_archive(i):
    with LOCK:
        d = load()
        u = next((x for x in d["units"] if x["id"] == i), None)
        if not u:
            return {"error": "nincs ilyen egység"}, 404
        archive_unit(d, u, "Kézi archiválás")
        save(d)
        return {"ok": True}


@app.get("/api/archive/<i>/pdf")
@require_login
def archive_pdf(i):
    """Teljes archivált egység adatlapja és eseménynaplója PDF-ben."""
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_LEFT, TA_CENTER
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, KeepTogether, PageBreak
    from reportlab.pdfgen.canvas import Canvas
    from xml.sax.saxutils import escape

    d = load()
    a = next((x for x in d.get("archive", []) if x.get("id") == i), None)
    if not a:
        return jsonify({"error": "Nincs ilyen archivált egység."}), 404

    # Unicode betűkészlet a magyar ékezetekhez.
    font_candidates = [
        os.path.join(BASE, "fonts", "DejaVuSans.ttf"),
        r"C:\Windows\Fonts\arial.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf",
    ]
    bold_candidates = [
        os.path.join(BASE, "fonts", "DejaVuSans-Bold.ttf"),
        r"C:\Windows\Fonts\arialbd.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf",
    ]
    regular = next((x for x in font_candidates if os.path.exists(x)), None)
    bold = next((x for x in bold_candidates if os.path.exists(x)), None)
    if not regular:
        return jsonify({"error": "Nem található magyar ékezeteket támogató PDF-betűkészlet."}), 500
    pdfmetrics.registerFont(TTFont("TikUnicode", regular))
    pdfmetrics.registerFont(TTFont("TikUnicode-Bold", bold or regular))

    navy = colors.HexColor("#17324D")
    ink = colors.HexColor("#202B36")
    muted = colors.HexColor("#5B6875")
    line = colors.HexColor("#B8C2CC")
    pale = colors.HexColor("#EEF2F5")
    pale2 = colors.HexColor("#F7F8FA")

    styles = getSampleStyleSheet()
    styles.add(ParagraphStyle(name="DocTitle", fontName="TikUnicode-Bold", fontSize=15, leading=19, textColor=navy, alignment=TA_CENTER, spaceAfter=3))
    styles.add(ParagraphStyle(name="DocSub", fontName="TikUnicode", fontSize=8, leading=11, textColor=muted, alignment=TA_CENTER, spaceAfter=10))
    styles.add(ParagraphStyle(name="SectionFormal", fontName="TikUnicode-Bold", fontSize=9, leading=12, textColor=navy, spaceBefore=11, spaceAfter=5, keepWithNext=True))
    styles.add(ParagraphStyle(name="BodyFormal", fontName="TikUnicode", fontSize=8, leading=11, textColor=ink, spaceAfter=1, wordWrap="CJK"))
    styles.add(ParagraphStyle(name="SmallFormal", fontName="TikUnicode", fontSize=7, leading=9, textColor=ink, wordWrap="CJK"))
    styles.add(ParagraphStyle(name="LabelFormal", fontName="TikUnicode-Bold", fontSize=7.5, leading=10, textColor=navy, wordWrap="CJK"))
    styles.add(ParagraphStyle(name="MetaFormal", fontName="TikUnicode", fontSize=7, leading=9, textColor=muted, alignment=TA_CENTER))

    def val(v):
        if v is None or v == "": return "—"
        if isinstance(v, (dict, list)): return json.dumps(v, ensure_ascii=False)
        return str(v)
    def para(v, style="BodyFormal"):
        return Paragraph(escape(val(v)).replace("\n", "<br/>"), styles[style])
    def stamp(v):
        try: return datetime.fromtimestamp(int(v) / 1000).strftime("%d.%m.%Y %H:%M:%S")
        except Exception: return val(v)

    unit = a.get("unit_data") or a.get("src") or {}
    fields = [
        ("Archív azonosító", a.get("id")), ("Egység megnevezése", a.get("unitName")),
        ("Egységkód", a.get("code") or unit.get("code")), ("Hívónév", a.get("unitName")),
        ("Archiválás időpontja", stamp(a.get("ts"))), ("Archiválás oka", a.get("reason")),
        ("Archiválást végző diszpécser", a.get("archived_by", "Korábbi rendszer / ismeretlen")),
        ("Szolgálati idő", a.get("shift")), ("Archiváláskori utolsó státusz", ST.get(a.get("status"), a.get("status"))),
        ("Járőrvezető", " ".join(x for x in (a.get("leader", {}).get("rank", ""), a.get("leader", {}).get("name", "")) if x)),
        ("Járőrtárs", " ".join(x for x in (a.get("partner", {}).get("rank", ""), a.get("partner", {}).get("name", "")) if x)),
        ("Szolgálati gépkocsi / rendszám", a.get("car")), ("Helyszín", a.get("loc")),
        ("Egységhez fűzött megjegyzés", a.get("note")), ("Utolsó visszajelentés", a.get("report")),
        ("Egységet létrehozó diszpécser", a.get("owner_name")), ("Régió", a.get("region_name")),
    ]
    known = {"id", "code", "callsign", "leader", "partner", "shift", "car", "status", "loc", "note", "report", "owner_id", "created", "since", "endAt", "breakEnd"}
    extras = [(k, v) for k, v in unit.items() if k not in known]
    for section, title in ((a.get("leader_data", {}), "Járőrvezető további adatai"),
                           (a.get("partner_data", {}), "Járőrtárs további adatai"),
                           (a.get("vehicle_data", {}), "Gépkocsi további adatai"),
                           (a.get("shift_data", {}), "Szolgálati idő további adatai")):
        for key, value in section.items():
            extras.append((f"{title} – {key}", value))

    buf = BytesIO()
    safe_name = "".join(c if c.isalnum() or c in "-_" else "_" for c in str(a.get("unitName", "egység")))[:50]
    doc = SimpleDocTemplate(buf, pagesize=A4, rightMargin=18*mm, leftMargin=18*mm, topMargin=25*mm, bottomMargin=20*mm,
                            title=f"BRFK TIK – {a.get('unitName','Egység')} – archivált egységadatlap",
                            author="BRFK TIK – irányítási nyilvántartás")

    def page_matter(canvas, document):
        canvas.saveState()
        w, h = A4
        canvas.setStrokeColor(navy); canvas.setLineWidth(0.8)
        canvas.line(18*mm, h-16*mm, w-18*mm, h-16*mm)
        canvas.setFont("TikUnicode-Bold", 8); canvas.setFillColor(navy)
        canvas.drawString(18*mm, h-12.5*mm, "BRFK TIK  |  IRÁNYÍTÁSI NYILVÁNTARTÁS")
        canvas.setFont("TikUnicode", 7); canvas.setFillColor(muted)
        canvas.drawRightString(w-18*mm, h-12.5*mm, "ARCHÍV EGYSÉGADATLAP")
        canvas.setStrokeColor(line); canvas.setLineWidth(0.45)
        canvas.line(18*mm, 14*mm, w-18*mm, 14*mm)
        canvas.setFont("TikUnicode", 6.5); canvas.setFillColor(muted)
        canvas.drawString(18*mm, 9.5*mm, f"Azonosító: {a.get('id', '—')}  |  Generálás: {datetime.now().strftime('%d.%m.%Y %H:%M')}")
        canvas.drawRightString(w-18*mm, 9.5*mm, f"{document.page} . oldal")
        canvas.restoreState()

    story = [Spacer(1, 2*mm), Paragraph("ARCHIVÁLT EGYSÉG ADATLAPJA", styles["DocTitle"]),
             Paragraph("Részletes szolgálati adatlap és eseménynapló", styles["DocSub"])]
    meta = Table([[para("DOKUMENTUMTÍPUS", "LabelFormal"), para("BELSŐ NYILVÁNTARTÁSI KIVONAT", "LabelFormal")],
                  [para("BRFK TIK – archivált egység", "SmallFormal"), para("Az archivált állapot szerinti adatok", "SmallFormal")]], colWidths=[88*mm, 88*mm])
    meta.setStyle(TableStyle([("BACKGROUND", (0,0), (-1,-1), pale2), ("BOX", (0,0), (-1,-1), .6, line),
                              ("INNERGRID", (0,0), (-1,-1), .35, line), ("VALIGN", (0,0), (-1,-1), "TOP"),
                              ("LEFTPADDING", (0,0), (-1,-1), 7), ("RIGHTPADDING", (0,0), (-1,-1), 7),
                              ("TOPPADDING", (0,0), (-1,-1), 5), ("BOTTOMPADDING", (0,0), (-1,-1), 5)]))
    story += [meta, Paragraph("I. AZ EGYSÉG AZONOSÍTÓ ÉS SZOLGÁLATI ADATAI", styles["SectionFormal"])]
    data = [[para("ADATMEGNEVEZÉS", "LabelFormal"), para("RÖGZÍTETT ÉRTÉK", "LabelFormal")]]
    data += [[para(k, "SmallFormal"), para(v, "BodyFormal")] for k, v in fields]
    data += [[para(k, "SmallFormal"), para(v, "BodyFormal")] for k, v in extras]
    t = Table(data, colWidths=[58*mm, 118*mm], repeatRows=1, hAlign="LEFT")
    t.setStyle(TableStyle([("BACKGROUND", (0,0), (-1,0), pale), ("TEXTCOLOR", (0,0), (-1,0), navy),
        ("GRID", (0,0), (-1,-1), .4, line), ("VALIGN", (0,0), (-1,-1), "TOP"),
        ("LEFTPADDING", (0,0), (-1,-1), 6), ("RIGHTPADDING", (0,0), (-1,-1), 6),
        ("TOPPADDING", (0,0), (-1,-1), 5), ("BOTTOMPADDING", (0,0), (-1,-1), 5),
        ("BACKGROUND", (0,1), (0,-1), pale2), ("ROWBACKGROUNDS", (1,1), (1,-1), [colors.white, colors.HexColor("#FBFCFD")])]))
    story += [t, Paragraph("II. NAPLÓZOTT MŰVELETEK ÉS ESEMÉNYEK", styles["SectionFormal"])]
    events = sorted(a.get("events", []), key=lambda x: x.get("ts", 0))
    if events:
        evdata = [[para("IDŐPONT", "LabelFormal"), para("ESEMÉNY TÍPUSA", "LabelFormal"), para("MŰVELET / BEJEGYZÉS", "LabelFormal"), para("NAPLÓZÓ FELHASZNÁLÓ", "LabelFormal")]]
        for e in events:
            evdata.append([para(stamp(e.get("ts"),), "SmallFormal"), para(e.get("kind", "Esemény"), "SmallFormal"), para(e.get("text", ""), "SmallFormal"), para(e.get("actor", "Rendszer"), "SmallFormal")])
        et = Table(evdata, colWidths=[31*mm, 27*mm, 78*mm, 40*mm], repeatRows=1, hAlign="LEFT")
        et.setStyle(TableStyle([("BACKGROUND", (0,0), (-1,0), pale), ("GRID", (0,0), (-1,-1), .4, line),
            ("VALIGN", (0,0), (-1,-1), "TOP"), ("LEFTPADDING", (0,0), (-1,-1), 5), ("RIGHTPADDING", (0,0), (-1,-1), 5),
            ("TOPPADDING", (0,0), (-1,-1), 5), ("BOTTOMPADDING", (0,0), (-1,-1), 5),
            ("ROWBACKGROUNDS", (0,1), (-1,-1), [colors.white, pale2])]))
        story.append(et)
    else:
        story.append(para("Az egységhez nem áll rendelkezésre naplózott esemény."))
    story += [Spacer(1, 10), Paragraph("III. DOKUMENTUMKEZELÉSI MEGJEGYZÉS", styles["SectionFormal"]),
              para("A jelen dokumentum a rendszerben archivált egységadatokat és az ahhoz rögzített eseménynaplót tartalmazza. A hiányzó vagy korábban nem rögzített adatok utólag nem kerültek kikövetkeztetésre.", "SmallFormal"),
              Spacer(1, 12)]
    sign = Table([[para("Készítette: BRFK TIK nyilvántartó rendszer", "SmallFormal"), para("Ellenőrzés / megjegyzés: ........................................", "SmallFormal")]], colWidths=[88*mm, 88*mm], rowHeights=[16*mm])
    sign.setStyle(TableStyle([("LINEABOVE", (0,0), (-1,0), .6, line), ("VALIGN", (0,0), (-1,-1), "TOP"),
                              ("LEFTPADDING", (0,0), (-1,-1), 4), ("TOPPADDING", (0,0), (-1,-1), 6)]))
    story.append(sign)
    doc.build(story, onFirstPage=page_matter, onLaterPages=page_matter)
    buf.seek(0)
    safe_name = "".join(c if c.isalnum() or c in "-_" else "_" for c in str(a.get("unitName", "egység")))[:50]
    return send_file(buf, mimetype="application/pdf", as_attachment=True, download_name=f"BRFK_TIK_{safe_name}_{a.get('date','archivum')}.pdf")


@app.post("/api/archive/<i>/restore")
def restore(i):
    with LOCK:
        d = load()
        a = next((x for x in d["archive"] if x["id"] == i), None)
        if not a:
            return {"error": "nincs ilyen archív bejegyzés"}, 404
        u = {"id": uuid.uuid4().hex[:8], **a["src"], "status": "kuldheto", "report": "", "note": "", "loc": "",
             "breakEnd": None, "since": now(), "created": now(), "endAt": shift_end(d, a["src"].get("shift"))}
        d["units"].append(u)
        d["archive"].remove(a)
        log(d, "Az egység visszaállítva az archívumból.", a["unitName"])
        save(d)
        return {"ok": True}


@app.post("/api/reorder/<col>")
def reorder(col):
    ids = request.get_json(force=True)
    with LOCK:
        d = load()
        if col in d and isinstance(d[col], list):
            d[col].sort(key=lambda x: ids.index(x["id"]) if x["id"] in ids else 9999)
            save(d)
        return {"ok": True}


def watcher():  # a szolgálati idő figyelése akkor is fut, ha nincs megnyitva az oldal
    while True:
        time.sleep(15)
        with LOCK:
            d = load()
            if sweep(d):
                save(d)


if __name__ == "__main__":
    threading.Thread(target=watcher, daemon=True).start()
    app.run(host=os.environ.get("HOST", "127.0.0.1"), port=int(os.environ.get("PORT", 5000)), debug=False)

# test
