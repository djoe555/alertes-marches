"""Traduction des titres d'offres (objet) en anglais, espagnol et arabe.

Tourne dans GitHub Actions avec GitHub Models (jeton GITHUB_TOKEN du workflow, permission
`models: read`) : aucun secret à ajouter. Les traductions sont gardées dans data/traductions.json
et seules les nouvelles offres sont traduites ; une offre sans traduction reste affichée en français.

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

import requests

ROOT = Path(__file__).parent
DATA = ROOT / "data"
LANGUES = ("en", "es", "ar")
URL = "https://models.github.ai/inference/chat/completions"
MODELE = os.environ.get("TRAD_MODELE", "openai/gpt-4o-mini")
LOT = 40                                   # titres par requête
MAX_REQ = int(os.environ.get("TRAD_MAX_REQ", "40"))  # plafond par passage (quotas gratuits)


def log(*a):
    print(*a, file=sys.stderr, flush=True)


def cle(texte: str) -> str:
    return hashlib.sha1(re.sub(r"\s+", " ", texte.strip().lower()).encode()).hexdigest()[:16]


def appel(jeton: str, titres: list[str]) -> list[dict] | None:
    consigne = ("Tu traduis des intitulés d'appels d'offres publics marocains. Pour chaque intitulé (français ou arabe), "
                "donne la traduction en anglais (en), espagnol (es) et arabe standard (ar). Garde les noms propres, "
                "sigles, références et nombres tels quels. Style sobre et administratif. Si l'intitulé est déjà en arabe, "
                "recopie-le pour ar. Réponds uniquement avec un objet JSON {\"t\": [{\"en\":…, \"es\":…, \"ar\":…}, …]} "
                "dans le même ordre et avec le même nombre d'éléments.")
    corps = {"model": MODELE, "temperature": 0, "response_format": {"type": "json_object"},
             "messages": [{"role": "system", "content": consigne},
                          {"role": "user", "content": json.dumps({"intitules": titres}, ensure_ascii=False)}]}
    for essai in range(3):
        try:
            r = requests.post(URL, json=corps, timeout=120, headers={
                "Authorization": f"Bearer {jeton}", "Accept": "application/vnd.github+json", "Content-Type": "application/json"})
        except requests.RequestException as e:
            log("traduction : réseau", e)
            time.sleep(5)
            continue
        if r.status_code == 429:  # quota : on reprendra au prochain passage
            log("traduction : quota atteint, suite au prochain passage")
            return None
        if r.status_code >= 400:
            log("traduction : HTTP", r.status_code, r.text[:200])
            return None
        try:
            t = json.loads(r.json()["choices"][0]["message"]["content"])["t"]
            if len(t) == len(titres) and all(isinstance(x, dict) for x in t):
                return t
            log("traduction : réponse incomplète, nouvel essai")
        except (KeyError, ValueError, TypeError) as e:
            log("traduction : réponse illisible", e)
        time.sleep(2)
    return None


def main() -> None:
    p = DATA / "traductions.json"
    trad = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    offres = json.loads((DATA / "offres.json").read_text(encoding="utf-8"))["offres"]
    besoin = {}
    for o in offres:
        t = (o.get("objet") or "").strip()
        if t and cle(t) not in trad:
            besoin[cle(t)] = t[:400]
    log(f"traduction : {len(besoin)} titre(s) à traduire, {len(trad)} déjà en cache")
    jeton = os.environ.get("GITHUB_TOKEN")
    if besoin and not jeton:
        log("traduction : GITHUB_TOKEN absent, on garde le français")
    elif besoin:
        items = list(besoin.items())
        for i in range(0, min(len(items), LOT * MAX_REQ), LOT):
            lot = items[i:i + LOT]
            res = appel(jeton, [t for _, t in lot])
            if res is None:
                break
            for (k, _), x in zip(lot, res):
                trad[k] = {l: str(x.get(l) or "").strip()[:400] for l in LANGUES}
            time.sleep(1)
    gardees = {cle((o.get("objet") or "").strip()) for o in offres}
    trad = {k: v for k, v in trad.items() if k in gardees}  # on oublie les offres supprimées
    p.write_text(json.dumps(trad, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    log(f"traduction : {len(trad)} titre(s) traduits disponibles")


if __name__ == "__main__":
    main()
