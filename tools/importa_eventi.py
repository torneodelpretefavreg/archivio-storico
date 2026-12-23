"""Importa le foto degli eventi da Google Drive (file condivisi con "chiunque abbia il link").

Legge eventi/da-importare.json, scarica ogni foto, la riduce per il web (1600 px e miniatura
da 400 px, senza dati EXIF), aggiorna dati/eventi.json e infine cancella la lista.
"""
import io, json, os, sys
import requests
from PIL import Image, ImageOps

LISTA = "eventi/da-importare.json"
DATI = "dati/eventi.json"


def scarica(drive_id):
    r = requests.get("https://drive.usercontent.google.com/download",
                     params={"id": drive_id, "export": "download", "confirm": "t"}, timeout=300)
    r.raise_for_status()
    if not r.headers.get("content-type", "").startswith("image/"):
        raise SystemExit(f"Il file {drive_id} non si scarica: controlla che la cartella sia condivisa con 'chiunque abbia il link'.")
    return r.content


def main():
    if not os.path.exists(LISTA):
        print("niente da importare"); return
    todo = json.load(open(LISTA, encoding="utf-8"))
    data = json.load(open(DATI, encoding="utf-8")) if os.path.exists(DATI) else {"categorie": [], "foto": []}
    cats = {c["k"]: c for c in data["categorie"]}
    for c in todo.get("categorie", []):
        cats[c["k"]] = {**cats.get(c["k"], {}), **c}
    foto = [f for f in data["foto"]]
    os.makedirs("eventi/foto", exist_ok=True); os.makedirs("eventi/mini", exist_ok=True)
    for item in todo.get("foto", []):
        im = ImageOps.exif_transpose(Image.open(io.BytesIO(scarica(item["drive"])))).convert("RGB")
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
