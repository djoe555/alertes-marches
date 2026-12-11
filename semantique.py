"""Recherche par le sens (IA) pour les alertes marchés publics.

Chaque matin, dans GitHub Actions, un modèle d'embeddings multilingue (français, arabe, anglais…)
transforme chaque offre et chaque mot du vocabulaire en vecteur. On en tire :
  - pour chaque mot, ses voisins de sens (ordinateur → informatique, pc, matériel informatique…),
    utilisés par l'appli pour la recherche « IA » instantanée, même hors connexion ;
  - pour chaque offre, les offres les plus proches (« offres similaires ») ;
  - pour chaque profil d'alerte décrit en langage naturel, un score de pertinence par offre.

Si le modèle n'est pas disponible (pas de réseau), un repli par n-grammes de caractères garde
une recherche tolérante (fautes, pluriels, accents), sans planter la collecte.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import unicodedata
from pathlib import Path

import numpy as np

MODELE = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
ROOT = Path(__file__).parent
CACHE = os.environ.get("FASTEMBED_CACHE_PATH", str(ROOT / ".cache" / "fastembed"))

STOP = set("""a au aux avec ce ces dans de des du en et la le les leur l d un une par pour sur pas plus ou où
qui que se son sa ses au aux est sont été être lot lots objet marche marches relatif relative relatifs concernant
cadre profit compte part ainsi dont tout tous toute toutes the and of for in mise niveau etc divers diverses
province provinciale commune region regionale direction delegation quartier douar centre""".split())

_model = None
mode = "?"
_E = None          # vecteurs des offres du jour (pour les alertes Premium)
_ids: list[str] = []


def fold(s: str) -> str:
    s = (s or "").lower().replace("œ", "oe").replace("’", "'")
    return "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))


def surface(s: str) -> dict[str, str]:
    """mot replié → forme d'origine (avec accents), mieux comprise par le modèle."""
    out = {}
    for w in re.findall(r"[^\W\d_]+", (s or "").lower()):
        f = fold(w)
        if len(f) >= 3 and f not in STOP:
            out.setdefault(f, w)
    return out


def tokens(s: str) -> list[str]:
    return [t for t in re.findall(r"[a-z0-9؀-ۿ]+", fold(s)) if len(t) >= 3 and t not in STOP and not t.isdigit()]


def _hash_embed(texts: list[str], dim: int = 512) -> np.ndarray:
    """Repli sans modèle : sac de trigrammes de caractères hachés (tolère fautes et variantes)."""
    out = np.zeros((len(texts), dim), dtype=np.float32)
    for i, t in enumerate(texts):
        for w in tokens(t) or [fold(t)]:
            w = f" {w} "
            for k in range(len(w) - 2):
                h = int(hashlib.md5(w[k:k + 3].encode()).hexdigest()[:8], 16)
                out[i, h % dim] += 1.0
    n = np.linalg.norm(out, axis=1, keepdims=True)
    return out / np.where(n == 0, 1, n)


def embed(texts: list[str]) -> np.ndarray:
    global _model, mode
    if not texts:
        return np.zeros((0, 8), dtype=np.float32)
    if _model is None and mode == "?":
        try:
            from fastembed import TextEmbedding
            _model = TextEmbedding(MODELE, cache_dir=CACHE)
            mode = "ia"
        except Exception as e:  # pas de modèle : repli
            print(f"[semantique] modèle indisponible ({type(e).__name__}: {e}) → repli n-grammes", file=sys.stderr)
            mode = "ngrammes"
    if mode == "ia":
        v = np.array(list(_model.embed(texts, batch_size=64)), dtype=np.float32)
        return v / np.linalg.norm(v, axis=1, keepdims=True)
    return _hash_embed(texts)


def build(offres: list[dict], profils: list[dict], lexique: list[str], data_dir: Path, villes: list[str] | None = None) -> dict:
    """Calcule voisins de mots, offres similaires et pertinence des profils. Modifie `offres` en place."""
    if not offres:
        return {"mode": mode, "mots": {}}
    global _E, _ids
    textes = [f"{o['objet']}. {o['categorie']}. {o['acheteur']}" for o in offres]
    E = embed(textes)
    _E, _ids = E, [o["id"] for o in offres]

    # 1) offres similaires (même sens, autre acheteur ou autre ville)
    S = E @ E.T
    np.fill_diagonal(S, -1)
    for i, o in enumerate(offres):
        idx = np.argsort(-S[i])[:5]
        o["similaires"] = [offres[j]["id"] for j in idx if S[i, j] >= (0.6 if mode == "ia" else 0.5)]

    # 2) voisins de sens pour chaque mot du vocabulaire (offres + lexique métier)
    freq: dict[str, int] = {}
    forme: dict[str, str] = {}
    for o in offres:
        txt = o["objet"] + " " + o["acheteur"]
        forme.update({k: v for k, v in surface(txt).items() if k not in forme})
        for t in set(tokens(txt)):
            freq[t] = freq.get(t, 0) + 1
    for w in lexique:
        forme.setdefault(fold(w), w)
    lieux = {fold(v) for v in (villes or [])} | {p for v in (villes or []) for p in tokens(v)}
    vocab = sorted((set(freq) | {fold(w) for w in lexique if len(fold(w)) >= 2}) - lieux)[:8000]
    V = embed([forme.get(w, w) for w in vocab])
    seuil = 0.68 if mode == "ia" else 0.55
    mots = {}
    for start in range(0, len(vocab), 512):
        block = V[start:start + 512] @ V.T
        for k, row in enumerate(block):
            i = start + k
            row[i] = -1
            idx = np.argpartition(-row, 12)[:12] if len(row) > 12 else np.arange(len(row))
            idx = idx[np.argsort(-row[idx])]
            voisins = [[vocab[j], round(float(row[j]), 2)] for j in idx if row[j] >= seuil][:10]
            if voisins:
                mots[vocab[i]] = voisins
    idf = {w: round(float(np.log(1 + len(offres) / (1 + f))), 2) for w, f in freq.items()}

    # 3) profils décrits en langage naturel → score de pertinence par offre
    for p in profils:
        desc = p.get("description") or " ".join(p.get("mots", []))
        if desc:
            q = embed([desc])[0]
            p["_scores"] = {o["id"]: float(s) for o, s in zip(offres, E @ q)}

    payload = {"mode": mode, "modele": MODELE if mode == "ia" else "n-grammes", "mots": mots, "idf": idf}
    (data_dir / "semantique.json").write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"[semantique] mode={mode} · {len(vocab)} mots · {len(mots)} avec voisins", file=sys.stderr)
    return payload


def query_scores(q: str) -> dict[str, float]:
    """Proximité de sens entre une recherche libre et chaque offre du jour (0 à 1)."""
    if _E is None or not q.strip():
        return {}
    v = embed([q])[0]
    return {i: float(x) for i, x in zip(_ids, _E @ v)}


def seuil_requete() -> float:
    return 0.42 if mode == "ia" else 0.35
