"""Alertes marchés publics : récupère les consultations en cours sur marchespublics.gov.ma,
garde celles d'un métier et d'une ville, et prépare le message WhatsApp du jour.

Usage :
    python alertes.py            # vraie collecte (GitHub Actions, chaque matin)
    python alertes.py --demo     # données d'exemple, sans réseau

Accès poli : quelques pages par jour, une pause entre chaque page, un User-Agent qui dit qui on est.
On ne garde que des informations publiques (avis d'appels d'offres), aucune donnée personnelle.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
import unicodedata
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qs, urljoin, urlparse

ROOT = Path(__file__).parent
DATA = ROOT / "data"
CFG = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
BASE = "https://www.marchespublics.gov.ma/"
LIST_URL = BASE + "index.php?page=entreprise.EntrepriseAdvancedSearch&AllCons"
UA = "alertes-marches/1.0 (veille quotidienne des avis publics; https://github.com/djoe555/alertes-marches)"
MAROC = timezone(timedelta(hours=1))
GARDER_JOURS = 60

DATE_RE = re.compile(r"(\d{2}/\d{2}/\d{4})(?:\s+(\d{2}:\d{2}))?")
LABELS = {
    "reference": ["Référence", "Reference", "Réf"],
    "objet": ["Objet"],
    "acheteur": ["Acheteur public", "Acheteur", "Organisme", "Entité publique"],
    "lieu": ["Lieu d'exécution", "Lieu d'execution", "Lieu"],
    "categorie": ["Catégorie", "Categorie"],
    "procedure": ["Procédure", "Procedure", "Type de procédure"],
}
ALL_LABELS = sorted({l for ls in LABELS.values() for l in ls}, key=len, reverse=True)


def log(*a):
    print(*a, file=sys.stderr, flush=True)


def clean(s: str) -> str:
    return re.sub(r"\s+", " ", s or "").strip(" :- \n\t")


# ---------------------------------------------------------------- lecture d'une page de résultats

def labelled(text: str, names: list[str]) -> str:
    """Valeur qui suit « Libellé : » dans le texte d'une ligne, jusqu'au libellé suivant."""
    stop = "|".join(re.escape(l) for l in ALL_LABELS)
    for name in names:
        m = re.search(rf"{re.escape(name)}\s*:\s*(.+?)(?=(?:{stop})\s*:|$)", text, flags=re.S | re.I)
        if m:
            return clean(m.group(1))
    return ""


def parse_results(html: str) -> list[dict]:
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(html, "html.parser")
    out, seen = [], set()
    for a in soup.find_all("a", href=re.compile(r"EntrepriseDetailsConsultation", re.I)):
        href = urljoin(BASE, a["href"])
        q = parse_qs(urlparse(href).query)
        ref_id = (q.get("refConsultation") or q.get("id") or [""])[0]
        org = (q.get("orgAcronyme") or [""])[0]
        key = f"{org}:{ref_id}"
        if not ref_id or key in seen:
            continue
        seen.add(key)
        row = a.find_parent("tr") or a.find_parent("div") or a
        text = row.get_text(" ", strip=True)
        cells = [clean(td.get_text(" ", strip=True)) for td in row.find_all("td")] if row.name == "tr" else []
        parts = cells or [text]
        item = {k: next((val for c in parts if (val := labelled(c, v))), "") for k, v in LABELS.items()}
        dates = DATE_RE.findall(text)
        if dates:  # la date limite est la plus tardive de la ligne
            def as_dt(d):
                return datetime.strptime(d[0] + " " + (d[1] or "00:00"), "%d/%m/%Y %H:%M")
            last = max(dates, key=as_dt)
            item["date_limite"] = last[0] + (" " + last[1] if last[1] else "")
        else:
            item["date_limite"] = ""
        if not item["objet"]:  # repli : la cellule la plus longue est presque toujours l'objet
            item["objet"] = max(cells, key=len)[:400] if cells else clean(text)[:400]
        item.update(id=key, ref_id=ref_id, org=org, url=href, texte=clean(text)[:1500])
        out.append(item)
    return out


# ---------------------------------------------------------------- collecte (site PRADO : pagination par formulaire)

def form_fields(soup) -> dict:
    form = soup.find("form")
    data = {}
    if not form:
        return data
    for inp in form.find_all("input"):
        name = inp.get("name")
        if not name or inp.get("type") in ("submit", "button", "image", "file"):
            continue
        if inp.get("type") in ("checkbox", "radio") and not inp.has_attr("checked"):
            continue
        data[name] = inp.get("value", "")
    for sel in form.find_all("select"):
        name = sel.get("name")
        if not name:
            continue
        opt = sel.find("option", selected=True) or sel.find("option")
        data[name] = opt.get("value", opt.get_text()) if opt else ""
    return data


def postback(session, soup, target: str, extra: dict | None = None) -> str:
    data = form_fields(soup)
    data.update(extra or {})
    data["PRADO_POSTBACK_TARGET"] = target
    data["PRADO_POSTBACK_PARAMETER"] = ""
    data["__EVENTTARGET"] = target
    action = urljoin(LIST_URL, (soup.find("form") or {}).get("action") or LIST_URL)
    r = session.post(action, data=data, timeout=60)
    r.raise_for_status()
    return r.text


def page_size_select(soup):
    for sel in soup.find_all("select"):
        name = sel.get("name") or ""
        if re.search(r"page.?size|nombreresultat|nbresult", name, re.I):
            return sel
    return None


def next_target(soup) -> str | None:
    """Nom PRADO du lien « page suivante », s'il existe."""
    for el in soup.find_all(["a", "input"]):
        ident = el.get("id") or el.get("name") or ""
        label = (el.get_text(" ", strip=True) or el.get("value") or el.get("title") or "").lower()
        if re.search(r"pager", ident, re.I) and (re.search(r"next|suivant", ident + " " + label, re.I) or label in (">", "»", "›")):
            if el.has_attr("disabled") or "disabled" in (el.get("class") or []):
                return None
            return el.get("name") or ident.replace("_", "$")
    return None


def fetch_real() -> tuple[list[dict], dict]:
    import requests
    from bs4 import BeautifulSoup
    s = requests.Session()
    s.headers.update({"User-Agent": UA, "Accept-Language": "fr-FR,fr;q=0.9"})
    pause = CFG.get("pause_secondes", 4)
    info = {"pages": 0, "taille_page": None}

    r = s.get(LIST_URL, timeout=60)
    r.raise_for_status()
    html = r.text
    (DATA / "debug").mkdir(parents=True, exist_ok=True)
    (DATA / "debug" / "page1.html").write_text(html, encoding="utf-8")
    soup = BeautifulSoup(html, "html.parser")

    sel = page_size_select(soup)
    if sel:  # demander le plus grand nombre de résultats par page : moins de pages à lire
        vals = [o.get("value") for o in sel.find_all("option") if (o.get("value") or "").isdigit()]
        if vals:
            biggest = max(vals, key=int)
            time.sleep(pause)
            try:
                html = postback(s, soup, sel["name"], {sel["name"]: biggest})
                soup = BeautifulSoup(html, "html.parser")
                info["taille_page"] = int(biggest)
            except Exception as e:  # on garde la première page telle quelle
                log("Taille de page non modifiée :", e)

    items = parse_results(html)
    info["pages"] = 1
    log(f"page 1 : {len(items)} consultations")
    while info["pages"] < CFG.get("pages_max", 10):
        tgt = next_target(soup)
        if not tgt:
            break
        time.sleep(pause)
        try:
            html = postback(s, soup, tgt)
        except Exception as e:
            log("Arrêt de la pagination :", e)
            break
        soup = BeautifulSoup(html, "html.parser")
        new = [i for i in parse_results(html) if i["id"] not in {x["id"] for x in items}]
        info["pages"] += 1
        log(f"page {info['pages']} : {len(new)} nouvelles consultations")
        if not new:
            break
        items += new
    return items, info


def fetch_demo() -> tuple[list[dict], dict]:
    today = datetime.now(MAROC)
    exemples = [
        ("Travaux de réhabilitation de l'école primaire Al Massira", "Direction provinciale de l'Éducation nationale de Meknès", "Meknès", 21),
        ("Travaux d'aménagement de la voirie du quartier Marjane", "Commune de Meknès", "Meknès", 15),
        ("Fourniture de matériel informatique", "Université Moulay Ismail", "Meknès", 18),
        ("Travaux d'étanchéité et de peinture du centre de santé", "Délégation de la Santé d'El Hajeb", "El Hajeb", 12),
        ("Travaux de construction d'un foyer féminin", "Province d'Ifrane", "Ifrane", 25),
        ("Travaux d'assainissement liquide", "Commune de Tanger", "Tanger", 20),
        ("Prestations de gardiennage", "Commune de Meknès", "Meknès", 14),
    ]
    out = []
    for i, (objet, acheteur, lieu, j) in enumerate(exemples):
        lim = (today + timedelta(days=j)).strftime("%d/%m/%Y") + " 10:00"
        ref = f"{i+1:02d}/2026/DEMO"
        out.append({"id": f"demo:{i}", "ref_id": str(i), "org": "demo", "reference": ref, "objet": objet,
                    "acheteur": acheteur, "lieu": lieu, "categorie": "Travaux" if "Travaux" in objet else "Fournitures",
                    "procedure": "Appel d'offres ouvert", "date_limite": lim, "url": BASE,
                    "texte": f"{ref} {objet} {acheteur} {lieu}"})
    return out, {"pages": 0, "taille_page": None}


# ---------------------------------------------------------------- tri, mémoire et message

def fold(s: str) -> str:
    s = (s or "").lower()
    return "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))


def matches(item: dict) -> tuple[bool, list[str]]:
    blob_obj = fold(" ".join([item.get("objet", ""), item.get("categorie", ""), item.get("texte", "")]))
    blob_lieu = fold(" ".join([item.get("lieu", ""), item.get("acheteur", ""), item.get("texte", "")]))
    m = [w for w in CFG["mots_metier"] if fold(w) in blob_obj]
    v = [w for w in CFG["mots_ville"] if fold(w) in blob_lieu]
    mots = sorted({fold(w) for w in m})
    return bool(m and v), mots[:4]


def days_left(date_limite: str, now: datetime) -> int | None:
    m = DATE_RE.search(date_limite or "")
    if not m:
        return None
    d = datetime.strptime(m.group(1), "%d/%m/%Y").replace(tzinfo=MAROC)
    return (d.date() - now.date()).days


def message(new: list[dict], now: datetime) -> str:
    ville, metier = CFG["ville"], CFG["metier"]
    if not new:
        return f"Salam 👋\nMa kayn ta chi marché jdid dyal {metier} f {ville} lyoum.\nGhda n3awdo nchoufou."
    lines = [f"Salam 👋 {len(new)} marché{'s' if len(new) > 1 else ''} jdid{'a' if len(new) > 1 else ''} dyal {metier} f {ville} lyoum ({now:%d/%m}) :", ""]
    for i, it in enumerate(new, 1):
        dl = days_left(it["date_limite"], now)
        reste = f" (b9at {dl} jours)" if dl is not None and dl >= 0 else ""
        lines += [f"{i}) {it['objet'][:180]}",
                  f"   🏛 {it['acheteur'] or '—'}" + (f" · 📍 {it['lieu']}" if it.get("lieu") else ""),
                  f"   ⏰ Date limite : {it['date_limite'] or 'voir le dossier'}{reste}",
                  f"   🔗 {it['url']}", ""]
    lines.append("Bghiti chi wa7ed fihom ? Jawbni hna.")
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--demo", action="store_true")
    args = ap.parse_args()
    DATA.mkdir(exist_ok=True)
    now = datetime.now(MAROC)

    try:
        items, info = fetch_demo() if args.demo else fetch_real()
        erreur = None
    except Exception as e:
        log("Collecte impossible :", repr(e))
        items, info, erreur = [], {"pages": 0, "taille_page": None}, f"{type(e).__name__}: {e}"[:300]

    store_p = DATA / "alertes.json"
    store = json.loads(store_p.read_text(encoding="utf-8")) if store_p.exists() else {}
    known = {a["id"]: a for a in store.get("alertes", [])}
    if store.get("demo") and not args.demo:
        known = {}  # première vraie collecte : on oublie les exemples

    new = []
    for it in items:
        ok, mots = matches(it)
        if not ok:
            continue
        it["mots"] = mots
        if it["id"] in known:
            known[it["id"]].update({k: v for k, v in it.items() if v})
        else:
            it["vu_le"] = now.isoformat(timespec="seconds")
            known[it["id"]] = it
            new.append(it)

    limit = (now - timedelta(days=GARDER_JOURS)).isoformat()
    alertes = sorted((a for a in known.values() if a.get("vu_le", "") >= limit), key=lambda a: a["vu_le"], reverse=True)
    msg = message(new, now)
    payload = {
        "genere_le": now.isoformat(timespec="seconds"), "demo": args.demo, "metier": CFG["metier"], "ville": CFG["ville"],
        "consultations_lues": len(items), "pages_lues": info["pages"], "nouvelles": [a["id"] for a in new],
        "erreur": erreur, "message": msg, "alertes": alertes,
    }
    store_p.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    (DATA / "message.txt").write_text(msg + "\n", encoding="utf-8")
    log(f"{len(items)} consultations lues, {len(new)} nouvelles alertes {CFG['metier']} / {CFG['ville']}")


if __name__ == "__main__":
    main()
