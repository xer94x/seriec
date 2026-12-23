"""Scraper Serie C (livesoccertv): partite, classifiche dei 3 gironi, loghi.

Uso:  python scraper.py               (scarica con browser headless)
      python scraper.py pagina.html   (analizza una pagina salvata a mano)
"""
import json
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urljoin
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup

URL = "https://www.livesoccertv.com/it/competitions/italy/lega-pro-1/"
ROMA = ZoneInfo("Europe/Rome")
ROOT = Path(__file__).parent
DATA = ROOT / "data"
LOGHI = ROOT / "logos"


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


def partite(soup):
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
            # orario così come mostrato (il browser è impostato su Europe/Rome)
            o = re.search(r"\b(\d{1,2}):(\d{2})\s*([ap]m)?", testo(tr), re.I)
            if o:
                h = int(o.group(1))
                if o.group(3):
                    h = h % 12 + (12 if o.group(3).lower() == "pm" else 0)
                ora = f"{h:02d}:{o.group(2)}"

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


def scarica_pagina():
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        ctx = browser.new_context(locale="it-IT", timezone_id="Europe/Rome")
        page = ctx.new_page()
        html = ""
        for tentativo in range(3):
            try:
                page.goto(URL, wait_until="domcontentloaded", timeout=60000)
                page.wait_for_selector('a[href*="/teams/italy/"]', state="attached", timeout=30000)
                page.wait_for_timeout(3000)
                html = page.content()
                break
            except Exception as e:
                print(f"Tentativo {tentativo + 1} fallito: {e}")
                html = page.content()
                time.sleep(10)
        browser.close()
    return html


def scarica_loghi(squadre):
    """Scarica solo i loghi mancanti."""
    from playwright.sync_api import sync_playwright

    LOGHI.mkdir(exist_ok=True)
    with sync_playwright() as pw:
        req = pw.request.new_context(extra_http_headers={"Referer": URL})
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
            r = req.get(url)
            if r.ok and r.headers.get("content-type", "").startswith("image/"):
                file = LOGHI / (s["id"] + Path(url).suffix)
                file.write_bytes(r.body())
                s["logo"] = f"logos/{file.name}"
            else:
                print(f"Errore logo {s['squadra']}: HTTP {r.status}")
        req.dispose()


def leggi(file, default):
    try:
        return json.loads(file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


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
    nuove = partite(soup)

    totale = sum(len(v) for v in gironi.values())
    if len(gironi) != 3 or totale < 54 or not nuove:
        (ROOT / "debug.html").write_text(html, encoding="utf-8")
        sys.exit(f"Scraping incompleto (gironi={len(gironi)}, squadre={totale}, "
                 f"partite={len(nuove)}). Vedi debug.html; i dati non sono stati toccati.")

    squadre = [s for v in gironi.values() for s in v]
    scarica_loghi(squadre)

    # le partite si accumulano nel tempo (la pagina ne mostra solo alcune)
    archivio = {p["id"]: p for p in leggi(DATA / "partite.json", {}).get("dati", [])}
    loghi = {s["squadra"]: s["logo"] for s in squadre}
    for p in nuove:
        p["logo_casa"] = loghi.get(p["casa"])
        p["logo_ospite"] = loghi.get(p["ospite"])
        archivio[p["id"]] = p

    salva("classifiche.json", gironi)
    salva("partite.json", sorted(archivio.values(), key=lambda p: (p["data"], p["ora"] or "")))
    print(f"OK: {totale} squadre, {len(nuove)} partite in pagina, {len(archivio)} in archivio")


if __name__ == "__main__":
    main()
