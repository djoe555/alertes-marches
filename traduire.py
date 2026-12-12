"""Traduction des titres d'offres (objet) en anglais, espagnol et arabe.

Traduction automatique hors ligne avec Argos Translate (modèles libres, téléchargés une fois et
gardés en cache dans GitHub Actions) : aucun compte ni clé. Les traductions sont gardées dans
data/traductions.json et seules les nouvelles offres sont traduites, dans une limite de temps par
passage (TRAD_MINUTES) ; une offre pas encore traduite reste affichée en français.

Usage : python traduire.py
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).parent
DATA = ROOT / "data"
LANGUES = ("en", "es", "ar")
PAIRES = [("fr", "en"), ("en", "es"), ("en", "ar"), ("ar", "en")]
MINUTES = float(os.environ.get("TRAD_MINUTES", "8"))
ARABE = re.compile(r"[؀-ۿ]")


def log(*a):
    print(*a, file=sys.stderr, flush=True)


def cle(texte: str) -> str:
    return hashlib.sha1(re.sub(r"\s+", " ", texte.strip().lower()).encode()).hexdigest()[:16]


def preparer():
    import argostranslate.package as P
    deja = {(p.from_code, p.to_code) for p in P.get_installed_packages()}
    manque = [x for x in PAIRES if x not in deja]
    if manque:
        P.update_package_index()
        dispo = P.get_available_packages()
        for a, b in manque:
            p = next((x for x in dispo if x.from_code == a and x.to_code == b), None)
            if p:
                log(f"traduction : installation du modèle {a}→{b}")
                P.install_from_path(p.download())
    import argostranslate.translate as T
    return T.translate


def joli(s: str) -> str:
    s = re.sub(r"\s+", " ", s or "").strip()
    return s[:1].upper() + s[1:] if s else s


def main() -> None:
    p = DATA / "traductions.json"
    trad = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    offres = json.loads((DATA / "offres.json").read_text(encoding="utf-8"))["offres"]
    besoin = {}
    for o in offres:
        t = (o.get("objet") or "").strip()
        if t and cle(t) not in trad:
            besoin[cle(t)] = t[:400]
    # les plus récentes d'abord : ce sont celles qu'on voit en premier sur le site
    log(f"traduction : {len(besoin)} titre(s) à traduire, {len(trad)} déjà en cache")
    if besoin:
        try:
            traduire = preparer()
        except Exception as e:
            log("traduction indisponible :", repr(e))
            traduire = None
        fin = time.time() + MINUTES * 60
        n = 0
        for k, t in besoin.items():
            if not traduire or time.time() > fin:
                break
            try:
                if ARABE.search(t):
                    en = traduire(t, "ar", "en")
                    r = {"en": joli(en), "es": joli(traduire(en, "en", "es")), "ar": t}
                else:
                    r = {lg: joli(traduire(t, "fr", lg)) for lg in LANGUES}
            except Exception as e:
                log("traduction : échec", repr(e)[:120])
                continue
            trad[k] = {lg: v[:400] for lg, v in r.items()}
            n += 1
        log(f"traduction : {n} nouveau(x) titre(s) traduit(s) ce passage")
    gardees = {cle((o.get("objet") or "").strip()) for o in offres}
    trad = {k: v for k, v in trad.items() if k in gardees}  # on oublie les offres supprimées
    p.write_text(json.dumps(trad, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    log(f"traduction : {len(trad)} titre(s) traduits disponibles, {len(gardees) - len(trad)} restent en français")


if __name__ == "__main__":
    main()
