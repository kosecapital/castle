#!/usr/bin/env python3
"""Gelen veriyi (data/TR/in/) denetler, yerine alır, süzgeci çalıştırır ve öncekiyle karşılaştırır (üç soru yöntemi).

  python3 pipeline/accept.py --list        # yeni veri bekliyor mu
  python3 pipeline/accept.py TR --dry      # yalnız denetle ve farkı göster; hiçbir dosyayı değiştirme
  python3 pipeline/accept.py TR            # denetle, yerine al, süzgeci çalıştır
  python3 pipeline/accept.py TR --read     # okuma listesi: fiyat kuralını sağlayan ve henüz okunmamış şirketler (büyükten küçüğe)

İnternet kullanmaz. Bir denetim tutmazsa hiçbir şeyi değiştirmez ve 1 koduyla çıkar (CLAUDE.md kural 6).
Denetimler:
  1. Toplayıcı hatasız bitmiş mi; şirket sayısı öncekinin %15 içinde mi; F/K dolu olanların oranı makul mü (%30-%90).
  2. Fiyat geçmişi (prices.json): şirketlerin en az %85'inde var mı; son ay güncel mi; son dolar fiyatı × kur ≈ bugünkü TL fiyatı mı
     (ortanca sapma %5 içinde: fiyat düzeltmesi ya da kur alanı bozuksa burada görülür).
  3. Süzgeçten sonra: kim kale oldu, kim çıktı; fiyat kuralına kim girdi, kim çıktı.
"""
import json, os, shutil, statistics, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "pipeline"))
import funnel  # noqa: E402

J = lambda *p: os.path.join(ROOT, *p)
load = lambda p, d=None: json.load(open(p, encoding="utf-8")) if os.path.exists(p) else d
FILES = ("universe.json", "fin.json", "prices.json")


def state(core):
    return ({u["c"]: u.get("st") for u in core["U"] if u.get("big")}, {u["c"] for u in core["U"] if u.get("q3") and u.get("big")}) if core and "st" in core["U"][0] else ({}, set())


def listing():
    st = load(J("data", "TR", "in", "status.json"), {})
    meta = load(J("data", "TR", "meta.json"), {})
    px = st.get("prices", {})
    wait = (st.get("fetched") or "") > (meta.get("accepted_at") or meta.get("accepted") or "")
    print(f'TR  {"yenileme bekliyor" if wait else "güncel"} | veri {st.get("fetched", "-")[:16]} | yayındaki {meta.get("accepted", "-")} (fiyat {meta.get("asof")}) '
          f'| şirket {st.get("kept")} | fiyat geçmişi {px.get("have", "-")} (eksik {px.get("failed_n", "-")}) | {"tamam" if st.get("ok") else "HATA: " + "; ".join(st.get("errors", []))[:120]}')


def check_prices(uni, px, fx, asof):
    bad = []
    if not px:
        return ["fiyat geçmişi (prices.json) gelmedi: fiyat kuralı hesaplanamaz"]
    have = sum(1 for u in uni if len((px.get(u["c"]) or {}).get("m") or []) >= 2)
    if have < 0.85 * len(uni):
        bad.append(f"fiyat geçmişi yalnız {have}/{len(uni)} şirkette")
    last = [e["m"][-1][0] for e in px.values() if e.get("m")]
    if last and asof and statistics.mode(last) < asof[:7]:
        bad.append(f"fiyat geçmişinin son ayı {statistics.mode(last)}; fiyat tarihi {asof}")
    if fx:
        devs = [abs(e["m"][-1][1] * fx / u["p"] - 1) for u in uni for e in [px.get(u["c"])] if e and e.get("m") and u.get("p") and e["m"][-1][0] == (asof or "")[:7]]
        if len(devs) >= 50:
            med = statistics.median(devs)
            if med > 0.05:
                bad.append(f"son dolar fiyatı × kur, TL fiyatını tutmuyor (ortanca sapma %{100 * med:.1f}): fiyat ya da kur alanını denetle (status.json içindeki prices.sample)")
    return bad


def check(cc):
    d, i = J("data", cc), J("data", cc, "in")
    st, uni_new = load(os.path.join(i, "status.json"), {}), load(os.path.join(i, "universe.json"))
    uni_old = load(os.path.join(d, "universe.json"), [])
    bad = []
    if not st.get("ok"):
        bad.append("toplayıcı hatalı bitti: " + "; ".join(st.get("errors", []))[:300])
    if not uni_new:
        bad.append("gelen evren boş")
        return bad, st
    if uni_old and abs(len(uni_new) - len(uni_old)) > 0.15 * len(uni_old):
        bad.append(f"şirket sayısı %15'ten çok değişti: {len(uni_old)} -> {len(uni_new)}")
    pe = sum(1 for u in uni_new if u.get("pe")) / len(uni_new)
    if not 0.30 <= pe <= 0.90:
        bad.append(f"F/K dolu oranı %{100 * pe:.0f} (beklenen %30-%90)")
    mac = load(os.path.join(i, "macro.json"), {})
    bad += check_prices(uni_new, load(os.path.join(i, "prices.json")), mac.get("fx"), st.get("price_date"))
    return bad, st


def accept(cc, dry=False):
    d, i = J("data", cc), J("data", cc, "in")
    bad, st = check(cc)
    for b in bad:
        print("DENETİM TUTMADI:", b)
    if bad:
        print("Hiçbir dosya değiştirilmedi. Yayımlama; nedeni çalıştırma özetine yaz.")
        sys.exit(1)
    old = load(os.path.join(d, "core.json"))
    keep = {f: open(os.path.join(d, f), "rb").read() for f in FILES + ("meta.json", "core.json") if os.path.exists(os.path.join(d, f))}
    try:
        for f in FILES:
            if os.path.exists(os.path.join(i, f)):
                shutil.copyfile(os.path.join(i, f), os.path.join(d, f))
        meta, mac = load(os.path.join(d, "meta.json")), load(os.path.join(i, "macro.json"), {})
        meta["asof"] = st.get("price_date") or meta.get("asof")
        meta["accepted"] = (st.get("fetched") or "")[:10]
        meta["accepted_at"] = st.get("fetched")
        px = st.get("prices") or {}
        meta["px_got"], meta["px_src"] = px.get("got"), px.get("src")
        if mac.get("fx"):
            meta["fx"] = mac["fx"]
        if mac.get("cpi_cur") is not None:
            meta.setdefault("cpi", {})["cur"] = mac["cpi_cur"]
        if mac.get("rates"):
            meta["rates_in"] = mac["rates"]
        json.dump(meta, open(os.path.join(d, "meta.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        core = funnel.run(cc)
        funnel.summary(core)
        (a, pa), (b, pb) = state(old), state(core)
        for name, key in (("kale", "castle"), ("fiyatı bekleyen", "watch")):
            ins = sorted(c for c in b if b[c] == key and a.get(c) != key)
            outs = sorted(c for c in a if a[c] == key and b.get(c) != key)
            if ins:
                print(f"{name} listesine girenler: " + ", ".join(ins))
            if outs:
                print(f"{name} listesinden çıkanlar: " + ", ".join(outs))
        if pa:
            if pb - pa:
                print("fiyat kuralına girenler: " + ", ".join(sorted(pb - pa)))
            if pa - pb:
                print("fiyat kuralından çıkanlar: " + ", ".join(sorted(pa - pb)))
    finally:
        if dry:
            for f, b in keep.items():
                open(os.path.join(d, f), "wb").write(b)
            for f in FILES:
                if f not in keep and os.path.exists(os.path.join(d, f)):
                    os.remove(os.path.join(d, f))
            print("(deneme: dosyalar eski haline döndürüldü)")


def reading(cc, limit=40):
    """Okuma listesi: fiyat kuralını sağlayan, kırmızı bayraksız, görüşü yazılmamış (ya da eskimiş) şirketler; büyükten küçüğe."""
    core = load(J("data", cc, "core.json"))
    rows = sorted([u for u in core["U"] if u.get("st") == "unread" and u.get("big")], key=lambda u: -u["m"])
    print(f"okunacak: {len(rows)} şirket (fiyat kuralını sağlayan, 1. ve 2. sorusu henüz yazılmamış)")
    for u in rows[:limit]:
        print(f'  {u["c"]:7} {u["n"][:32]:32} {u["s"][:22]:22} RSI {u.get("rsi"):>5} | PD {u["m"]:>10,.0f} mn | F/K {u.get("pe")} | PD/DD {u.get("pb")}')


if __name__ == "__main__":
    a = sys.argv[1:]
    if not a or a[0] == "--list":
        listing()
    elif "--read" in a:
        reading(a[0].upper())
    else:
        accept(a[0].upper(), dry="--dry" in a)
