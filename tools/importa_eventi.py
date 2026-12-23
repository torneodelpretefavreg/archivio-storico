"""Importa le foto degli eventi da Google Drive (file condivisi con "chiunque abbia il link").

Legge eventi/da-importare.json, scarica ogni foto, la riduce per il web (1600 px e miniatura
da 400 px, senza dati EXIF), aggiorna dati/eventi.json e infine cancella la lista.
"""
import io, json, os, re, sys
import requests
from PIL import Image, ImageOps

LISTE = ["eventi/da-importare.json", "eventi/da-importare-album.json"]
DATI = "dati/eventi.json"


def scarica(drive_id):
    r = requests.get("https://drive.usercontent.google.com/download",
                     params={"id": drive_id, "export": "download", "confirm": "t"}, timeout=300)
    r.raise_for_status()
    if not r.headers.get("content-type", "").startswith("image/"):
        raise SystemExit(f"Il file {drive_id} non si scarica: controlla che la cartella sia condivisa con 'chiunque abbia il link'.")
    return r.content


ALBUM_RE = re.compile(r'\["(https://lh3\.googleusercontent\.com/pw/[A-Za-z0-9_\-]+)",(\d+),(\d+)')


def foto_album(link):
    """Le foto di un album condiviso di Google Foto (indirizzo letto dal workflow, non salvato qui)."""
    r = requests.get(link, timeout=120, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36", "Accept-Language": "it-IT,it;q=0.9"})
    html = r.text
    urls = list(dict.fromkeys(m.group(1) for m in ALBUM_RE.finditer(html) if int(m.group(2)) > 1000))
    print("album:", r.status_code, len(html), "caratteri,", len(urls), "foto;", [u.split("/pw/")[1][:16] for u in urls[:3]], "host:", r.url.split("/")[2])
    return urls


def scarica_url(url):
    r = requests.get(url, timeout=300); r.raise_for_status(); return r.content


def main():
    for lista in LISTE:
        if os.path.exists(lista):
            importa(lista)


def importa(LISTA):
    todo = json.load(open(LISTA, encoding="utf-8"))
    album = os.environ.get("ALBUM", "").strip()
    urls = foto_album(album) if album and any("match" in f for f in todo.get("foto", [])) else []
    data = json.load(open(DATI, encoding="utf-8")) if os.path.exists(DATI) else {"categorie": [], "foto": []}
    cats = {c["k"]: c for c in data["categorie"]}
    for c in todo.get("categorie", []):
        cats[c["k"]] = {**cats.get(c["k"], {}), **c}
    foto = [f for f in data["foto"]]
    os.makedirs("eventi/foto", exist_ok=True); os.makedirs("eventi/mini", exist_ok=True)
    for item in todo.get("foto", []):
        if "drive" in item:
            raw = scarica(item["drive"])
        else:
            hit = [u for u in urls if u.split("/pw/")[1].startswith(item["match"])]
            if not hit:
                raise SystemExit(f"Foto {item['id']} non trovata nell'album: lancia il workflow indicando il link dell'album.")
            raw = scarica_url(hit[0] + "=d")
        im = ImageOps.exif_transpose(Image.open(io.BytesIO(raw))).convert("RGB")
        w, h = im.size
        s = 1600 / max(w, h); big = im.resize((round(w * s), round(h * s)), Image.LANCZOS)
        m = 400 / max(w, h); mini = im.resize((round(w * m), round(h * m)), Image.LANCZOS)
        big.save(f"eventi/foto/{item['id']}.jpg", quality=84, optimize=True, progressive=True)
        mini.save(f"eventi/mini/{item['id']}.jpg", quality=78, optimize=True, progressive=True)
        rec = {"id": item["id"], "t": item["t"], "c": item["c"], "w": big.width, "h": big.height}
        foto = [f for f in foto if f["id"] != item["id"]]
        pos = next((i + 1 for i, f in enumerate(foto) if f["id"] == item.get("dopo")), len(foto))
        foto.insert(pos, rec)
        print("importata", item["id"], rec["t"])
    for c in cats.values():
        c["n"] = sum(1 for f in foto if f["c"] == c["k"] or f["c"].startswith(c["k"] + "/"))
    data.update({"categorie": list(cats.values()), "foto": foto})
    json.dump(data, open(DATI, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    os.remove(LISTA)


if __name__ == "__main__":
    sys.exit(main())
