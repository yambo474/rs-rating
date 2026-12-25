"""RS Rating propio: misma formula que Fred6725/relative-strength (Apache-2.0).

Precios: Alpaca (principal) o Yahoo (respaldo). Nunca se mezclan en una corrida.

  python rs.py publicar                       corrida diaria, escribe output/
  python rs.py comparar                       recalcula el 09/12/2026 y lo mide contra Fred
"""
import csv, datetime as dt, json, os, re, sys, time
from zoneinfo import ZoneInfo

import pandas as pd
import requests

AQUI = os.path.dirname(os.path.abspath(__file__))
SALIDA = os.path.join(AQUI, "output")
REFERENCIA = os.path.join(AQUI, "datos", "referencia_fred_2026-12-09.csv")
FECHA_REF = dt.date(2026, 12, 9)
BREAKPOINTS_REF = [204.23, 125.84, 102.4, 94.12, 75.66, 37.17, 11.38]

INDICE = "SPY"
MIN_TICKERS = 5000        # con menos cobertura no se publica
MIN_RUEDAS = 120          # igual que Fred
RS_MAXIMO = 590           # igual que Fred: por encima es dato roto
DIAS_VIEJO = 5            # dias corridos: tolera un fin de semana largo
LOTE = 100
NIVELES = [98, 89, 69, 49, 29, 9, 1]

COLUMNAS = ["Rank", "Ticker", "Sector", "Industry", "Exchange", "Relative Strength",
            "Percentile", "1M_RS_Percentile", "3M_RS_Percentile", "6M_RS_Percentile",
            "Price", "MarketCap", "Float", "ShortFloatPct", "PctFrom52WkHigh",
            "AvgVol10", "AvgVol30", "AvgVol50", "RevenueGrowth"]


class FuenteFallida(Exception):
    pass


# ---------- calculo ----------

def fuerza(c):
    """0,4 del ultimo trimestre + 0,2 de 6, 9 y 12 meses."""
    total = 0.0
    for n, peso in ((1, .4), (2, .2), (3, .2), (4, .2)):
        v = c[-min(len(c), n * 63):]
        total += peso * (v[-1] / v[0] - 1)
    return total


def rs(c, ref):
    return int((1 + fuerza(c)) / (1 + fuerza(ref)) * 100 * 100) / 100


def promedio(v, n):
    v = v[-n:]
    return int(sum(v) / len(v)) if v else None


def percentiles(serie):
    return pd.qcut(serie, 100, labels=False, duplicates="drop").astype(int)


def breakpoints(df):
    """RS mas alto dentro de cada percentil: la misma definicion de Fred."""
    salida = []
    for n in NIVELES:
        g = df.loc[df["Percentile"] == n, "Relative Strength"]
        if g.empty:
            raise FuenteFallida(f"sin acciones en el percentil {n}")
        salida.append(round(float(g.max()), 2))
    if any(a <= b for a, b in zip(salida, salida[1:])):
        raise FuenteFallida(f"breakpoints desordenados: {salida}")
    return salida


def ranking(precios, universo):
    """precios: {ticker: [(fecha, cierre, maximo, volumen), ...]} en orden de fecha."""
    if INDICE not in precios:
        raise FuenteFallida("falta SPY")
    ref = [b[1] for b in precios[INDICE]]
    ultima = precios[INDICE][-1][0]
    if len(ref) < 252 + 120:
        raise FuenteFallida(f"SPY tiene solo {len(ref)} ruedas")
    filas, viejos = [], 0
    for t, barras in precios.items():
        if t == INDICE or t not in universo or len(barras) < MIN_RUEDAS:
            continue
        if (ultima - barras[-1][0]).days > DIAS_VIEJO:   # suspendida o deslistada
            viejos += 1
            continue
        c = [b[1] for b in barras]
        valor = rs(c, ref)
        if valor >= RS_MAXIMO:
            continue
        # Fred resta 20/60/120 ruedas; con 120 justas no queda historia para 6M
        hist = [rs(c[:-m], ref[:-m]) if len(c) > m else rs(c[:1], ref[:-m]) for m in (20, 60, 120)]
        vol = [b[3] for b in barras]
        tope = max(b[2] for b in barras[-252:])
        u = universo[t]
        filas.append([0, t, u["sector"], u["industria"], u["mercado"], valor, 0, *hist,
                      round(c[-1], 2), None, None, None, round((c[-1] / tope - 1) * 100, 2),
                      promedio(vol, 10), promedio(vol, 30), promedio(vol, 50), None])
    if len(filas) < MIN_TICKERS:
        raise FuenteFallida(f"solo {len(filas)} acciones calculadas (minimo {MIN_TICKERS})")
    df = pd.DataFrame(filas, columns=COLUMNAS)
    df["Percentile"] = percentiles(df["Relative Strength"])
    for col in ("1M_RS_Percentile", "3M_RS_Percentile", "6M_RS_Percentile"):
        df[col] = percentiles(df[col])
    df = df.sort_values("Relative Strength", ascending=False, kind="stable")
    df["Rank"] = range(1, len(df) + 1)
    print(f"{len(df)} acciones calculadas, {viejos} descartadas por no cotizar, cierre {ultima}")
    return df, breakpoints(df), ultima


# ---------- universo ----------

MERCADOS = {"Q": "NASDAQ", "A": "NYSE ARCA", "N": "NYSE", "P": "NYSE ARCA", "Z": "BATS", "V": "IEXG"}
ES_ACCION = re.compile(r"common|ordinary|depositary|class [a-c]\b|shares", re.I)
NO_ES_ACCION = re.compile(r"warrant|\bright|\bunits?\b|preferred|preference|\bnotes?\b|debenture|%|\betf\b|\betn\b", re.I)


def leer_referencia():
    with open(REFERENCIA, encoding="utf-8") as f:
        return {r["Ticker"]: r for r in csv.DictReader(f)}


def leer_universo(texto, base):
    """Acciones no ETF del listado de Nasdaq Trader. Sector e industria salen de la base."""
    salida = {}
    for linea in texto.splitlines()[1:]:
        v = linea.split("|")
        if len(v) < 8 or not re.fullmatch(r"[A-Z]+", v[1]) or v[5] != "N" or v[7] != "N":
            continue
        t, nombre = v[1], v[2]
        if t in base:
            sector, industria = base[t]["Sector"], base[t]["Industry"]
        elif ES_ACCION.search(nombre) and not NO_ES_ACCION.search(nombre):
            sector = industria = "Unknown"
        else:
            continue
        salida[t] = {"sector": sector, "industria": industria, "mercado": MERCADOS.get(v[3], "n/a")}
    return salida


def bajar_universo(base):
    for url in ("https://www.nasdaqtrader.com/dynamic/SymDir/nasdaqtraded.txt",
                "https://ftp.nasdaqtrader.com/SymbolDirectory/nasdaqtraded.txt"):
        try:
            r = requests.get(url, timeout=60)
            r.raise_for_status()
            u = leer_universo(r.text, base)
            if len(u) >= MIN_TICKERS:
                print(f"Universo: {len(u)} acciones")
                return u
            print(f"Listado incompleto en {url}: {len(u)}")
        except requests.RequestException as e:
            print(f"No se pudo leer {url}: {type(e).__name__}")
    raise SystemExit("ERROR: no se pudo bajar el listado de acciones. No se publica nada.")


# ---------- fuentes de precios ----------

def pedir_alpaca(url, params, cab):
    for intento in range(6):
        try:
            r = requests.get(url, params=params, headers=cab, timeout=60)
        except requests.RequestException as e:
            print(f"  red: {type(e).__name__}, reintento")
            time.sleep(5 * (intento + 1))
            continue
        if r.status_code == 429 or r.status_code >= 500:
            time.sleep(10 * (intento + 1))
            continue
        return r
    raise FuenteFallida("Alpaca no responde despues de 6 intentos")


def precios_alpaca(tickers, desde, hasta):
    clave, secreto = os.getenv("ALPACA_KEY_ID", "").strip(), os.getenv("ALPACA_SECRET_KEY", "").strip()
    if not clave or not secreto:
        raise FuenteFallida("faltan los secretos ALPACA_KEY_ID / ALPACA_SECRET_KEY")
    cab = {"APCA-API-KEY-ID": clave, "APCA-API-SECRET-KEY": secreto}
    # El plan gratis no entrega los ultimos 15 minutos
    limite = dt.datetime.now(dt.timezone.utc) - dt.timedelta(minutes=20)
    fin_dia = dt.datetime.combine(hasta, dt.time(23, 59), ZoneInfo("America/New_York")).astimezone(dt.timezone.utc)
    fin = min(limite, fin_dia).strftime("%Y-%m-%dT%H:%M:%SZ")
    precios = {}
    for i in range(0, len(tickers), LOTE):
        lote, token = list(tickers[i:i + LOTE]), None
        while lote:
            p = {"symbols": ",".join(lote), "timeframe": "1Day", "start": desde.isoformat(), "end": fin,
                 "adjustment": "all", "feed": "sip", "limit": 10000}
            if token:
                p["page_token"] = token
            r = pedir_alpaca("https://data.alpaca.markets/v2/stocks/bars", p, cab)
            if r.status_code == 400:
                malo = re.search(r"invalid symbol:?\s*([A-Z]+)", r.text)
                if malo and malo.group(1) in lote:
                    lote.remove(malo.group(1))
                    token = None
                    for t in lote:
                        precios.pop(t, None)
                    continue
            if r.status_code != 200:
                raise FuenteFallida(f"Alpaca respondio {r.status_code}: {r.text[:200]}")
            d = r.json()
            for t, barras in (d.get("bars") or {}).items():
                precios.setdefault(t, []).extend(
                    (dt.datetime.fromisoformat(b["t"].replace("Z", "+00:00"))
                       .astimezone(ZoneInfo("America/New_York")).date(), b["c"], b["h"], b["v"]) for b in barras)
            token = d.get("next_page_token")
            time.sleep(.32)              # menos de 200 pedidos por minuto
            if not token:
                break
        if i // LOTE % 10 == 0:
            print(f"  Alpaca: {min(i + LOTE, len(tickers))}/{len(tickers)}")
    return precios


def precios_yahoo(tickers, desde, hasta):
    import yfinance as yf
    precios = {}
    for i in range(0, len(tickers), LOTE):
        lote = tickers[i:i + LOTE]
        for intento in range(3):
            try:
                d = yf.download(lote, start=desde, end=hasta + dt.timedelta(days=1), auto_adjust=True,
                                progress=False, threads=True, group_by="ticker")
            except Exception as e:
                print(f"  Yahoo: {type(e).__name__}, reintento")
                d = None
            if d is not None and not d.empty:
                break
            time.sleep(15 * (intento + 1))
        else:
            continue
        for t in lote:
            if t not in d.columns.get_level_values(0):
                continue
            x = d[t].dropna(subset=["Close", "High"])
            if len(x):
                precios[t] = [(f.date(), float(c), float(h), 0 if pd.isna(v) else float(v))
                              for f, c, h, v in zip(x.index, x["Close"], x["High"], x["Volume"])]
        if i // LOTE % 10 == 0:
            print(f"  Yahoo: {min(i + LOTE, len(tickers))}/{len(tickers)}")
    return precios


FUENTES = [("Alpaca", precios_alpaca), ("Yahoo", precios_yahoo)]


def calcular(hasta, universo):
    tickers = [INDICE] + sorted(t for t in universo if t != INDICE)
    desde = hasta - dt.timedelta(days=548)     # 18 meses, igual que Fred
    for nombre, bajar in FUENTES:
        print(f"== Fuente: {nombre} ==")
        try:
            df, bp, ultima = ranking(bajar(tickers, desde, hasta), universo)
            if (hasta - ultima).days > DIAS_VIEJO:
                raise FuenteFallida(f"ultimo cierre {ultima}, demasiado viejo")
            return nombre, df, bp, ultima
        except FuenteFallida as e:
            print(f"::warning::{nombre} descartada: {e}")
    raise SystemExit("ERROR: ninguna fuente sirvio. No se publica nada; quedan los datos anteriores.")


# ---------- modos ----------

def resumen(texto):
    print(texto)
    if os.getenv("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write(texto + "\n")


def ultimo_dia_cerrado(ahora=None):
    """Hoy solo cuenta despues de las 16:30 de Nueva York."""
    ahora = ahora or dt.datetime.now(ZoneInfo("America/New_York"))
    return ahora.date() if ahora.time() >= dt.time(16, 30) else ahora.date() - dt.timedelta(days=1)


def publicar():
    fuente, df, bp, ultima = calcular(ultimo_dia_cerrado(), bajar_universo(leer_referencia()))
    os.makedirs(SALIDA, exist_ok=True)
    df.to_csv(os.path.join(SALIDA, "rs_stocks.csv"), index=False)
    with open(os.path.join(SALIDA, "breakpoints.csv"), "w", encoding="utf-8") as f:
        f.write("Cierre,Fuente,Breakpoints\n")
        f.write(f'{ultima},{fuente},"{",".join(map(str, bp))}"\n')
    with open(os.path.join(SALIDA, "estado.json"), "w", encoding="utf-8") as f:
        json.dump({"cierre": str(ultima), "fuente": fuente, "acciones": len(df), "breakpoints": bp}, f, indent=1)
    resumen(f"## RS publicado\n\n- Cierre: **{ultima}**\n- Fuente: **{fuente}**\n- Acciones: **{len(df)}**\n"
            f"- Breakpoints para Vela: `{','.join(map(str, bp))}`")


def comparar_con(df, bp, base):
    x = df.set_index("Ticker").join(
        pd.DataFrame(base.values()).set_index("Ticker")[["Relative Strength", "Percentile", "Price"]].astype(float),
        rsuffix="_f", how="inner")
    dif_rs = ((x["Relative Strength"] / x["Relative Strength_f"] - 1).abs() * 100)
    dif_p = (x["Percentile"] - x["Percentile_f"]).abs()
    a, b = set(x.index[x["Percentile"] >= 90]), set(x.index[x["Percentile_f"] >= 90])
    return {
        "comunes": len(x), "cobertura": len(x) / len(base) * 100,
        "precio_mediana": ((x["Price"] / x["Price_f"] - 1).abs() * 100).median(),
        "rs_mediana": dif_rs.median(), "rs_p95": dif_rs.quantile(.95),
        "perc_2": (dif_p <= 2).mean() * 100, "rs90": len(a & b) / len(b) * 100,
        "bp90": abs(bp[1] / BREAKPOINTS_REF[1] - 1) * 100,
    }


def comparar():
    base = leer_referencia()
    universo = bajar_universo(base)
    tickers = [INDICE] + sorted(universo)
    alguno = False
    for nombre, bajar in FUENTES:
        try:
            df, bp, ultima = ranking(bajar(tickers, FECHA_REF - dt.timedelta(days=548), FECHA_REF), universo)
            if ultima != FECHA_REF:
                raise FuenteFallida(f"el ultimo cierre es {ultima}, no {FECHA_REF}")
        except FuenteFallida as e:
            resumen(f"## {nombre}: no se pudo comparar\n\n{e}\n")
            continue
        m = comparar_con(df, bp, base)
        ok = m["cobertura"] >= 90 and m["rs_mediana"] <= 1 and m["perc_2"] >= 90 and m["rs90"] >= 90 and m["bp90"] <= 2
        alguno = alguno or ok
        resumen(f"## {nombre} contra Fred (cierre {FECHA_REF}): {'COINCIDE' if ok else 'NO COINCIDE'}\n\n"
                f"| Control | Resultado | Exigido |\n|---|---|---|\n"
                f"| Acciones de Fred cubiertas | {m['cobertura']:.1f}% ({m['comunes']}) | 90% o mas |\n"
                f"| Diferencia de RS, mediana | {m['rs_mediana']:.2f}% | 1% o menos |\n"
                f"| Percentil a 2 puntos o menos | {m['perc_2']:.1f}% | 90% o mas |\n"
                f"| Lideres RS 90+ que coinciden | {m['rs90']:.1f}% | 90% o mas |\n"
                f"| Diferencia en el corte de RS 90 | {m['bp90']:.2f}% | 2% o menos |\n"
                f"| Diferencia de RS, percentil 95 | {m['rs_p95']:.2f}% | informativo |\n"
                f"| Diferencia de precio, mediana | {m['precio_mediana']:.2f}% | informativo |\n\n"
                f"Breakpoints propios: `{','.join(map(str, bp))}`\n\n"
                f"Breakpoints de Fred: `{','.join(map(str, BREAKPOINTS_REF))}`\n")
    if not alguno:
        raise SystemExit("Ninguna fuente coincide con Fred. No conectar la planilla.")


if __name__ == "__main__":
    modo = sys.argv[1] if len(sys.argv) > 1 else ""
    if modo not in ("publicar", "comparar"):
        raise SystemExit("Uso: python rs.py publicar | comparar")
    {"publicar": publicar, "comparar": comparar}[modo]()
