"""Scraper Serie C (livesoccertv): partite, classifiche dei 3 gironi, loghi.

Uso:  python scraper.py               (scarica con richiesta HTTP)
      python scraper.py pagina.html   (analizza una pagina salvata a mano)
"""
import json
import os
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urljoin
from zoneinfo import ZoneInfo

import requests
from bs4 import BeautifulSoup

URL = "https://www.livesoccertv.com/it/competitions/italy/lega-pro-1/"
ROMA = ZoneInfo("Europe/Rome")
UA = "Mozilla/5.0 (compatible; MatchScheduleBot/1.0; personal use, few requests/day)"
ROOT = Path(__file__).parent
DATA = ROOT / "data"
LOGHI = ROOT / "logos"
SQUADRE_PER_GIRO = int(os.environ.get("SQUADRE_PER_GIRO", "12"))  # pagine squadra per esecuzione
PAUSA = float(os.environ.get("PAUSA_SQUADRE", "2"))  # secondi tra una richiesta e l'altra


def testo(el):
    return " ".join(el.get_text(" ", strip=True).split())


def slug(href):
    return href.rstrip("/").split("/")[-1]


def img_url(img):
    if not img:
        return None
    src = img.get("data-src") or img.get("src") or ""
    if not src or src.startswith("data:"):
        return None
    return urljoin(URL, src.split("?")[0])


def classifiche(soup):
    gironi = {}
    girone = None
    for tr in soup.find_all("tr"):
        if tr.find("table"):
            continue
        riga = testo(tr)
        m = re.search(r"Girone\s+([ABC])\b", riga, re.I)
        link = tr.select_one('a[href*="/teams/italy/"]')
        if m and not link:
            girone = m.group(1).upper()
            continue
        if not (girone and link):
            continue
        celle = tr.find_all("td", recursive=False)
        idx = next((i for i, td in enumerate(celle) if link in td.find_all("a")), None)
        if idx is None:
            continue
        nums = [testo(td) for td in celle[idx + 1:idx + 9]]
        if len(nums) < 8 or not all(re.fullmatch(r"[+-]?\d+", n) for n in nums):
            continue
        forma = testo(celle[idx + 9]) if len(celle) > idx + 9 else ""
        pos = testo(celle[0])
        squadre = gironi.setdefault(girone, [])
        pg, v, p, s, gf, gs, dr, pt = map(int, nums)
        squadre.append({
            "pos": int(pos) if pos.isdigit() else len(squadre) + 1,
            "squadra": testo(link),
            "id": slug(link["href"]),
            "pg": pg, "v": v, "p": p, "s": s,
            "gf": gf, "gs": gs, "dr": dr, "pt": pt,
            "forma": "".join(re.findall(r"[VPSWDL]", forma)),
            "logo_url": img_url(tr.find("img")),
        })
    return gironi


def partite(soup, fuso=ROMA, solo_campionato=False):
    risultato = []
    data = None
    for tr in soup.find_all("tr"):
        if tr.find("table"):
            continue
        giorno = tr.select_one('a[href*="/schedules/20"]')
        if giorno:
            m = re.search(r"\d{4}-\d{2}-\d{2}", giorno["href"])
            data = m.group(0) if m else data
            continue
        link = tr.select_one('a[href*="/match/"]')
        if not (data and link):
            continue

        if solo_campionato:
            comp = tr.select_one('a[href*="/competitions/"]')
            if comp and "lega-pro-1" not in comp["href"]:
                continue  # coppa o amichevole: non è il campionato

        nome = testo(link)
        m = re.match(r"^(.*?)\s+(\d+)\s*-\s*(\d+)\s+(.*)$", nome)
        if m:
            casa, gc, gt, ospite = m.group(1), int(m.group(2)), int(m.group(3)), m.group(4)
        else:
            parti = re.split(r"\s+(?:-|vs\.?)\s+", nome, maxsplit=1)
            if len(parti) != 2:
                continue
            casa, ospite, gc, gt = parti[0], parti[1], None, None

        giorno_partita, ora = data, None
        ts = tr.select_one("[dv]")  # timestamp in millisecondi, se presente
        if ts and ts["dv"].isdigit():
            dt = datetime.fromtimestamp(int(ts["dv"]) / 1000, ROMA)
            giorno_partita, ora = dt.strftime("%Y-%m-%d"), dt.strftime("%H:%M")
        else:
            # orario così come mostrato, nel fuso della pagina -> convertito in ora italiana
            o = re.search(r"\b(\d{1,2}):(\d{2})\s*([ap]m)?", testo(tr), re.I)
            if o:
                h = int(o.group(1))
                if o.group(3):
                    h = h % 12 + (12 if o.group(3).lower() == "pm" else 0)
                dt = datetime.strptime(data, "%Y-%m-%d").replace(
                    hour=h, minute=int(o.group(2)), tzinfo=fuso).astimezone(ROMA)
                giorno_partita, ora = dt.strftime("%Y-%m-%d"), dt.strftime("%H:%M")

        mid = re.search(r"#(\d+)", link["href"])
        canali = [testo(a) for a in tr.select('a[href*="/channels/"]') if testo(a)]
        risultato.append({
            "id": mid.group(1) if mid else link["href"],
            "data": giorno_partita,
            "ora": ora,
            "casa": casa,
            "ospite": ospite,
            "gol_casa": gc,
            "gol_ospite": gt,
            "canali": list(dict.fromkeys(canali)),
            "url": urljoin(URL, link["href"]),
        })
    return risultato


def scarica(url):
    """Richiesta HTTP semplice, dichiarata come bot (come merge_epg.py)."""
    r = requests.get(url, headers={"User-Agent": UA, "Accept-Language": "it"}, timeout=30)
    if r.status_code in (403, 429):
        sys.exit(f"Il sito blocca la richiesta (HTTP {r.status_code}); i dati non sono stati toccati.")
    return r


def scarica_pagina():
    r = scarica(URL)
    if not r.ok:
        sys.exit(f"Errore download: HTTP {r.status_code}; i dati non sono stati toccati.")
    return r.text


def scarica_loghi(squadre):
    """Scarica solo i loghi mancanti."""
    LOGHI.mkdir(exist_ok=True)
    for s in squadre:
        url = s["logo_url"]
        esistente = next(LOGHI.glob(s["id"] + ".*"), None)
        if esistente:
            s["logo"] = f"logos/{esistente.name}"
            continue
        s["logo"] = None
        if not url or "generic" in url:  # il sito non ha il logo
            print(f"Logo non disponibile: {s['squadra']} (metti logos/{s['id']}.png)")
            continue
        r = requests.get(url, headers={"User-Agent": UA, "Referer": URL}, timeout=30)
        if r.ok and r.headers.get("content-type", "").startswith("image/"):
            file = LOGHI / (s["id"] + Path(url).suffix)
            file.write_bytes(r.content)
            s["logo"] = f"logos/{file.name}"
        else:
            print(f"Errore logo {s['squadra']}: HTTP {r.status_code}")


def scegli_squadre(squadre, stato):
    """Le squadre lette meno di recente per prime: a ogni giro si coprono quelle rimaste indietro."""
    ordine = sorted(squadre, key=lambda s: stato.get(s["id"], ""))
    return ordine[:SQUADRE_PER_GIRO]


def scarica_squadre(squadre, stato, nomi):
    """Legge la pagina di alcune squadre (a rotazione) e ne ricava partite giocate e future.
    Un errore su una squadra non ferma le altre; un blocco del sito (403/429) interrompe il giro."""
    trovate = []
    for s in scegli_squadre(squadre, stato):
        url = urljoin(URL, f"/it/teams/italy/{s['id']}/")
        try:
            r = requests.get(url, headers={"User-Agent": UA, "Accept-Language": "it"}, timeout=30)
        except requests.RequestException as e:
            print(f"Squadra {s['squadra']}: errore di rete ({e})")
            continue
        if r.status_code in (403, 429):
            print(f"Il sito blocca le richieste (HTTP {r.status_code}): giro squadre interrotto.")
            break
        if not r.ok:
            print(f"Squadra {s['squadra']}: HTTP {r.status_code}")
            continue
        fuso = ZoneInfo(os.environ.get("PAGE_TZ", "America/New_York"))
        trovate_squadra = [
            p for p in partite(BeautifulSoup(r.text, "html.parser"), fuso, solo_campionato=True)
            if p["casa"] in nomi and p["ospite"] in nomi  # solo partite tra squadre di Serie C
        ]
        stato[s["id"]] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        print(f"Squadra {s['squadra']}: {len(trovate_squadra)} partite")
        trovate += trovate_squadra
        time.sleep(PAUSA)
    return trovate


def leggi(file, default):
    try:
        return json.loads(file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def leggi_partite(nome):
    """Partite già salvate, per id. Se il file esiste ma è rotto si ferma, per non perdere lo storico."""
    file = DATA / nome
    if not file.exists():
        return {}
    try:
        return {p["id"]: p for p in json.loads(file.read_text(encoding="utf-8"))["dati"]}
    except (ValueError, KeyError, TypeError):
        sys.exit(f"{file} è danneggiato: ripristinalo da git. I dati non sono stati toccati.")


def unisci(vecchia, nuova):
    """Aggiorna una partita senza cancellare risultato, orario, canali o loghi già noti."""
    return {**vecchia, **{k: v for k, v in nuova.items() if v not in (None, "", [])}}


def aggiorna_archivio(archivio, partite_note, oggi):
    """Le partite entrano in archivio solo il giorno dopo la data, per dare tempo al risultato finale.
    Quelle di ieri già in archivio continuano ad aggiornarsi; quelle di oggi o future non ci stanno."""
    limite = (datetime.strptime(oggi, "%Y-%m-%d") - timedelta(days=1)).strftime("%Y-%m-%d")
    for p in partite_note:
        if p["data"] < limite:
            if p.get("gol_casa") is None:
                print(f"Attenzione, archiviata senza risultato: {p['casa']} - {p['ospite']} ({p['data']})")
            archivio[p["id"]] = unisci(archivio.get(p["id"], {}), p)
        elif p["data"] == limite and p["id"] in archivio:
            archivio[p["id"]] = unisci(archivio[p["id"]], p)  # già archiviata: aggiorna il risultato
        elif p["data"] >= oggi:
            archivio.pop(p["id"], None)  # oggi o rinviata a una data futura: non sta in archivio
    return archivio


def stagione(data):
    """'2026-12-20' -> '2026-27' (la stagione cambia il 1 luglio)."""
    anno, mese = int(data[:4]), int(data[5:7])
    inizio = anno if mese >= 7 else anno - 1
    return f"{inizio}-{(inizio + 1) % 100:02d}"


def stagioni_vecchie(archivio, oggi):
    """Toglie da archivio.json (stagione corrente) le partite di stagioni passate, divise per stagione."""
    corrente = stagione(oggi)
    vecchie = {}
    for pid in [i for i, p in archivio.items() if stagione(p["data"]) != corrente]:
        p = archivio.pop(pid)
        vecchie.setdefault(stagione(p["data"]), {})[pid] = p
    return vecchie


def per_data(partite_per_id):
    return sorted(partite_per_id.values(), key=lambda p: (p["data"], p["ora"] or ""))


def salva(nome, contenuto):
    file = DATA / nome
    vecchio = leggi(file, {})
    if vecchio.get("dati") == contenuto:  # niente commit inutili
        return
    file.write_text(json.dumps({
        "aggiornato": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "dati": contenuto,
    }, ensure_ascii=False, indent=2), encoding="utf-8")


def main():
    DATA.mkdir(exist_ok=True)
    offline = len(sys.argv) > 1
    html = Path(sys.argv[1]).read_text(encoding="utf-8") if offline else scarica_pagina()
    soup = BeautifulSoup(html, "html.parser")
    gironi = classifiche(soup)
    # come in merge_epg.py; una pagina salvata dal tuo browser è già in ora italiana
    fuso = ROMA if offline else ZoneInfo(os.environ.get("PAGE_TZ", "America/New_York"))
    nuove = partite(soup, fuso)

    totale = sum(len(v) for v in gironi.values())
    if len(gironi) != 3 or totale < 54 or not nuove:
        (ROOT / "debug.html").write_text(html, encoding="utf-8")
        sys.exit(f"Scraping incompleto (gironi={len(gironi)}, squadre={totale}, "
                 f"partite={len(nuove)}). Vedi debug.html; i dati non sono stati toccati.")

    # si leggono prima di tutto: se un file è rotto non si scrive nulla
    tutte = leggi_partite("partite.json")
    archivio = leggi_partite("archivio.json")

    squadre = [s for v in gironi.values() for s in v]
    scarica_loghi(squadre)

    # le partite si accumulano nel tempo (la pagina ne mostra solo alcune)
    loghi = {s["squadra"]: s["logo"] for s in squadre}
    for p in nuove:
        p["logo_casa"] = loghi.get(p["casa"])
        p["logo_ospite"] = loghi.get(p["ospite"])
        tutte[p["id"]] = unisci(tutte.get(p["id"], p), p)

    # pagine delle singole squadre: recuperano partite che la pagina del campionato non mostra più
    dalle_squadre = []
    if not offline:
        stato = leggi(DATA / "stato_squadre.json", {})
        dalle_squadre = scarica_squadre(squadre, stato, {s["squadra"] for s in squadre})
        for p in dalle_squadre:
            p["logo_casa"] = loghi.get(p["casa"])
            p["logo_ospite"] = loghi.get(p["ospite"])
            tutte[p["id"]] = unisci(tutte.get(p["id"], p), p)
        (DATA / "stato_squadre.json").write_text(
            json.dumps(stato, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")

    oggi = datetime.now(ROMA).strftime("%Y-%m-%d")
    aggiorna_archivio(archivio, tutte.values(), oggi)

    # stagioni concluse: archivio-AAAA-AA.json (si leggono tutti prima di scrivere)
    vecchie = stagioni_vecchie(archivio, oggi)
    storici = {}
    for nome_stagione, nuove_vecchie in vecchie.items():
        storico = leggi_partite(f"archivio-{nome_stagione}.json")
        for pid, p in nuove_vecchie.items():
            storico[pid] = unisci(storico.get(pid, {}), p)
        storici[nome_stagione] = storico
    for nome_stagione, storico in storici.items():
        salva(f"archivio-{nome_stagione}.json", per_data(storico))
    stagioni = sorted({f.name[9:-5] for f in DATA.glob("archivio-*.json")} | set(storici))
    salva("archivio_indice.json", {"corrente": stagione(oggi), "precedenti": stagioni})

    salva("classifiche.json", gironi)
    salva("partite.json", per_data(tutte))
    salva("archivio.json", per_data(archivio))
    print(f"OK: {totale} squadre, {len(nuove)} partite in pagina, "
          f"{len(dalle_squadre)} lette dalle pagine squadra, "
          f"{len(tutte)} totali, {len(archivio)} passate in archivio")


if __name__ == "__main__":
    main()

