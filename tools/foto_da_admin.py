"""Importa le foto degli eventi caricate dall'area riservata del sito Pro Loco.

L'area riservata salva le foto (già ridotte) nel database Firebase del sito e l'elenco
in sito_contenuti/eventi → foto_nuove. Qui le si legge (lettura pubblica), si salvano in
eventi/foto e eventi/mini e si aggiorna dati/eventi.json. L'area riservata poi le toglie
dal database da sola quando le vede pubblicate (campo "media").
"""
import base64, io, json, os, re, unicodedata
import requests
from PIL import Image, ImageOps

DOCS = "https://firestore.googleapis.com/v1/projects/proloco-fabbrico/databases/(default)/documents/"
DATI = "dati/eventi.json"


def dec(v):
    if "stringValue" in v: return v["stringValue"]
    if "booleanValue" in v: return v["booleanValue"]
    if "integerValue" in v: return int(v["integerValue"])
    if "arrayValue" in v: return [dec(x) for x in v["arrayValue"].get("values", [])]
    if "mapValue" in v: return {k: dec(x) for k, x in v["mapValue"].get("fields", {}).items()}
    return None


def slug(s):
    s = unicodedata.normalize("NFD", s.lower())
    s = "".join(c for c in s if unicodedata.category(c) != "Mn")
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-") or "evento"


def main():
    r = requests.get(DOCS + "sito_contenuti/eventi", timeout=60)
    if r.status_code != 200:
        print("documento eventi non leggibile:", r.status_code); return
    nuove = dec({"arrayValue": r.json().get("fields", {}).get("foto_nuove", {}).get("arrayValue", {})}) or []
    data = json.load(open(DATI, encoding="utf-8"))
    cats = {c["k"]: c for c in data["categorie"]}
    fatte = {f.get("media") for f in data["foto"] if f.get("media")}
    os.makedirs("eventi/foto", exist_ok=True); os.makedirs("eventi/mini", exist_ok=True)
    n = 0
    for it in nuove:
        mid = str(it.get("media", "")).replace("media:", "")
        if not mid or mid in fatte:
            continue
        m = requests.get(DOCS + "sito_media/" + mid, timeout=60)
        if m.status_code != 200:
            print("foto non trovata nel database:", mid); continue
        uri = m.json().get("fields", {}).get("data", {}).get("stringValue", "")
        if "," not in uri:
            continue
        im = ImageOps.exif_transpose(Image.open(io.BytesIO(base64.b64decode(uri.split(",", 1)[1])))).convert("RGB")
        k = it.get("album") or ""
        if k not in cats:
            evento, anno = (it.get("evento") or "Evento").strip(), (it.get("anno") or "").strip()
            padre = slug(evento)
            k = padre + "/" + (anno or "foto")
            cats.setdefault(padre, {"k": padre, "nome": evento, "padre": "", "desc": ""})
            cats.setdefault(k, {"k": k, "nome": anno or "Foto", "padre": padre, "data": anno, "desc": ""})
        base = k.replace("/", "-")[:40]
        num = 1
        while any(f["id"] == f"{base}-{num:02d}" for f in data["foto"]):
            num += 1
        fid = f"{base}-{num:02d}"
        w, h = im.size
        s = min(1, 1600 / max(w, h)); big = im.resize((round(w * s), round(h * s)), Image.LANCZOS)
        t = 400 / max(w, h); mini = im.resize((round(w * t), round(h * t)), Image.LANCZOS)
        big.save(f"eventi/foto/{fid}.jpg", quality=84, optimize=True, progressive=True)
        mini.save(f"eventi/mini/{fid}.jpg", quality=78, optimize=True, progressive=True)
        top = cats.get(cats[k].get("padre"), {}).get("nome", "")
        data["foto"].append({"id": fid, "t": (it.get("didascalia") or "").strip() or f"{top} {cats[k]['nome']}".strip(), "c": k,
                             "w": big.width, "h": big.height, "media": mid})
        fatte.add(mid); n += 1
        print("importata", fid)
    if not n:
        print("niente di nuovo"); return
    for c in cats.values():
        c["n"] = sum(1 for f in data["foto"] if f["c"] == c["k"] or f["c"].startswith(c["k"] + "/"))
    data["categorie"] = list(cats.values())
    json.dump(data, open(DATI, "w", encoding="utf-8"), ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
