"""Alertes marchés publics — moteur de collecte et d'alertes.

Récupère toutes les consultations en cours sur marchespublics.gov.ma (quand l'accès est autorisé),
les enrichit (ville, catégorie, montant, jours restants), les publie pour le site, et prépare pour
chaque profil d'alerte (profils.json) le message WhatsApp du jour : nouvelles offres + rappels de date limite.

Usage :
    python alertes.py           # collecte réelle si config.json › source.actif vaut true, sinon exemples
    python alertes.py --demo    # exemples réalistes, sans réseau

Accès poli : pages lues lentement, pause entre deux pages, User-Agent explicite.
Uniquement des avis publics ; aucune donnée personnelle.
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
    "estimation": ["Estimation", "Montant estimatif", "Estimation (en Dhs TTC)"],
    "caution": ["Caution provisoire", "Caution"],
    "publie": ["Date de publication", "Publié le", "Mise en ligne"],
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


MOIS = {"jan": 1, "janv": 1, "feb": 2, "fev": 2, "fév": 2, "mar": 3, "mars": 3, "apr": 4, "avr": 4, "may": 5, "mai": 5, "jun": 6, "juin": 6,
        "jul": 7, "juil": 7, "aug": 8, "aou": 8, "aoû": 8, "sep": 9, "sept": 9, "oct": 10, "nov": 11, "dec": 12, "déc": 12}
CARD_LABELS = ["Référence", "Objet", "Détail", "Estimation TTC (en DH)", "Caution provisoire (en DH)", "Acheteur public",
               "Date limite de remise des plis", "Lieu d'exécution", "Date de publication", "Catégorie"]


def parse_cards(soup) -> list[dict]:
    """Mise en page actuelle du portail : une carte « tender_item » par consultation."""
    out, seen = [], set()
    for item in soup.select("div.tender_item"):
        box = item.find_parent("div", onclick=True) or item
        m = re.search(r"refConsultation=(\d+)&(?:amp;)?orgAcronyme=([\w-]+)", str(box.get("onclick") or "") + str(box))
        if not m:
            continue
        ref_id, org = m.group(1), m.group(2)
        key = f"{org}:{ref_id}"
        if key in seen:
            continue
        seen.add(key)
        text = clean(box.get_text(" "))
        pat = "|".join(re.escape(l) for l in CARD_LABELS)
        champs = {}
        for mm in re.finditer(rf"({pat})\s*:?\s*(.*?)(?=(?<!\S)(?:{pat})(?!\w)|$)", text):
            champs.setdefault(mm.group(1), clean(mm.group(2).replace("...", " ")))
        proc = box.select_one(".verticalText [title]")
        dl = ""
        d = re.search(r"(\d{1,2})\s+([A-Za-zéûÉ]{3,5})\.?\s+(\d{4})\s+(\d{1,2}:\d{2})", champs.get("Date limite de remise des plis", ""))
        if d and MOIS.get(d.group(2).lower()):
            dl = f"{int(d.group(1)):02d}/{MOIS[d.group(2).lower()]:02d}/{d.group(3)} {d.group(4)}"
        lieu = champs.get("Lieu d'exécution", "")
        t = lieu.split()
        for k in range(1, len(t)):  # le portail répète le lieu : version courte puis liste complète
            if " ".join(t[k:]).replace(",", "").startswith(" ".join(t[:k]).replace(",", "")):
                lieu = " ".join(t[k:]); break
        lieu = lieu[:200]
        out.append({
            "reference": champs.get("Référence", ""), "objet": champs.get("Objet", "")[:400],
            "acheteur": champs.get("Acheteur public", ""), "lieu": lieu, "categorie": champs.get("Catégorie", ""),
            "procedure": proc.get("title", "").strip() if proc else "",
            "estimation": champs.get("Estimation TTC (en DH)", ""), "caution": champs.get("Caution provisoire (en DH)", ""),
            "publie": champs.get("Date de publication", ""), "date_limite": dl,
            "id": key, "ref_id": ref_id, "org": org,
            "url": f"{BASE.rstrip('/')}/index.php?page=entreprise.EntrepriseDetailsConsultation&refConsultation={ref_id}&orgAcronyme={org}",
            "texte": text[:1500]})
    return out


def parse_results(html: str) -> list[dict]:
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(html, "html.parser")
    cartes = parse_cards(soup)
    if cartes:
        return cartes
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


def prado_name(soup, ident: str) -> str:
    """Convertit un id PRADO (ctl0_CONTENU_PAGE_x_y) en nom de contrôle (ctl0$CONTENU_PAGE$x$y)."""
    best = ""
    for inp in soup.find_all(["input", "select"], id=True, attrs={"name": True}):
        if "$" not in inp["name"]:
            continue
        pid, pname = inp["id"].rsplit("_", 1)[0], inp["name"].rsplit("$", 1)[0]
        if ident.startswith(pid + "_") and len(pid) > len(best.split("|")[0] if best else ""):
            best = pid + "|" + pname
    if best:
        pid, pname = best.split("|")
        return pname + "$" + ident[len(pid) + 1:].replace("_", "$")
    return ident.replace("_", "$")


def next_target(soup) -> str | None:
    """Nom PRADO du lien « page suivante », s'il existe."""
    for el in soup.find_all(["a", "input"]):
        ident = el.get("id") or el.get("name") or ""
        if not re.search(r"pager", ident, re.I):
            continue
        img = el.find("img") if el.name == "a" else None
        label = " ".join(filter(None, [el.get_text(" ", strip=True), el.get("value"), el.get("title"),
                                       img and img.get("alt"), img and img.get("title")])).lower()
        if re.search(r"next|suivant", ident + " " + label, re.I) or label.strip() in (">", "»", "›"):
            if el.has_attr("disabled") or "disabled" in (el.get("class") or []):
                return None
            return el.get("name") or prado_name(soup, ident)
    return None


def fetch_real() -> tuple[list[dict], dict]:
    import requests
    from bs4 import BeautifulSoup
    s = requests.Session()
    s.headers.update({"User-Agent": UA, "Accept-Language": "fr-FR,fr;q=0.9"})
    pause = CFG["source"].get("pause_secondes", 5)
    info = {"pages": 0, "taille_page": None}

    # on respecte robots.txt : si le portail interdit la page aux robots, on s'arrête
    from urllib.robotparser import RobotFileParser
    try:
        rb = s.get(urljoin(BASE, "robots.txt"), timeout=30)
        if rb.status_code == 200:
            rp = RobotFileParser()
            rp.parse(rb.text.splitlines())
            if not rp.can_fetch(UA, LIST_URL):
                raise RuntimeError("robots.txt du portail interdit cette page aux robots : collecte arrêtée")
    except RuntimeError:
        raise
    except Exception:
        pass
    r = s.get(LIST_URL, timeout=60)
    if r.status_code in (403, 429, 433):  # accès refusé : on n'insiste pas
        raise RuntimeError(f"Le portail refuse l'accès automatique (HTTP {r.status_code}) : collecte arrêtée")
    r.raise_for_status()
    html = r.text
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

    now = datetime.now(MAROC).replace(tzinfo=None)

    def toutes_closes(lot):  # la liste est triée par date limite décroissante
        dls = [datetime.strptime(i["date_limite"], "%d/%m/%Y %H:%M") for i in lot if i.get("date_limite")]
        return bool(dls) and max(dls) < now

    items = parse_results(html)
    info["pages"], info["complet"] = 1, False
    log(f"page 1 : {len(items)} consultations")
    while info["pages"] < CFG["source"].get("pages_max", 60):
        tgt = next_target(soup)
        if not tgt:
            info["complet"] = True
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
            info["complet"] = True
            break
        items += new
        if toutes_closes(new):  # on a dépassé les offres encore ouvertes
            info["complet"] = True
            break
    return items, info


def fetch_demo() -> tuple[list[dict], dict]:
    """Exemples réalistes et stables d'un jour à l'autre (même graine = mêmes offres)."""
    import random
    now = datetime.now(MAROC)
    rnd = random.Random(int(now.strftime("%Y%W")))  # change chaque semaine, stable dans la journée
    modeles = {
        "Travaux": ["Travaux de réhabilitation de l'école {x}", "Travaux d'aménagement de la voirie du quartier {x}",
                    "Travaux de construction d'un centre de santé à {v}", "Travaux d'étanchéité et de peinture du lycée {x}",
                    "Travaux d'assainissement liquide du douar {x}", "Travaux de mise à niveau du stade municipal de {v}",
                    "Travaux de réfection des bâtiments administratifs de la province de {v}", "Travaux d'éclairage public à {v}"],
        "Fournitures": ["Fourniture de matériel informatique pour la {a}", "Achat de mobilier de bureau pour la {a}",
                        "Fourniture de produits d'entretien", "Acquisition de véhicules utilitaires",
                        "Fourniture de médicaments et dispositifs médicaux", "Achat de fournitures scolaires",
                        "Fourniture de carburant et lubrifiants", "Acquisition d'imprimantes et consommables"],
        "Services": ["Prestations de gardiennage et de surveillance des locaux de la {a}", "Prestations de nettoyage des bâtiments de la {a}",
                     "Étude technique pour l'aménagement du centre de {v}", "Maintenance du réseau informatique et des serveurs de la {a}",
                     "Organisation d'une formation au profit du personnel de la {a}", "Location de véhicules avec chauffeur",
                     "Restauration et hébergement des participants", "Assistance technique au suivi des travaux"],
    }
    acheteurs = ["Commune de {v}", "Province de {v}", "Direction provinciale de l'Éducation nationale de {v}",
                 "Délégation de la Santé de {v}", "Agence urbaine de {v}", "Université de {v}", "Région de {v}"]
    quartiers = ["Al Massira", "Ibn Sina", "Hay Salam", "Al Wahda", "Ennasr", "Al Amal", "Moulay Ismail", "Al Qods", "Annahda", "Ouled Taleb"]
    procs = ["Appel d'offres ouvert"] * 6 + ["Appel d'offres restreint", "Concours", "Bon de commande", "Appel à manifestation d'intérêt"]
    villes = CFG["villes"]
    poids = [6 if v in ("Casablanca", "Rabat", "Marrakech", "Fès", "Tanger") else 3 if v in ("Meknès", "Agadir", "Oujda", "Kénitra") else 1 for v in villes]
    out = []
    for i in range(140):
        cat = rnd.choice(["Travaux"] * 5 + ["Fournitures"] * 3 + ["Services"] * 3)
        v = rnd.choices(villes, poids)[0]
        a = rnd.choice(acheteurs).format(v=v)
        objet = rnd.choice(modeles[cat]).format(x=rnd.choice(quartiers), v=v, a=a.split(" de ")[0].lower())
        pub = now - timedelta(days=rnd.choices(range(0, 30), [8] + [4] * 3 + [2] * 26)[0], hours=rnd.randint(0, 9))
        lim = pub + timedelta(days=rnd.randint(10, 45))
        lim = lim.replace(hour=rnd.choice([9, 10, 11, 14]), minute=0, second=0, microsecond=0)
        est = round(rnd.choice([rnd.uniform(5e4, 5e5), rnd.uniform(5e5, 5e6), rnd.uniform(5e6, 4e7)]) / 1000) * 1000 if cat == "Travaux" else round(rnd.uniform(3e4, 2e6) / 1000) * 1000
        ref = f"{rnd.randint(1, 120):02d}/{now.year}/{''.join(w[0] for w in a.split()[:3]).upper()}"
        out.append({"id": f"demo:{i}", "ref_id": str(i), "org": "demo", "reference": ref, "objet": objet, "acheteur": a,
                    "lieu": v, "categorie": cat, "procedure": rnd.choice(procs) if cat != "Travaux" or rnd.random() > .2 else "Appel d'offres ouvert",
                    "date_limite": lim.strftime("%d/%m/%Y %H:%M"), "publie": pub.strftime("%d/%m/%Y"),
                    "estimation": f"{est:,.0f}".replace(",", " "), "caution": f"{round(est * .015 / 100) * 100:,.0f}".replace(",", " "),
                    "url": BASE, "texte": f"{ref} {objet} {a} {v}", "_vu": pub.isoformat(timespec="seconds")})
    # quelques cas fixes pour montrer les alertes : nouveautés du jour et rappels à J-7, J-3, J-1
    fixes = [
        ("Travaux de réhabilitation de l'école primaire Al Massira", "Direction provinciale de l'Éducation nationale de Meknès", "Meknès", 0, 21, 1_850_000),
        ("Travaux d'aménagement de la voirie du quartier Marjane", "Commune de Meknès", "Meknès", 0, 18, 6_400_000),
        ("Travaux d'étanchéité et de peinture du centre de santé", "Délégation de la Santé d'El Hajeb", "El Hajeb", 12, 3, 420_000),
        ("Travaux de construction d'un foyer féminin", "Province d'Ifrane", "Ifrane", 20, 7, 2_300_000),
        ("Fourniture de matériel informatique pour la direction régionale", "Région de Rabat", "Rabat", 0, 25, 950_000),
        ("Maintenance du réseau informatique et des serveurs", "Commune de Casablanca", "Casablanca", 15, 1, 600_000),
    ]
    for k, (objet, a, v, age, reste, est) in enumerate(fixes):
        pub = now - (timedelta(minutes=5) if age == 0 else timedelta(days=age))
        lim = (now + timedelta(days=reste)).replace(hour=10, minute=0, second=0, microsecond=0)
        cat = "Travaux" if objet.startswith("Travaux") else "Fournitures" if objet.startswith("Fourniture") else "Services"
        out.append({"id": f"demo:f{k}", "ref_id": f"f{k}", "org": "demo", "reference": f"{k + 7:02d}/{now.year}/EX",
                    "objet": objet, "acheteur": a, "lieu": v, "categorie": cat, "procedure": "Appel d'offres ouvert",
                    "date_limite": lim.strftime("%d/%m/%Y %H:%M"), "publie": pub.strftime("%d/%m/%Y"),
                    "estimation": str(est), "caution": str(round(est * .015)), "url": BASE, "texte": f"{objet} {a} {v}",
                    "_vu": pub.isoformat(timespec="seconds")})
    return out, {"pages": 0, "taille_page": None}


# ---------------------------------------------------------------- enrichissement

def fold(s: str) -> str:
    s = (s or "").lower().replace("œ", "oe").replace("’", "'")
    return "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))


VILLES = sorted(CFG["villes"], key=len, reverse=True)


def ville_of(item: dict) -> str:
    for champ in ("lieu", "acheteur", "texte"):
        t = fold(item.get(champ, ""))
        for v in VILLES:
            if re.search(rf"\b{re.escape(fold(v))}\b", t):
                return v
    return "Autre"


def categorie_of(item: dict) -> str:
    c = fold(item.get("categorie") or "")
    for nom in ("Travaux", "Fournitures", "Services"):
        if fold(nom)[:6] in c:
            return nom
    t = fold(item.get("objet") or "")
    if re.search(r"\btravaux\b", t):
        return "Travaux"
    if re.search(r"fourniture|achat|acquisition|equipement", t):
        return "Fournitures"
    if re.search(r"service|prestation|etude|maintenance|assistance|location|formation|gardiennage|nettoyage", t):
        return "Services"
    return item.get("categorie") or "Autre"


def montant(s) -> float | None:
    t = re.sub(r"[^\d,\.]", "", str(s or "")).replace(",", ".")
    if t.count(".") > 1:
        head, _, tail = t.rpartition(".")
        t = head.replace(".", "") + "." + tail if len(tail) == 2 else t.replace(".", "")
    try:
        v = float(t)
        return v if v > 0 else None
    except ValueError:
        return None


def deadline(item: dict) -> datetime | None:
    m = DATE_RE.search(item.get("date_limite") or "")
    if not m:
        return None
    return datetime.strptime(m.group(1) + " " + (m.group(2) or "23:59"), "%d/%m/%Y %H:%M").replace(tzinfo=MAROC)


def enrich(it: dict, now: datetime) -> dict:
    dl = deadline(it)
    pub = it.get("publie") and DATE_RE.search(it["publie"])
    return {
        "id": it["id"], "reference": it.get("reference", ""), "objet": it.get("objet", "")[:500],
        "acheteur": it.get("acheteur", ""), "lieu": it.get("lieu", ""), "ville": ville_of(it),
        "categorie": categorie_of(it), "procedure": it.get("procedure", ""),
        "date_limite": dl.isoformat(timespec="minutes") if dl else None,
        "publie": datetime.strptime(pub.group(1), "%d/%m/%Y").date().isoformat() if pub else None,
        "estimation": montant(it.get("estimation")), "caution": montant(it.get("caution")),
        "url": it.get("url", BASE),
    }


# ---------------------------------------------------------------- profils d'alerte et messages

def profile_match(o: dict, p: dict) -> bool:
    t = fold(o["objet"] + " " + o["acheteur"])
    mot = not p.get("mots") or any(fold(w) in t for w in p["mots"])
    sens = "_scores" in p and p["_scores"].get(o["id"], 0) >= p.get("seuil_ia", 0.45)
    if not (mot or sens):  # retenue si un mot-clé est présent OU si le sens est proche (IA)
        return False
    if p.get("villes") and o["ville"] not in p["villes"]:
        return False
    if p.get("categories") and o["categorie"] not in p["categories"]:
        return False
    return True


def jours(o: dict, now: datetime) -> int | None:
    if not o.get("date_limite"):
        return None
    return (datetime.fromisoformat(o["date_limite"]).date() - now.date()).days


def fmt_dl(o: dict) -> str:
    if not o.get("date_limite"):
        return "voir le dossier"
    d = datetime.fromisoformat(o["date_limite"])
    return d.strftime("%d/%m/%Y à %H:%M")


def dh(v) -> str:
    return f"{v:,.0f} DH".replace(",", " ") if v else ""


def profile_message(p: dict, offres: list[dict], new_ids: set, now: datetime) -> tuple[str, int, int]:
    mine = [o for o in offres if profile_match(o, p) and (jours(o, now) or 0) >= 0]
    nouveaux = [o for o in mine if o["id"] in new_ids]
    rappels = sorted([o for o in mine if o["id"] not in new_ids and jours(o, now) in set(p.get("rappels_jours", [7, 3, 1]))],
                     key=lambda o: o["date_limite"])
    if not nouveaux and not rappels:
        return f"Salam 👋 Ma kayn walou jdid lyoum f « {p['nom']} ». Ghda n3awdo nchoufou.", 0, 0
    L = [f"Salam 👋 Alertes « {p['nom']} » – {now:%d/%m/%Y}", ""]
    if nouveaux:
        L += [f"🆕 {len(nouveaux)} offre{'s' if len(nouveaux) > 1 else ''} jdida :", ""]
        for i, o in enumerate(nouveaux, 1):
            L += [f"{i}) {o['objet'][:170]}", f"   🏛 {o['acheteur']} · 📍 {o['ville']}"
                  + (f" · 💰 {dh(o['estimation'])}" if o["estimation"] else ""),
                  f"   ⏰ Date limite : {fmt_dl(o)} (b9at {jours(o, now)} j)", f"   🔗 {o['url']}", ""]
    if rappels:
        L += ["⏳ Rappel – date limite qriba :", ""]
        for o in rappels:
            j = jours(o, now)
            L += [f"• {'Ghda' if j == 1 else f'Mn daba {j} jours'} : {o['objet'][:150]}",
                  f"   ⏰ {fmt_dl(o)} · 🔗 {o['url']}", ""]
    L.append("Bghiti chi wa7ed ? Jawbni hna 👇")
    return "\n".join(L), len(nouveaux), len(rappels)


# ---------------------------------------------------------------- main

def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--demo", action="store_true")
    args = ap.parse_args()
    demo = args.demo or not CFG["source"].get("actif")
    DATA.mkdir(exist_ok=True)
    now = datetime.now(MAROC)

    erreur = None
    try:
        raw, info = fetch_demo() if demo else fetch_real()
    except Exception as e:
        log("Collecte impossible :", repr(e))
        raw, info, erreur = [], {"pages": 0}, f"{type(e).__name__}: {e}"[:300]

    store_p = DATA / "offres.json"
    old = json.loads(store_p.read_text(encoding="utf-8")) if store_p.exists() else {}
    known = {} if old.get("demo") != demo else {o["id"]: o for o in old.get("offres", [])}

    new_ids = set()
    for it in raw:
        o = enrich(it, now)
        if o["id"] in known:
            o["vu_le"] = known[o["id"]]["vu_le"]
            if demo and datetime.fromisoformat(o["vu_le"]).date() == now.date():
                new_ids.add(o["id"])
        else:
            o["vu_le"] = it.get("_vu") or now.isoformat(timespec="seconds")
            if not demo or datetime.fromisoformat(o["vu_le"]).date() == now.date():
                new_ids.add(o["id"])
        known[o["id"]] = o

    garde = now - timedelta(days=CFG.get("garder_jours_apres_cloture", 0))
    vus_ce_tour = {it["id"] for it in raw} if (not demo and info.get("complet") and not erreur) else None
    offres = [o for o in known.values()
              if (not o["date_limite"] or datetime.fromisoformat(o["date_limite"]) >= garde)  # échéance passée : supprimée
              and (vus_ce_tour is None or o["id"] in vus_ce_tour)]                          # retirée du portail : supprimée
    supprimees = len(known) - len(offres)
    if erreur:  # collecte ratée : on garde ce qu'on avait, sans inventer de nouveautés
        new_ids = set()
    # « nouvelles » = apparues aujourd'hui (plusieurs passages par jour)
    new_ids |= {o["id"] for o in offres if datetime.fromisoformat(o["vu_le"]).date() == now.date()} if not demo else set()
    offres.sort(key=lambda o: o["vu_le"], reverse=True)

    profils = json.loads((ROOT / "profils.json").read_text(encoding="utf-8"))
    sem_mode = None
    try:
        import semantique
        lexique = json.loads((ROOT / "lexique.json").read_text(encoding="utf-8"))
        sem_mode = semantique.build(offres, profils, lexique, DATA, CFG["villes"])["mode"]
    except Exception as e:
        log("Recherche IA indisponible :", repr(e))
    messages = []
    for p in profils:
        txt, n_new, n_rap = profile_message(p, offres, new_ids, now)
        messages.append({"profil": p["nom"], "nouveaux": n_new, "rappels": n_rap, "message": txt})

    payload = {"genere_le": now.isoformat(timespec="seconds"), "demo": demo, "erreur": erreur,
               "source_note": None if CFG["source"].get("actif") else CFG["source"].get("pourquoi_inactif"),
               "lues": len(raw), "nouvelles": sorted(new_ids), "recherche": sem_mode,
               "premium": CFG.get("premium", {}), "offres": offres}
    store_p.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    profils_pub = [{k: v for k, v in p.items() if not k.startswith("_")} for p in profils]
    (DATA / "messages.json").write_text(json.dumps({"genere_le": payload["genere_le"], "profils": profils_pub, "messages": messages},
                                                   ensure_ascii=False, indent=1), encoding="utf-8")
    try:  # pack Premium : envoi automatique par e-mail / WhatsApp aux abonnés activés
        import envoi
        envoi.run(payload)
    except Exception as e:
        log("Envoi Premium impossible :", repr(e))
    for old_f in ("alertes.json", "message.txt"):
        (DATA / old_f).unlink(missing_ok=True)
    log(f"{supprimees} offre(s) supprimée(s) (échéance passée ou retirée du portail)")
    log(f"{len(raw)} lues · {len(offres)} offres publiées · {len(new_ids)} nouvelles · "
        + " · ".join(f"{m['profil']}: {m['nouveaux']} new / {m['rappels']} rappels" for m in messages))


if __name__ == "__main__":
    main()
