"""Sinkron titik panas SiPongi ke Dashboard Titik Panas TN Sebangau.

Langkah:
 1. buka bahan.enc (template, data KSDAE, luas terbakar, batas resor, zonasi, pos jaga)
 2. ambil titik panas Kalimantan Tengah dari SiPongi (satelit NASA MODIS, SNPP, NOAA20, NOAA21)
    untuk 10 hari terakhir (sejak TAHUN_AWAL bila belum ada simpanan), simpan yang masuk batas resor TNS.
    Titik semua tahun sejak TAHUN_AWAL tetap disimpan; tahun baru ditambahkan sendiri saat kalender berganti
 3. isi resor, SPTN, zona, pos/kantor resor terdekat, jarak, status laporan KSDAE
 4. bangun dashboard lalu enkripsi menjadi index.html

Kunci konten dibaca dari variabel lingkungan KUNCI_KONTEN (base64, rahasia GitHub)
atau dari berkas yang ditunjuk KUNCI_FILE.
Pilihan: --penuh (ambil ulang sejak 1 Januari tahun berjalan), --paksa (tulis index.html walau data sama),
--uji-telegram (kirim pesan uji berisi 3 titik terakhir ke grup Telegram),
--ringkasan (kirim ringkasan prioritas groundcheck sekarang; otomatis pada sinkron pukul 07 WIB).

Peringatan Telegram: bila rahasia TELEGRAM_TOKEN dan TELEGRAM_CHAT_ID terisi, setiap titik baru
di dalam kawasan (umur paling lama 2 hari) dikirim ke grup Telegram.
"""
import base64, datetime as dt, gzip, hashlib, io, json, os, secrets, sys, time, urllib.parse, urllib.request, zipfile
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from shapely.geometry import Point, shape
from shapely.prepared import prep

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
WIB = dt.timezone(dt.timedelta(hours=7))
TAHUN_AWAL = 2026  # tahun pertama yang disimpan di dashboard
TAHUN = int(os.environ.get("TAHUN") or dt.datetime.now(WIB).year)  # tahun berjalan
API = "https://opsroom.sipongidata.my.id/api/opsroom/indoHotspot"
SAT = ["NASA-MODIS", "NASA-SNPP", "NASA-NOAA20", "NASA-NOAA21"]
PROV_KALTENG = "13"
ITER = 600_000

K = base64.b64decode(os.environ["KUNCI_KONTEN"]) if os.environ.get("KUNCI_KONTEN") else open(os.environ["KUNCI_FILE"], "rb").read()
assert len(K) == 32, "kunci konten harus 32 byte"
enc = lambda b: (lambda iv: iv + AESGCM(K).encrypt(iv, b, None))(secrets.token_bytes(12))
dec = lambda b: AESGCM(K).decrypt(b[:12], b[12:], None)

# ---------- 1. bahan ----------
Z = zipfile.ZipFile(io.BytesIO(dec(open(os.path.join(HERE, "bahan.enc"), "rb").read())))
txt = lambda n: Z.read(n).decode("utf-8")
GEO = json.loads(txt("geo.json"))
RES = [(prep(shape(g["geom"])), g["resor"], g["sptn"]) for g in GEO["resor"]]
ZON = [(prep(shape(g["geom"])), g["zona"]) for g in GEO["zona"]]


def in_resor(lon, lat):
    p = Point(lon, lat)
    return next(((n, s) for g, n, s in RES if g.contains(p)), None)


# ---------- 2. ambil SiPongi ----------
def ambil(a, b):
    q = [("wilayah", "IN"), ("filterperiode", "true"), ("from", a.isoformat()), ("to", b.isoformat()), ("late", "custom")] \
        + [("satelit[]", s) for s in SAT] + [("confidence[]", c) for c in ("low", "medium", "high")] \
        + [("provinsi", PROV_KALTENG), ("kabkota", "")]
    req = urllib.request.Request(API + "?" + urllib.parse.urlencode(q), headers={
        "User-Agent": "Mozilla/5.0 (sinkron dashboard TN Sebangau)", "Referer": "https://sipongi.gakkum.kehutanan.go.id/",
        "Accept-Encoding": "gzip"})
    raw = urllib.request.urlopen(req, timeout=180).read()
    if raw[:2] == b"\x1f\x8b":
        raw = gzip.decompress(raw)
    return json.loads(raw)["features"]


def ambil_aman(a, b, coba=3):
    for i in range(coba):
        try:
            time.sleep(1)
            return ambil(a, b)
        except Exception as e:
            err = e
            time.sleep(5 * (i + 1))
    if a < b:  # rentang terlalu besar: belah dua
        m = a + (b - a) // 2
        return ambil_aman(a, m) + ambil_aman(m + dt.timedelta(1), b)
    raise RuntimeError(f"Gagal mengambil SiPongi {a}: {err}")


CACHEF = os.path.join(HERE, "hotspot.enc")
lama = json.loads(dec(open(CACHEF, "rb").read())) if os.path.exists(CACHEF) else []
hari_ini = dt.datetime.now(WIB).date()
akhir = min(hari_ini, dt.date(TAHUN, 12, 31))
mundur = akhir - dt.timedelta(10)  # boleh melewati pergantian tahun supaya akhir Desember tetap lengkap
awal = dt.date(TAHUN_AWAL, 1, 1) if not lama else min(dt.date(TAHUN, 1, 1), mundur) if "--penuh" in sys.argv else mundur
awal = max(awal, dt.date(TAHUN_AWAL, 1, 1))
baru, d = [], awal
while d <= akhir:
    e = min(d + dt.timedelta(6), akhir)
    for f in ambil_aman(d, e):
        lon, lat = f["geometry"]["coordinates"]
        if not in_resor(lon, lat):
            continue
        p = f["properties"]
        t = dt.datetime.strptime(p["date_hotspot_ori"][:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=dt.timezone.utc).astimezone(WIB)
        if not TAHUN_AWAL <= t.year <= TAHUN:
            continue
        baru.append([t.strftime("%Y-%m-%d %H:%M"), p["sumber"], (p.get("confidence_level") or "").lower(),
                     round(lat, 5), round(lon, 5), p.get("kabkota") or "", p.get("kecamatan") or "", p.get("desa") or ""])
    d = e + dt.timedelta(1)
batas = awal.isoformat()
semua = [x for x in lama if x[0][:10] < batas] + baru
uniq = {}
for x in semua:
    uniq[(x[0], x[1], x[3], x[4])] = x
semua = sorted(uniq.values(), key=lambda x: (x[0], x[1], x[3], x[4]))
berubah = json.dumps(semua) != json.dumps(sorted(lama, key=lambda x: (x[0], x[1], x[3], x[4])))
print(f"SiPongi {awal}..{akhir}: {len(baru)} titik baru diambil, total {len(semua)} titik di TNS, berubah={berubah}")

# ---------- 3. atribut tambahan ----------
start = dt.date(TAHUN_AWAL, 1, 1)
dims = {k: [] for k in ["sat", "conf", "resor", "sptn", "zona", "kab", "kec", "desa", "pos"]}


def idx(k, v):
    L = dims[k]
    if v not in L:
        L.append(v)
    return L.index(v)


def clean(s, pre=()):
    s = (str(s).strip() if s is not None else "")
    for p_ in pre:
        if s.lower().startswith(p_.lower()):
            s = s[len(p_):].strip()
    return s or "Tidak tercatat"


KSD = json.loads(txt("karhut_ksdae.json"))
LAP = [(dt.date.fromisoformat(t[0]), t[2], t[3]) for t in KSD.get("tit", []) if t[2] is not None]
km = lambda la1, lo1, la2, lo2: (((lo1 - lo2) * 111.32 * 0.9994) ** 2 + ((la1 - la2) * 110.57) ** 2) ** .5
recs, ext = [], []
for w, sumber, conf, lat, lon, kab, kec, desa in semua:
    d = dt.date.fromisoformat(w[:10])
    resor, sptn = in_resor(lon, lat)
    pt = Point(lon, lat)
    zona = next((n for g, n in ZON if g.contains(pt)), "Di luar kawasan")
    pos = min(GEO["pos"], key=lambda q: km(lat, lon, q["lat"], q["lon"]))
    lapor = any(abs((d - ld).days) <= 1 and km(lat, lon, la, lo) <= 3 for ld, la, lo in LAP)
    recs.append([(d - start).days, int(w[11:13]), idx("sat", sumber.replace("NASA-", "")), idx("conf", conf.capitalize() or "Tidak tercatat"),
                 idx("resor", clean(resor, ("Resor",))), idx("sptn", clean(sptn)), idx("zona", zona),
                 idx("kab", clean(kab).title().replace("Kota Palangkaraya", "Kota Palangka Raya")),
                 idx("kec", clean(kec)), idx("desa", clean(desa, ("Kelurahan",))), lat, lon])
    ext.append([idx("pos", pos["nama"]), round(km(lat, lon, pos["lat"], pos["lon"]), 1), 1 if lapor else 0, w[11:16]])



def per_tahun(th):
    """Titik satu tahun dengan hari dihitung dari 1 Januari tahun itu dan daftar pilihan (dims) sendiri."""
    dm = {k: [] for k in dims}
    if th != TAHUN_AWAL:  # semua resor, SPTN dan satelit tetap bisa dipilih walau titiknya masih sedikit
        for g in GEO["resor"]:
            for k, v in (("resor", clean(g["resor"], ("Resor",))), ("sptn", clean(g["sptn"]))):
                if v not in dm[k]:
                    dm[k].append(v)
        dm["sat"] = [s.replace("NASA-", "") for s in SAT]
        dm["conf"] = ["High", "Medium", "Low"]

    def ix(k, i):
        v = dims[k][i]
        if v not in dm[k]:
            dm[k].append(v)
        return dm[k].index(v)

    geser, rr, ee = (dt.date(th, 1, 1) - start).days, [], []
    for x, r, e in zip(semua, recs, ext):
        if int(x[0][:4]) != th:
            continue
        rr.append([r[0] - geser, r[1]] + [ix(k, r[i]) for i, k in enumerate(("sat", "conf", "resor", "sptn", "zona", "kab", "kec", "desa"), 2)] + r[10:])
        ee.append([ix("pos", e[0])] + e[1:])
    return {"start": f"{th}-01-01", "dims": dm, "recs": rr, "ext": ee}


# ---------- 4. bangun dashboard (sama dengan build.py di laptop) ----------
def dp(pts, eps):
    if len(pts) < 3:
        return pts
    (x1, y1), (x2, y2) = pts[0], pts[-1]
    dx, dy = x2 - x1, y2 - y1
    n = (dx * dx + dy * dy) ** .5 or 1e-12
    dmax, im = 0, 0
    for i in range(1, len(pts) - 1):
        x, y = pts[i]
        dd = abs(dy * x - dx * y + x2 * y1 - y2 * x1) / n
        if dd > dmax:
            dmax, im = dd, i
    if dmax > eps:
        return dp(pts[:im + 1], eps)[:-1] + dp(pts[im:], eps)
    return [pts[0], pts[-1]]


sys.setrecursionlimit(10000)
polys, area = [], {}
for g in GEO["resor"]:
    area[g["resor"]] = area.get(g["resor"], 0) + g["luas"]
    rr = []
    for pts in g["rings"]:
        pts = [tuple(p_) for p_ in pts]
        far = max(range(len(pts)), key=lambda i: (pts[i][0] - pts[0][0]) ** 2 + (pts[i][1] - pts[0][1]) ** 2)
        ring = dp(pts[:far + 1], 0.0004)[:-1] + dp(pts[far:], 0.0004)
        rr.append([[round(x, 5), round(y, 5)] for x, y in ring])
    polys.append({"resor": g["resor"], "sptn": g["sptn"], "rings": rr})


def _pip(x, y, ring):
    ins = False
    for i in range(len(ring)):
        x1, y1 = ring[i - 1]; x2, y2 = ring[i]
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            ins = not ins
    return ins


_full = [(g["resor"], g["sptn"], g["rings"]) for g in GEO["resor"]]


def locate(lat, lon):
    for name, sp, rings in _full:
        if sum(_pip(lon, lat, r) for r in rings) % 2 == 1:
            return name, sp, 0
    best = (9, None, None)
    for name, sp, rings in _full:
        for r in rings:
            for px_, py_ in r[::3]:
                dd = ((px_ - lon) * 0.9994) ** 2 + (py_ - lat) ** 2
                if dd < best[0]:
                    best = (dd, name, sp)
    k_ = best[0] ** .5 * 111.3
    return (best[1], best[2], round(k_, 1)) if k_ <= 3 else ("Luar kawasan", "Luar kawasan", round(k_, 1))


if KSD and KSD.get("tit"):
    for t in KSD["tit"]:
        if t[2] is not None:
            r_, s_, d_ = locate(t[2], t[3]); t[5:] = [r_, s_, d_]
        else:
            t[5:] = ["Tanpa koordinat", "Tanpa koordinat", None]
    _det = json.loads(txt("karhut_ksdae_detail.json"))
    _cnt = {}
    for t in KSD["tit"]:
        _cnt[t[0]] = _cnt.get(t[0], 0) + 1
        if len(t) < 9: t.append(_cnt[t[0]])
        else: t[8] = _cnt[t[0]]
    KSD["det"] = {"diambil": _det.get("diambil"), "day": _det["day"],
                  "ov": {f"{x[0]}|{x[1]}": x[5] for x in _det["tit"] if x[5]},
                  "tl": {f"{x[0]}|{x[1]}": x[3] for x in _det["tit"]}}

# ---------- peringatan Telegram ----------
DASH = "https://mikhov20mhsupr.github.io/dashboard-hotspot-tns/"


NAMA_GRUP = os.environ.get("TELEGRAM_GRUP", "Peringatan Hotspot TNS").strip().lower()


def cari_grup(tok):
    """Cari nomor grup Telegram yang bernama NAMA_GRUP dari pembaruan bot, lalu simpan di status.json."""
    STF = os.path.join(HERE, "status.json")
    st = json.load(open(STF)) if os.path.exists(STF) else {}
    if st.get("tg_chat"):
        return str(st["tg_chat"])
    try:
        upd = json.loads(urllib.request.urlopen(f"https://api.telegram.org/bot{tok}/getUpdates", timeout=30).read())["result"]
    except Exception as e:
        print("Gagal membaca pembaruan bot:", type(e).__name__)
        return ""
    for u in reversed(upd):
        for k in ("my_chat_member", "message", "chat_member"):
            c = (u.get(k) or {}).get("chat") or {}
            if c.get("type") in ("group", "supergroup") and (c.get("title") or "").strip().lower() == NAMA_GRUP:
                st["tg_chat"] = c["id"]
                json.dump(st, open(STF, "w"))
                print("Grup Telegram ditemukan dan disimpan.")
                return str(c["id"])
    grup = {}
    for u in upd:
        for k in ("my_chat_member", "message", "chat_member"):
            c = (u.get(k) or {}).get("chat") or {}
            if c.get("type") in ("group", "supergroup"):
                grup[c["id"]] = c.get("title")
    print(f"Pembaruan bot: {len(upd)}, grup terlihat: {list(grup.values())}")
    if len(grup) == 1:  # hanya satu grup: pakai grup itu
        cid = next(iter(grup))
        st["tg_chat"] = cid
        json.dump(st, open(STF, "w"))
        print("Satu-satunya grup dipakai dan disimpan.")
        return str(cid)
    print("Grup Telegram belum ditemukan. Keluarkan lalu masukkan lagi bot ke grup.")
    return ""


def kirim_tg(teks):
    tok, chat = os.environ.get("TELEGRAM_TOKEN", "").strip(), os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if tok and not chat:
        chat = cari_grup(tok)
    if not tok or not chat:
        print("Telegram belum disetel, peringatan dilewati.")
        return
    for i in range(0, len(teks), 3800):
        body = urllib.parse.urlencode({"chat_id": chat, "text": teks[i:i + 3800], "disable_web_page_preview": "true"}).encode()
        try:
            urllib.request.urlopen(urllib.request.Request(f"https://api.telegram.org/bot{tok}/sendMessage", data=body), timeout=30).read()
        except Exception as e:
            print("Gagal mengirim Telegram:", type(e).__name__)


def baris_titik(j):
    w, sumber, conf, lat, lon, kab, kec, desa = semua[j]
    r, e = recs[j], ext[j]
    return (f"{w[8:10]}/{w[5:7]} {w[11:16]} WIB | {sumber.replace('NASA-', '')} | {(conf or '-').capitalize()}\n"
            f"Resor {dims['resor'][r[4]]}, {dims['sptn'][r[5]]} | {dims['zona'][r[6]]}\n"
            f"Desa {dims['desa'][r[9]]}, Kec. {dims['kec'][r[8]]}\n"
            f"Pos terdekat: {dims['pos'][e[0]]} ({e[1]} km)\n"
            f"https://maps.google.com/?q={lat},{lon}")


def pesan(judul, idxs):
    isi = [judul, ""]
    for n, j in enumerate(idxs[:25], 1):
        isi += [f"{n}. " + baris_titik(j), ""]
    if len(idxs) > 25:
        isi.append(f"...dan {len(idxs) - 25} titik lain. Lihat dashboard.")
    isi.append(f"Sumber: SiPongi KLHK. Dashboard: {DASH}")
    return "\n".join(isi)


kunci = lambda x: (x[0], x[1], x[3], x[4])
if "--uji-telegram" in sys.argv:
    kirim_tg(pesan("[UJI] Peringatan titik panas TN Sebangau. Ini pesan uji, 3 titik terakhir:", list(range(len(semua)))[-3:][::-1]))
elif lama and "--penuh" not in sys.argv:
    sudah = {kunci(x) for x in lama}
    batas_umur = (dt.datetime.now(WIB) - dt.timedelta(days=2)).strftime("%Y-%m-%d %H:%M")
    jj = [j for j, x in enumerate(semua) if kunci(x) not in sudah and x[0] >= batas_umur]
    if jj:
        jj.sort(key=lambda j: semua[j][0], reverse=True)
        kirim_tg(pesan(f"PERINGATAN: {len(jj)} titik panas baru di TN Sebangau", jj))
        print(f"Peringatan Telegram: {len(jj)} titik baru")

# ---------- ringkasan pagi: prioritas groundcheck 7 hari terakhir ----------
def prioritas(hari=7):
    batas = (dt.datetime.now(WIB) - dt.timedelta(days=hari)).strftime("%Y-%m-%d")
    g = {}
    for j, x in enumerate(semua):
        if x[0][:10] >= batas:
            g.setdefault((int(x[3] // 0.009), int(x[4] // 0.009)), []).append(j)
    out = []
    for L in g.values():
        tg = {semua[j][0][:10] for j in L}
        if len(tg) < 2:
            continue
        lat = sum(semua[j][3] for j in L) / len(L); lon = sum(semua[j][4] for j in L) / len(L)
        jb = min(L, key=lambda j: ext[j][1])
        out.append(dict(n=len(L), hari=len(tg), awal=min(tg), akhir=max(tg), lat=lat, lon=lon, r=recs[jb], e=ext[jb],
                        lapor=any(ext[j][2] for j in L)))
    out.sort(key=lambda o: (o["akhir"], o["hari"], -o["e"][1]), reverse=True)
    return out


jam = dt.datetime.now(WIB).hour
if "--ringkasan" in sys.argv or (7 <= jam <= 9 and "--uji-telegram" not in sys.argv and "--penuh" not in sys.argv):
    P = prioritas()
    if P:
        tgl = lambda d: f"{d[8:10]}/{d[5:7]}"
        isi = [f"RINGKASAN PAGI {dt.datetime.now(WIB):%d/%m/%Y}: {len(P)} lokasi prioritas groundcheck TN Sebangau",
               "(titik panas berulang 2 hari atau lebih dalam 7 hari terakhir, petak 1 x 1 km)", ""]
        for k, o in enumerate(P[:15], 1):
            r, e = o["r"], o["e"]
            isi += [f"{k}. Resor {dims['resor'][r[4]]}, Desa {dims['desa'][r[9]]} | {dims['zona'][r[6]]}",
                    f"{o['hari']} hari, {o['n']} titik ({tgl(o['awal'])} s.d. {tgl(o['akhir'])}) | Laporan KSDAE: {'sudah' if o['lapor'] else 'BELUM'}",
                    f"Pos terdekat: {dims['pos'][e[0]]} ({e[1]} km)",
                    f"https://maps.google.com/?q={o['lat']:.5f},{o['lon']:.5f}", ""]
        if len(P) > 15:
            isi.append(f"...dan {len(P) - 15} lokasi lain. Lihat panel Prioritas groundcheck di dashboard.")
        isi.append(f"Dashboard: {DASH}")
        kirim_tg("\n".join(isi))
        print(f"Ringkasan pagi: {len(P)} lokasi prioritas")
    else:
        print("Ringkasan pagi: tidak ada lokasi prioritas 7 hari terakhir")

STATF = os.path.join(HERE, "status.json")
stat = json.load(open(STATF)) if os.path.exists(STATF) else {}
now = dt.datetime.now(WIB)
last_write = stat.get("ditulis")
heartbeat = not last_write or (now - dt.datetime.fromisoformat(last_write)).days >= 7
if not (berubah or "--paksa" in sys.argv or heartbeat or not os.path.exists(CACHEF)):
    print("Tidak ada titik baru. index.html tidak diubah.")
    sys.exit(0)

hs = {str(th): per_tahun(th) for th in range(TAHUN_AWAL, TAHUN + 1)}
print("Titik per tahun:", {th: len(h["recs"]) for th, h in hs.items()})
data = {"hs": hs, "burnTh": 2026, "polys": polys,
        "area": {k: round(v, 1) for k, v in area.items()}, "source": "SiPongi", "ksdae": KSD,
        "burn": json.loads(txt("luas_terbakar.json")),
        "banding": json.loads(txt("pembanding.json")) if "pembanding.json" in Z.namelist() else None,
        "pustaka": json.loads(txt("pustaka.json")) if "pustaka.json" in Z.namelist() else None,
        "smart": json.loads(txt("smart.json")) if "smart.json" in Z.namelist() else None, "built": now.isoformat(timespec="minutes")}
html = txt("template.html").replace("/*__DATA__*/null", json.dumps(data, separators=(",", ":"))).replace("/*__CSV_URL__*/", "")
if os.environ.get("POLOS_OUT"):
    open(os.environ["POLOS_OUT"], "w", encoding="utf-8").write(html)

users = json.loads(txt("akun_dashboard.json"))
iv = secrets.token_bytes(12)
ct = AESGCM(K).encrypt(iv, html.encode("utf-8"), None)
b64 = lambda b: base64.b64encode(b).decode()
page = txt("login_template.html").replace("/*__USERS__*/{}", json.dumps(users)).replace("/*__ITER__*/0", str(ITER)) \
    .replace("__IV__", b64(iv)).replace("__CT__", b64(ct))
open(os.environ.get("INDEX_OUT", os.path.join(ROOT, "index.html")), "w", encoding="utf-8").write(page)
open(CACHEF, "wb").write(enc(json.dumps(semua, separators=(",", ":")).encode()))
stat = json.load(open(STATF)) if os.path.exists(STATF) else {}
stat["ditulis"] = now.isoformat(timespec="minutes")
json.dump(stat, open(STATF, "w"))
print(f"index.html ditulis: {len(recs)} titik, {len(page) // 1024} KB, diperbarui {now:%Y-%m-%d %H:%M} WIB")
