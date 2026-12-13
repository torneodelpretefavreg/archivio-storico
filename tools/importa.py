#!/usr/bin/env python3
"""Copia nell'archivio storico della Pro Loco tutto il materiale dei due siti che chiudono.

- Archivio Foto Storiche di Fabbrico (archiviofotofabbrico-ismos.it, Joomla + Phoca Gallery):
  tutte le foto di tutte le categorie, con titolo e didascalia, in tre misure:
  originale (zip per categoria, nelle release), web 1280 px (foto/) e miniatura 400 px (mini/).
- Istituto Marani / L'Almanacco (istitutomarani-almanacco.it): testi, immagini e tutti i PDF (almanacco/).
- La Piazza, i 40 numeri arretrati dell'ISMOS (cartella Dropbox): PDF nelle release, copertine in piazza/.
- Una copia delle pagine HTML dei due siti (release "copia-siti").

Si può rilanciare: salta quello che ha già scaricato.
"""
import concurrent.futures as cf
import datetime as dt
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import time
import unicodedata
import urllib.parse
import zipfile

import requests
from bs4 import BeautifulSoup
from PIL import Image, ImageOps

Image.MAX_IMAGE_PIXELS = None
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
WORK = os.path.join(ROOT, "_lavoro")
FOTO = "https://archiviofotofabbrico-ismos.it"
ISMOS = "https://www.istitutomarani-almanacco.it"
DROPBOX = "https://www.dropbox.com/sh/0c6siiq8kjlg9mq/AAC2qVu_pBMx_e30-R7csHIXa?dl=1"

S = requests.Session()
S.headers["User-Agent"] = "Mozilla/5.0 (archivio Pro Loco Fabbrico)"


def log(*a):
    print(dt.datetime.now().strftime("%H:%M:%S"), *a, flush=True)


def get(url, binary=False, tries=5):
    for i in range(tries):
        try:
            r = S.get(url, timeout=120)
            if r.status_code == 404:
                return None
            r.raise_for_status()
            return r.content if binary else r.text
        except Exception as e:  # noqa
            if i == tries - 1:
                log("ERRORE", url, e)
                return None
            time.sleep(2 + i * 3)


def soup(url):
    t = get(url)
    return BeautifulSoup(t, "html.parser") if t else None


def quote_path(p):
    return urllib.parse.quote(urllib.parse.unquote(p), safe="/-_.~'()")


def slug(s):
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
    return re.sub(r"[^A-Za-z0-9]+", "-", s).strip("-").lower() or "file"


def ensure(p):
    os.makedirs(p, exist_ok=True)
    return p


def save_snapshot(name, html):
    with open(os.path.join(ensure(os.path.join(WORK, "copia-siti")), name), "w", encoding="utf-8") as f:
        f.write(html)


# ------------------------------------------------------------------ archivio fotografico
def catalogo_foto():
    base = "/index.php/archivio"
    home = get(FOTO + "/index.php")
    save_snapshot("archiviofoto-home.html", home or "")
    s0 = soup(FOTO + base)
    save_snapshot("archiviofoto-archivio.html", str(s0))
    labels, counts = {}, {}
    for a in s0.find_all("a"):
        h = a.get("href") or ""
        if h.startswith(base + "/") and not re.search(r"/\d+-", h) and "?" not in h:
            txt = a.get_text(" ", strip=True)
            m = re.match(r"(.+?)\s*\((\d+)\)$", txt)
            key = h[len(base) + 1:]
            if m:
                labels.setdefault(key, m.group(1)); counts[key] = int(m.group(2))
            elif txt:
                labels.setdefault(key, txt)
    cats = list(labels.keys())
    log("categorie:", len(cats), cats)
    foto, seen, cat_info = [], set(), []
    for c in cats:
        start, desc, n = 0, "", 0
        while True:
            sp = soup(FOTO + base + "/" + c + (f"?start={start}" if start else ""))
            if sp is None:
                break
            if start == 0:
                d = sp.select_one(".pg-category-view-desc, .pg-cv-desc, .category-desc")
                desc = d.get_text(" ", strip=True) if d else ""
                save_snapshot("archiviofoto-" + c.replace("/", "-") + ".html", str(sp))
            got = 0
            for img in sp.find_all("img"):
                src = img.get("src") or ""
                if "/thumbs/phoca_thumb_" not in src:
                    continue
                a = img.find_parent("a")
                href = a.get("href") if a else ""
                got += 1
                if href in seen:
                    continue
                seen.add(href)
                m = re.search(r"/(\d+)-[^/]*$", href)
                fid = int(m.group(1)) if m else len(seen) + 100000
                foto.append({"id": fid, "c": c, "t": (img.get("alt") or "").strip(), "href": href, "thumb": src})
                n += 1
            if not got:
                break
            start += got
        cat_info.append({"k": c, "nome": labels[c], "padre": c.split("/")[0] if "/" in c else "", "n": n, "desc": desc, "dichiarate": counts.get(c)})
        log(f"  {c}: {n} foto (dichiarate {counts.get(c)})")
    return cat_info, foto


def didascalia(f):
    sp = soup(FOTO + f["href"])
    if sp is None:
        return
    main = sp.find("main") or sp.body
    for x in main.select("svg, script, style, .ph-image-navigation, .ph-left, .ph-right, nav"):
        x.decompose()
    txt = re.sub(r"\s+", " ", main.get_text(" ", strip=True)).strip()
    txt = re.sub(r"\b(Precedente|Prossimo)\b", "", txt).strip(" |-")
    if txt and txt.lower() != f["t"].lower():
        f["d"] = txt
    big = next((i.get("src") for i in main.find_all("img") if "phoca_thumb_l_" in (i.get("src") or "")), None)
    if big:
        f["large"] = big


def scarica_foto(f):
    rel = f["thumb"].replace("/thumbs/phoca_thumb_m_", "/").replace("/thumbs/phoca_thumb_s_", "/")
    nome = urllib.parse.unquote(rel.rsplit("/", 1)[-1])
    cartella = ensure(os.path.join(WORK, "originali", f["c"]))
    dest = os.path.join(cartella, f"{f['id']}-{nome}")
    f["o"] = nome
    if not (os.path.exists(dest) and os.path.getsize(dest) > 0):
        data = get(FOTO + quote_path(rel), binary=True)
        if not data:  # originale mancante: tengo la versione grande della galleria
            alt = f.get("large") or f["thumb"].replace("phoca_thumb_m_", "phoca_thumb_l_")
            data = get(FOTO + quote_path(alt), binary=True)
            f["solo_anteprima"] = True
        if not data:
            f["errore"] = "non scaricabile"
            return f
        with open(dest, "wb") as out:
            out.write(data)
    f["kb"] = round(os.path.getsize(dest) / 1024)
    f["_file"] = dest
    return f


def riduci(args):
    src, web, mini = args
    try:
        with Image.open(src) as im:
            im = ImageOps.exif_transpose(im)
            if im.mode not in ("RGB", "L"):
                im = im.convert("RGB")
            w, h = im.size
            if not os.path.exists(web):
                a = im.copy(); a.thumbnail((1280, 1280), Image.LANCZOS)
                a.save(web, "JPEG", quality=76, optimize=True, progressive=True)
            if not os.path.exists(mini):
                b = im.copy(); b.thumbnail((400, 400), Image.LANCZOS)
                b.save(mini, "JPEG", quality=68, optimize=True, progressive=True)
            return (w, h, None)
    except Exception as e:  # noqa
        return (0, 0, str(e))


def archivio_foto():
    cat_info, foto = catalogo_foto()
    log("foto nel catalogo:", len(foto))
    with cf.ThreadPoolExecutor(8) as ex:
        for i, _ in enumerate(ex.map(didascalia, foto)):
            if i % 250 == 0:
                log("  didascalie", i)
    with cf.ThreadPoolExecutor(8) as ex:
        for i, _ in enumerate(ex.map(scarica_foto, foto)):
            if i % 200 == 0:
                log("  originali", i)
    ensure(os.path.join(ROOT, "foto")); ensure(os.path.join(ROOT, "mini"))
    jobs = [(f["_file"], os.path.join(ROOT, "foto", f"{f['id']}.jpg"), os.path.join(ROOT, "mini", f"{f['id']}.jpg")) for f in foto if f.get("_file")]
    with cf.ProcessPoolExecutor(os.cpu_count() or 2) as ex:
        res = list(ex.map(riduci, jobs, chunksize=8))
    byfile = {j[0]: r for j, r in zip(jobs, res)}
    for f in foto:
        r = byfile.get(f.get("_file"))
        if r:
            f["w"], f["h"] = r[0], r[1]
            if r[2]:
                f["errore"] = r[2]
    # zip degli originali, uno per categoria principale (massimo 1,9 GB per file)
    zipdir = ensure(os.path.join(WORK, "release-foto"))
    for c in sorted({f["c"].split("/")[0] for f in foto}):
        items = [f for f in foto if f["c"].split("/")[0] == c and f.get("_file")]
        part, size, z = 1, 0, None
        def nuovo(p):
            return zipfile.ZipFile(os.path.join(zipdir, f"foto-originali-{c}" + (f"-parte{p}" if p > 1 else "") + ".zip"), "w", zipfile.ZIP_STORED)
        z = nuovo(part)
        for f in items:
            sz = os.path.getsize(f["_file"])
            if size + sz > 1_900_000_000:
                z.close(); part += 1; size = 0; z = nuovo(part)
            z.write(f["_file"], arcname=os.path.join(f["c"], os.path.basename(f["_file"])))
            size += sz
            f["zip"] = os.path.basename(z.filename)
        z.close()
    out = []
    for f in foto:
        out.append({k: f[k] for k in ("id", "c", "t", "d", "o", "w", "h", "kb", "zip", "solo_anteprima", "errore") if f.get(k) not in (None, "")})
    out.sort(key=lambda x: (x["c"], x["id"]))
    return {"categorie": cat_info, "foto": out}


# ------------------------------------------------------------------ Istituto Marani e L'Almanacco
def istituto():
    dest = ensure(os.path.join(ROOT, "almanacco"))
    img = ensure(os.path.join(ROOT, "ismos"))
    pagine, pdf, immagini = {}, [], set()
    for p in ["index.htm", "page_2.html", "contatti_4.html", "site_map.html"]:
        html = get(f"{ISMOS}/{p}")
        if not html:
            continue
        save_snapshot("istitutomarani-" + p.replace(".htm", "").replace(".html", "") + ".html", html)
        sp = BeautifulSoup(html, "html.parser")
        pagine[p] = re.sub(r"\n\s*\n+", "\n\n", sp.get_text("\n", strip=True))
        for a in sp.find_all("a"):
            h = a.get("href") or ""
            if h.lower().endswith(".pdf"):
                url = urllib.parse.urljoin(f"{ISMOS}/{p}", h)
                if url not in [x["url"] for x in pdf]:
                    pdf.append({"titolo": re.sub(r"\s+", " ", a.get_text(" ", strip=True)), "url": url})
        for i in sp.find_all("img"):
            s = i.get("src") or ""
            if s and "/base/" not in s and "/navig/" not in s:
                immagini.add(urllib.parse.urljoin(f"{ISMOS}/{p}", s))
    for x in pdf:
        nome = urllib.parse.unquote(x["url"].rsplit("/", 1)[-1])
        path = os.path.join(dest, nome)
        if not os.path.exists(path):
            data = get(x["url"].replace("http://", "https://"), binary=True) or get(x["url"], binary=True)
            if data:
                open(path, "wb").write(data)
        if os.path.exists(path):
            x["file"] = "almanacco/" + nome
            x["mb"] = round(os.path.getsize(path) / 1048576, 1)
            copertina(path, os.path.join(dest, "copertine", os.path.splitext(nome)[0] + ".jpg"))
            x["copertina"] = "almanacco/copertine/" + os.path.splitext(nome)[0] + ".jpg"
        del x["url"]
    for u in sorted(immagini):
        nome = urllib.parse.unquote(u.rsplit("/", 1)[-1])
        data = get(u, binary=True)
        if data:
            open(os.path.join(img, nome), "wb").write(data)
    # immagini della home dell'archivio fotografico
    sp = BeautifulSoup(get(FOTO + "/index.php") or "", "html.parser")
    main = sp.find("main") or sp
    for i in main.find_all("img") + sp.select("img[src*=logo]"):
        s = i.get("src") or ""
        if s.startswith("/images/") and "phocagallery" not in s:
            data = get(FOTO + quote_path(s), binary=True)
            if data:
                open(os.path.join(img, "archivio-" + urllib.parse.unquote(s.rsplit("/", 1)[-1]).replace(" ", "-")), "wb").write(data)
    testo_archivio = re.sub(r"\n\s*\n+", "\n\n", main.get_text("\n", strip=True)) if main else ""
    return {"pagine": pagine, "pdf": pdf, "archivio_home": testo_archivio, "immagini": sorted(os.listdir(img))}


def copertina(pdf, jpg):
    if os.path.exists(jpg):
        return
    ensure(os.path.dirname(jpg))
    base = jpg[:-4]
    try:
        subprocess.run(["pdftoppm", "-f", "1", "-l", "1", "-r", "60", "-jpeg", "-jpegopt", "quality=72", "-singlefile", pdf, base], check=True, timeout=120)
    except Exception as e:  # noqa
        log("copertina non riuscita", pdf, e)


# ------------------------------------------------------------------ La Piazza, numeri arretrati
def la_piazza():
    dest = ensure(os.path.join(WORK, "release-piazza"))
    zipf = os.path.join(WORK, "la-piazza.zip")
    if not os.path.exists(zipf):
        r = S.get(DROPBOX, timeout=1800, stream=True, allow_redirects=True)
        r.raise_for_status()
        with open(zipf, "wb") as f:
            for chunk in r.iter_content(1 << 20):
                f.write(chunk)
    if not zipfile.is_zipfile(zipf):
        raise SystemExit("Dropbox non ha restituito uno zip: " + open(zipf, "rb").read(200).decode("latin1"))
    numeri = []
    with zipfile.ZipFile(zipf) as z:
        for info in z.infolist():
            if info.is_dir() or not info.filename.lower().endswith(".pdf"):
                continue
            base = os.path.basename(info.filename)
            m = re.match(r"\s*(\d+)", base)
            n = int(m.group(1)) if m else None
            nome = (f"La-Piazza-n{n:02d}.pdf" if n else slug(base[:-4]) + ".pdf")
            path = os.path.join(dest, nome)
            if not os.path.exists(path):
                with z.open(info) as src, open(path, "wb") as out:
                    out.write(src.read())
            copertina(path, os.path.join(ROOT, "piazza", nome[:-4] + ".jpg"))
            numeri.append({"n": n, "titolo": f"La Piazza n. {n}" if n else base[:-4], "originale": base, "file": nome,
                           "mb": round(os.path.getsize(path) / 1048576, 1), "copertina": "piazza/" + nome[:-4] + ".jpg"})
    numeri.sort(key=lambda x: (x["n"] is None, x["n"] or 0, x["file"]))
    return numeri


def main():
    ensure(WORK); ensure(os.path.join(ROOT, "dati"))
    cosa = sys.argv[1:] or ["istituto", "piazza", "foto"]
    if "istituto" in cosa:
        log("== Istituto Marani / L'Almanacco")
        json.dump(istituto(), open(os.path.join(ROOT, "dati", "istituto.json"), "w"), ensure_ascii=False, indent=1)
    if "piazza" in cosa:
        log("== La Piazza, numeri arretrati")
        json.dump(la_piazza(), open(os.path.join(ROOT, "dati", "la-piazza.json"), "w"), ensure_ascii=False, indent=1)
    if "foto" in cosa:
        log("== Archivio fotografico")
        cat = archivio_foto()
        cat["generato"] = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
        json.dump(cat, open(os.path.join(ROOT, "dati", "foto.json"), "w"), ensure_ascii=False, separators=(",", ":"))
        tot = len(cat["foto"]); err = sum(1 for f in cat["foto"] if f.get("errore")); prev = sum(1 for f in cat["foto"] if f.get("solo_anteprima"))
        log(f"FOTO: {tot} nel catalogo, {err} con errori, {prev} senza originale (tenuta l'anteprima grande)")
    # copia delle pagine dei siti
    zipfile_path = os.path.join(WORK, "release-siti", "copia-pagine-dei-siti.zip")
    ensure(os.path.dirname(zipfile_path))
    with zipfile.ZipFile(zipfile_path, "w", zipfile.ZIP_DEFLATED) as z:
        for n in sorted(os.listdir(os.path.join(WORK, "copia-siti"))):
            z.write(os.path.join(WORK, "copia-siti", n), arcname=n)
    log("fatto")


if __name__ == "__main__":
    main()
