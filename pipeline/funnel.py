#!/usr/bin/env python3
"""Castle süzgeci, üç soru yöntemi (Alper'in 24 Aralık 2026 kararı).

Bir şirket üç sorunun üçünü de geçerse "kale" listesine girer; hiçbir sonuç "al" demek değildir.

  1. İşin geleceği var mı? 10-20 yıl sonrası parlak mı?           -> data/<CC>/views.json, `future` (Claude yazar, kaynaklı)
  2. Yönetim yetkin ve güvenilir mi, ortaklık yapısı düzgün mü?    -> views.json, `mgmt`; kırmızı bayrak (`flags.json`, sev "out") varsa geçemez
  3. Fiyat kuralı: aylık dolar RSI'ı `rsiMax` (40) altında mı?     -> prices.json (ay sonu dolar fiyatları), Wilder RSI, `rsiLen` (14) ay

Sıra: önce fiyat kuralı süzer; yalnız onu sağlayan şirketlerin 1. ve 2. sorusu okunur. Bir görüş `viewDays` (365) gün geçerlidir.
Durum (`st`): castle (üçü de geçti) | unread (fiyat tamam, henüz okunmadı) | fail (fiyat tamam, 1 ya da 2 geçemedi) |
              watch (1 ve 2 geçti, fiyat kuralı sağlanmıyor). Sayılar (`counts`) ve okuma listesi yalnız büyüklük süzgecini geçenleri kapsar.

Girdi  (data/<CC>/): meta.json, universe.json, prices.json, views.json, flags.json
Çıktı  (data/<CC>/core.json)
Kullanım: python3 pipeline/funnel.py TR     (internete çıkmaz)
"""
import datetime, json, os, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
J = lambda *p: os.path.join(ROOT, *p)
NO_SHEET = {"Bankacılık", "Sigorta", "Fin.Kiralama ve Faktoring", "Aracı Kurumlar", "Varlık Yönetim"}
VERDICTS = ("yes", "unsure", "no")


def load(path, default=None):
    if not os.path.exists(path):
        if default is not None:
            return default
        raise SystemExit("eksik dosya: " + path)
    return json.load(open(path, encoding="utf-8"))


def rsi(xs, n=14):
    """Wilder RSI. xs: eskiden yeniye kapanışlar. İlk ortalama ilk n değişimin basit ortalaması, sonrası Wilder düzeltmesi.
    En az n + 1 kapanış gerekir; yoksa None."""
    if len(xs) < n + 1:
        return None
    ch = [b - a for a, b in zip(xs, xs[1:])]
    g = sum(max(c, 0.0) for c in ch[:n]) / n
    l = sum(max(-c, 0.0) for c in ch[:n]) / n
    for c in ch[n:]:
        g = (g * (n - 1) + max(c, 0.0)) / n
        l = (l * (n - 1) + max(-c, 0.0)) / n
    if l == 0:
        return 100.0 if g > 0 else 50.0
    return 100.0 - 100.0 / (1.0 + g / l)


def run(cc):
    d = J("data", cc)
    P = load(J("pipeline", "params.json"))
    meta, uni = load(os.path.join(d, "meta.json")), load(os.path.join(d, "universe.json"))
    px, views, flags = load(os.path.join(d, "prices.json"), {}), load(os.path.join(d, "views.json"), {}), load(os.path.join(d, "flags.json"), {})
    asof = meta.get("asof")
    today = datetime.date.fromisoformat(asof)
    fl = meta.get("flags", {})
    veh = set(fl.get("veh", []))
    U = []
    counts = dict(n=len(uni), size=0, px=0, p3=0, castle=0, unread=0, fail=0, watch=0, flagged=0, read=0)
    for u in uni:
        c = u["c"]
        row = {k: u.get(k) for k in ("c", "n", "s", "p", "m", "f", "pe", "pb", "per")}
        row["veh"] = 1 if u["s"] in veh else 0
        big = u["m"] >= P["mcapMin"] and (u.get("f") is None or u["m"] * u["f"] / 100.0 >= P["floatMin"])
        row["big"] = 1 if big else 0
        counts["size"] += big
        # 3. fiyat kuralı
        e = px.get(c)
        q3 = None
        if e and e.get("m"):
            ms = e["m"]                                                # var olan aylık çubuklar; işlem görmeyen ay atlanır
            xs = [v for _, v in ms]
            r = rsi(xs, P["rsiLen"])
            row["usd"] = round(xs[-1], 4)
            row["mo"] = len(xs)
            row["h"] = [float(f"{v:.4g}") for v in xs[-61:]]              # son beş yılın ay sonu dolar fiyatları (grafik)
            row["hm"] = ms[-1][0]
            if len(xs) > 12 and xs[-13] > 0:
                row["ch12"] = round((xs[-1] / xs[-13] - 1) * 100, 1)
            hi = max(xs[-61:])
            row["dd"] = round((xs[-1] / hi - 1) * 100, 1)               # son beş yılın ay sonu zirvesine uzaklık (dolar)
            if r is not None:
                row["rsi"] = round(r, 1)
                counts["px"] += 1
                q3 = r < P["rsiMax"]
        row["q3"] = q3
        # kırmızı bayrak: süresi geçmemiş (until), dönemi geçerli (per) kayıtlar
        fs = flags.get(c) or []
        fs = [fs] if isinstance(fs, dict) else fs
        live = [x for x in fs if (not x.get("until") or x["until"] >= asof) and (not x.get("per") or x["per"] == u.get("per"))]
        if live:
            row["flags"] = live
        out = any(x.get("sev", "out") == "out" for x in live)
        # 1. ve 2. soru: görüş kaydı
        v = views.get(c)
        fresh = bool(v and v.get("date") and (today - datetime.date.fromisoformat(v["date"])).days <= P["viewDays"])
        if v:
            row["view"] = dict(v, old=0 if fresh else 1)
        q1 = v["future"]["v"] if fresh else None
        q2 = "no" if out else (v["mgmt"]["v"] if fresh else None)
        row["q1"], row["q2"] = q1, q2
        st = None
        if q3:
            st = "fail" if out else ("unread" if not fresh else ("castle" if (q1 == "yes" and q2 == "yes") else "fail"))
        elif fresh and not out and q1 == "yes" and q2 == "yes":
            st = "watch"
        if big:                                                         # sayılar yalnız büyüklük süzgecini geçenler için
            counts["p3"] += 1 if q3 else 0
            counts["flagged"] += 1 if (q3 and out) else 0
            counts["read"] += 1 if fresh else 0
            if st:
                counts[st] += 1
        row["st"] = st
        U.append(row)
    core = dict(cc=cc, asof=asof, P=P, counts=counts, px_got=meta.get("px_got"), px_src=meta.get("px_src"), U=U)
    json.dump(core, open(os.path.join(d, "core.json"), "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
    return core


def summary(core):
    k, P = core["counts"], core["P"]
    print(f'{core["cc"]} evren {k["n"]} | büyüklük süzgecini geçen {k["size"]} | RSI hesaplanan {k["px"]}')
    print(f'  fiyat kuralını sağlayan (aylık dolar RSI < {P["rsiMax"]}) {k["p3"]} | kırmızı bayraklı {k["flagged"]} | okunmamış {k["unread"]} | elenen {k["fail"]}')
    print(f'  KALE (üç soruyu da geçen) {k["castle"]} | fiyatı bekleyen (1 ve 2 geçti) {k["watch"]}')
    for u in sorted([u for u in core["U"] if u["st"] == "castle" and u["big"]], key=lambda u: u.get("rsi") or 0)[:40]:
        print(f'   {u["c"]:7} {u["n"][:28]:28} RSI {u.get("rsi")} | PD {u["m"]:>10,.0f} mn')


if __name__ == "__main__":
    for cc in (sys.argv[1:] or ["TR"]):
        summary(run(cc.upper()))
