#!/usr/bin/env python3
"""Prolonge les données intégrées dans index.html jusqu'à la dernière journée terminée (UTC).

  on  : bougies des pools            <- donnees/bougies/<id>.csv (collecte.py), mèches corrigées (règle des 3 %)
  lg  : historique long              <- Binance, Hyperliquid (HYPE), Yahoo Finance (QQQ, jours de bourse)
  rv  : variance réalisée 5 minutes  <- Binance (somme des 288 rendements au carré de la journée)
  DVOL                               <- donnees/dvol.csv
Met aussi à jour les chiffres du chapitre 6. Avant d'ajouter quoi que ce soit, le script recalcule les derniers jours
déjà présents et s'arrête s'ils ne correspondent pas. Bibliothèque standard uniquement.
"""
import csv, datetime as dt, json, math, os, re, statistics as st, sys, time, urllib.request

RACINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PAGE = os.path.join(RACINE, "index.html"); DON = os.path.join(RACINE, "donnees")
AUJ = dt.datetime.now(dt.timezone.utc).date(); FIN = AUJ - dt.timedelta(1)
SYM = dict(eth="ETHUSDT", wbtceth="ETHBTC", wbtc="BTCUSDT", sol="SOLUSDT")
MOIS = "janvier février mars avril mai juin juillet août septembre octobre novembre décembre".split()
CTRL = 5                                          # jours de recouvrement contrôlés
D = dt.date.fromisoformat
sig = lambda x, n=6: float(f"{x:.{n}g}")
ms = lambda d: int(dt.datetime(d.year, d.month, d.day, tzinfo=dt.timezone.utc).timestamp() * 1000)

def lire(url, corps=None):
    for i in range(5):
        try:
            r = urllib.request.Request(url, data=json.dumps(corps).encode() if corps else None,
                                       headers={"User-Agent": "Mozilla/5.0", "Content-Type": "application/json"})
            return json.load(urllib.request.urlopen(r, timeout=40))
        except Exception as e:
            err = e; time.sleep(3 * (i + 1))
    raise RuntimeError(f"{url} : {err}")

def binance(sym, pas, debut):
    out, t = [], ms(debut)
    while t < ms(AUJ):
        k = lire(f"https://data-api.binance.vision/api/v3/klines?symbol={sym}&interval={pas}&startTime={t}&endTime={ms(AUJ)-1}&limit=1000")
        if not k: break
        out += k; t = k[-1][6] + 1; time.sleep(.15)
    return out

jour = lambda t: dt.datetime.fromtimestamp(t / 1000, dt.timezone.utc).date()

def long_terme(pid, debut):
    if pid in SYM:
        R = {jour(k[0]): [float(x) for x in k[1:5]] for k in binance(SYM[pid], "1d", debut)}
        if pid == "wbtceth": R = {d: [1/o, 1/l, 1/h, 1/c] for d, (o, h, l, c) in R.items()}   # inverse de ETH / BTC
        return R
    if pid == "hype":
        k = lire("https://api.hyperliquid.xyz/info", {"type": "candleSnapshot", "req": {"coin": "@107", "interval": "1d", "startTime": ms(debut), "endTime": ms(AUJ) - 1}})
        return {jour(x["t"]): [float(x[z]) for z in "ohlc"] for x in k}
    y = lire(f"https://query1.finance.yahoo.com/v8/finance/chart/QQQ?period1={ms(debut)//1000}&period2={ms(AUJ)//1000}&interval=1d")["chart"]["result"][0]
    q = y["indicators"]["quote"][0]
    return {jour(t * 1000): [q[z][i] for z in ("open", "high", "low", "close")] for i, t in enumerate(y["timestamp"]) if q["close"][i]}

def rv5(sym, debut):
    """Variance réalisée : rendements close-to-close de 5 minutes ; le premier part de la clôture précédente."""
    k = binance(sym, "5m", debut - dt.timedelta(1)); S, n = {}, {}
    for a, b in zip(k, k[1:]):
        d = jour(b[0]); r = math.log(float(b[4]) / float(a[4])); S[d] = S.get(d, 0) + r * r; n[d] = n.get(d, 0) + 1
    return {d: v for d, v in S.items() if n[d] >= 280 and d >= debut}

def verifier(nom, ecarts, tol):
    m = max(ecarts); print(f"   contrôle {nom} : écart max {m:.2e} sur {len(ecarts)} valeurs")
    if m > tol: sys.exit(f"ARRÊT : {nom} ne correspond pas aux données existantes")

def pct(x, dec=0, signe=False): return f"{x:{'+' if signe else ''}.{dec}f}".replace(".", ",") + " %"

def main():
    s = open(PAGE, encoding="utf-8").read(); dec = json.JSONDecoder()
    i = s.index("window.VOLDATA=") + 15; P, e = dec.raw_decode(s[i:]); e += i
    j = s.index("window.VOLDVOL=") + 15; V, f = dec.raw_decode(s[j:]); f += j
    Q = {p["id"]: p for p in P}; meches = 0
    for pid, p in Q.items():
        print("==", p["name"])
        # 1. historique long
        g = p["lg"]; g0 = D(g["start"]); off = g.get("d") or list(range(len(g["c"])))
        dates = [g0 + dt.timedelta(x) for x in off]; R = long_terme(pid, dates[-CTRL])
        verifier("historique long", [abs(R[d][a] / g[z][len(dates)-CTRL+n] - 1) for n, d in enumerate(dates[-CTRL:]) for a, z in enumerate("ohlc")], 2e-4)
        neufs = [d for d in sorted(R) if dates[-1] < d <= FIN]
        for d in neufs:
            if "d" not in g and (d - g0).days != len(g["c"]): sys.exit(f"ARRÊT : jour manquant avant {d}")
            for a, z in enumerate("ohlc"): g[z].append(sig(R[d][a]))
            if "d" in g: g["d"].append((d - g0).days)
        print(f"   long : +{len(neufs)} -> {g0 + dt.timedelta((g.get('d') or range(len(g['c'])))[-1])}")
        # 2. bougies de la pool
        q = p["on"]; q0 = D(q["start"])
        B = {D(r["date"]): [float(r[z]) for z in ("open", "high", "low", "close")] for r in csv.DictReader(open(os.path.join(DON, "bougies", pid + ".csv")))}
        ref = None if pid == "qqq" else lambda d: [g[z][(d - g0).days] for z in "ohlc"]
        def corrige(d):
            o, h, l, c = B[d]; n = []
            if ref:
                O, H, L, C = ref(d)
                if math.log(h / H) > .03: n.append(f"haut {h:.6g}"); h = max(o, c) * H / max(O, C); n[-1] += f" -> {h:.6g}"
                if math.log(L / l) > .03: n.append(f"bas {l:.6g}"); l = min(o, c) * L / min(O, C); n[-1] += f" -> {l:.6g}"
            return [o, h, l, c], n
        fin = q0 + dt.timedelta(len(q["c"]) - 1)
        verifier("pool", [abs(corrige(fin - dt.timedelta(k))[0][a] / q[z][-1-k] - 1) for k in range(CTRL) for a, z in enumerate("ohlc")], 2e-4)
        d = fin + dt.timedelta(1)
        while d <= FIN:
            if d not in B: sys.exit(f"ARRÊT : {pid} {d} manque dans donnees/bougies")
            x, n = corrige(d)
            if n: print("   mèche corrigée", d, n); meches += len(n)
            if ref and abs(math.log(x[3] / ref(d)[3])) > .02: print("   ATTENTION clôture", d, x[3], ref(d)[3])
            for a, z in enumerate("ohlc"): q[z].append(sig(x[a]))
            d += dt.timedelta(1)
        print(f"   pool : {len(q['c'])} bougies -> {q0 + dt.timedelta(len(q['c'])-1)}")
        # 3. variance réalisée
        if p.get("rv"):
            r = p["rv"]; r0 = D(r["start"]); n0 = len(r["v"]); X = rv5(SYM[pid], r0 + dt.timedelta(n0 - 3))
            verifier("variance réalisée", [abs(X[r0 + dt.timedelta(n0-3+k)] / r["v"][n0-3+k] - 1) for k in range(3)], 5e-3)
            while r0 + dt.timedelta(len(r["v"])) <= FIN: r["v"].append(sig(X[r0 + dt.timedelta(len(r["v"]))], 5))
    # 4. DVOL
    T = {D(r["date"]): r for r in csv.DictReader(open(os.path.join(DON, "dvol.csv")))}
    for k, v in V.items():
        v0 = D(v["start"]); n0 = len(v["c"])
        verifier("DVOL " + k, [abs(float(T[v0 + dt.timedelta(n0-1-z)]["dvol_" + k]) / v["c"][-1-z] - 1) for z in range(CTRL)], 1e-3)
        while v0 + dt.timedelta(len(v["c"])) <= FIN: v["c"].append(float(T[v0 + dt.timedelta(len(v["c"]))]["dvol_" + k]))
    # 5. chapitre 6 : fiches et barres (rendements logarithmiques de l'historique long)
    S = {}
    for pid, p in Q.items():
        c, N = p["lg"]["c"], p["lgN"]; r = [math.log(b / a) for a, b in zip(c, c[1:])]; sd = st.stdev(r)
        S[pid] = (100 * st.stdev(r[-N:]) * N ** .5, 100 * st.stdev(r[-90:]) * N ** .5, 100 * max(r), 100 * min(r), 100 * sum(abs(x) > 3 * sd for x in r) / len(r))
    js = lambda o: json.dumps(o, separators=(",", ":"), ensure_ascii=False)
    s = s[:i] + js(P) + s[e:j] + js(V) + s[f:]
    vmax = max(v[0] for v in S.values())
    for pid, p in Q.items():
        a, b, h, l, x = S[pid]; print(p["name"], [round(z, 2) for z in S[pid]])
        s, n = re.subn(r'(<span class="pb-n">' + re.escape(p["name"]) + r'</span><span class="pb-t"><i style="width:)[\d.]+(%"></i></span><span class="pb-v">)[^<]*', lambda m: f"{m[1]}{100*a/vmax:.1f}{m[2]}{pct(a)}", s); assert n == 1
        m = s.index(f'data-open-pool="{pid}"'); k = s.rindex('<div class="pc-stats">', 0, m); bloc = s[k:m]
        val = iter([pct(a), pct(b), pct(h, 1, True), pct(l, 1, True), pct(x, 2)])
        neuf, n = re.subn(r"<b>[^<]*</b>", lambda _: f"<b>{next(val)}</b>", bloc, count=5); assert n == 5
        s = s[:k] + neuf + s[m:]
    fr = lambda d: f"{'1er' if d.day == 1 else d.day} {MOIS[d.month-1]} {d.year}"
    s, n = re.subn(r"(dernière année de cotation\), jusqu'au )[^.]*\.", lambda m: m[1] + fr(FIN) + ".", s); assert n == 1
    open(PAGE, "w", encoding="utf-8").write(s); print("mèches corrigées en plus :", meches, "· données jusqu'au", fr(FIN))

if __name__ == "__main__": main()
