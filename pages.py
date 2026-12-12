"""Pages publiques par secteur, ville et acheteur (référencement Google).

Générées à chaque collecte à partir de data/offres.json, dans le dossier du site (_site) :
  marches/                      tous les secteurs
  marches/<secteur>/            un secteur
  marches/<secteur>/<ville>/    un secteur dans une ville (à partir de 3 offres)
  villes/, villes/<ville>/      par ville
  acheteurs/, acheteurs/<nom>/  par acheteur public
  sitemap.xml, robots.txt

Usage : python pages.py _site
"""
from __future__ import annotations

import html
import json
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).parent
MAROC = timezone(timedelta(hours=1))
SITE_URL = "https://djoe555.github.io/alertes-marches/"
NOM = "Alertes Marchés"
LISTE_MAX = 40          # offres affichées sur une page avant le lien « voir tout dans l'appli »
MIN_COMBO = 3           # pages secteur × ville à partir de ce nombre d'offres

# ------------------------------------------------------------------ secteurs (premier qui correspond)
SECTEURS = [
    ("concessions-locations", "Concessions & locations", "🏪", r"occupation temporaire|exploitation (du|des|de la|de l)|location (du|des|de la|de l).{0,20}(souk|abattoir|parking|aire|marche|kiosque|local|depence|dependance)|\bsouk\b|abattoir|parking|استغلال|كراء|مرفق|السوق|المجزرة"),
    ("vrd-voirie", "VRD & voirie", "🛣️", r"voirie|route|chaussee|\bvrd\b|assainissement|\bpk\s?\d|piste|eclairage public|ouvrage d.art|\bpont\b|trottoir|revetement|enrobe|caniveau"),
    ("eau-energie", "Eau & énergie", "⚡", r"eau potable|adduction|forage|reservoir|station de pompage|electrif|electrique|poste de transformation|ligne (bt|mt|ht)|\bhta\b|poteau|conduite|pompage|compteur|interconnexion|station de traitement|canalisation|branchement|solaire|photovolta|energie|transformateur|cable"),
    ("informatique-telecom", "Informatique & télécom", "💻", r"informati|logiciel|\breseau|serveur|ordinateur|imprimante|licence|systeme d.information|digital|numerique|cyber|site web|application|\berp\b|base.? de donnees|gmao|postgres|oracle|cloud|telecom|telephon|videosurveillance|\bsi\b"),
    ("etudes-conseil", "Études & conseil", "📐", r"\betude|assistance technique|conseil|audit|controle (technique|exterieur|de qualite)|suivi des travaux|architect|topograph|geotech|expertise|\bbet\b|maitrise d.oeuvre|diagnostic|accompagnement|enquete|referentiel|dirasa|دراسة"),
    ("nettoyage-gardiennage", "Nettoyage & gardiennage", "🧹", r"nettoyage|gardiennage|surveillance des locaux|securite des locaux|hygiene|desinsect|deratis|desinfect|entretien des espaces verts|jardinage"),
    ("vehicules-transport", "Véhicules & transport", "🚚", r"vehicule|\bengins?\b|location de voiture|carburant|lubrifiant|pneu|chargeuse|camion|transport (du|de|des) personnel|transport scolaire|niveleuse|tracteur|ambulance"),
    ("sante-medical", "Santé & médical", "🩺", r"medicament|dispositif.? medica|medical|reactif|laboratoire d.analyse|chirurg|hospital|consommables medicaux|radiolog|dentaire|pharmac"),
    ("restauration-evenementiel", "Restauration & événementiel", "🍽️", r"restauration|hebergement|traiteur|pause.?cafe|organisation (d.un|d.une|de la|des)? ?(evenement|seminaire|journee|ceremonie|colloque|salon|festival)|sonorisation|repas|alimentation"),
    ("formation-communication", "Formation & communication", "🎓", r"formation|communication|campagne|publicite|audiovisuel|edition|impression|sensibilisation|evenementiel|video|photograph"),
    ("agriculture-environnement", "Agriculture & environnement", "🌱", r"plantation|irrigation|agricol|cheptel|semence|foret|reboisement|dechet|environnement|espaces verts|arbre|olivier|elevage|veterinaire|pepiniere"),
    ("maintenance-equipements", "Maintenance & équipements", "🔧", r"maintenance|ascenseur|pieces? de rechange|outillage|climatisation|groupe electrogene|reparation|entretien et reparation|extincteur|incendie|renouvellement des equipements|equipements? (techniques|electromecaniques|hydromecaniques)"),
    ("habillement-textile", "Habillement & textile", "👕", r"habillement|tenue|uniforme|textile|chaussure|drapeau|literie|couverture"),
    ("mobilier-bureau", "Mobilier & fournitures de bureau", "🪑", r"mobilier|fournitures? de bureau|papeterie|fournitures scolaires|consommables|toner|cartouche|materiel didactique"),
    ("batiment-genie-civil", "Bâtiment & génie civil", "🏗️", r"construction|batiment|genie civil|gros oeuvre|etancheite|peinture|maconnerie|rehabilitation|refection|amenagement|extension|mise a niveau|confortement|renovation|menuiserie|carrelage|plomberie|charpente|ecole|lycee|mosquee|centre de sante|logement"),
]
SECTEUR_DEFAUT = {"Travaux": "batiment-genie-civil", "Fournitures": "autres-fournitures", "Services": "autres-services"}
SECTEURS_EXTRA = [("autres-fournitures", "Autres fournitures", "📦"), ("autres-services", "Autres services", "🧾"), ("divers", "Divers", "📁")]
INFO = {s[0]: {"nom": s[1], "ico": s[2]} for s in SECTEURS} | {s[0]: {"nom": s[1], "ico": s[2]} for s in SECTEURS_EXTRA}
RX = [(s[0], re.compile(s[3])) for s in SECTEURS]

JOURS = ["lun.", "mar.", "mer.", "jeu.", "ven.", "sam.", "dim."]
MOIS = ["janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc."]


def fold(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"[’'`]", "'", s)


def slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", fold(s)).strip("-")[:70] or "x"


def secteur(o: dict) -> str:
    brut = o.get("objet", "") or ""
    t = fold(brut) + " " + brut
    for k, rx in RX:
        if rx.search(t):
            return k
    return SECTEUR_DEFAUT.get(o.get("categorie"), "divers")


def e(s) -> str:
    return html.escape(str(s or ""), quote=True)


def joli_nom(s: str) -> str:
    """Les acheteurs sont souvent écrits en majuscules sur le portail."""
    if s and s.upper() == s:
        petits = {"de", "du", "des", "la", "le", "les", "et", "a", "au", "aux", "l", "d", "en", "pour", "sur"}
        mots = re.split(r"(\s+|-|')", s.lower())
        return "".join(m if (m in petits and i) else m[:1].upper() + m[1:] for i, m in enumerate(mots))
    return s


def montant(v) -> str:
    try:
        n = float(v)
    except (TypeError, ValueError):
        return ""
    return f"{n:,.0f}".replace(",", " ") + " DH"


def date_fr(iso: str | None) -> str:
    if not iso:
        return "—"
    d = datetime.fromisoformat(iso)
    return f"{JOURS[d.weekday()]} {d.day} {MOIS[d.month - 1]} {d.year} à {d:%H:%M}"


def jours_restants(iso: str | None, now: datetime) -> int | None:
    if not iso:
        return None
    return (datetime.fromisoformat(iso).date() - now.date()).days


# ------------------------------------------------------------------ gabarit
CSS = """
*{box-sizing:border-box}html{-webkit-text-size-adjust:100%}
body{margin:0;font:16px/1.55 "IBM Plex Sans","IBM Plex Sans Arabic",system-ui,-apple-system,"Segoe UI",sans-serif;color:#0d1b2e;background:#f4f6f9}
a{color:#1d4b85}a:hover{color:#12325b}
.w{max-width:1080px;margin:0 auto;padding:0 18px}
header{background:#fff;border-bottom:1px solid #e3e8ef;position:sticky;top:0;z-index:5}
header .w{display:flex;align-items:center;gap:14px;min-height:60px}
.brand{display:flex;align-items:center;gap:9px;font-weight:700;font-size:18px;color:#0d1b2e;text-decoration:none}
.brand i{width:32px;height:32px;border-radius:9px;background:#12325b;display:grid;place-items:center;color:#fff;font-style:normal;font-size:16px}
.brand b{color:#b8860b}
nav.top{display:flex;gap:4px;margin-inline-start:auto;align-items:center}
nav.top a{padding:8px 10px;border-radius:9px;text-decoration:none;color:#3d4b5f;font-weight:600;font-size:14.5px}
nav.top a:hover{background:#eef2f8}
nav.top a.app{background:#12325b;color:#fff}
@media(max-width:640px){nav.top a:not(.app){display:none}}
.crumb{font-size:13.5px;color:#5b6778;margin:16px 0 6px}.crumb a{color:#5b6778}
h1{font-size:clamp(24px,4.6vw,34px);line-height:1.2;margin:4px 0 8px;letter-spacing:-.01em}
h2{font-size:20px;margin:34px 0 12px}
.lede{color:#3d4b5f;margin:0 0 14px;max-width:760px}
.kpi{display:flex;flex-wrap:wrap;gap:10px;margin:16px 0}
.kpi div{background:#fff;border:1px solid #e3e8ef;border-radius:14px;padding:12px 16px;min-width:140px}
.kpi b{display:block;font-size:24px;font-variant-numeric:tabular-nums}.kpi span{font-size:13px;color:#5b6778}
.kpi .r b{color:#c62828}.kpi .g b{color:#0f7b4f}
.cta{display:flex;flex-wrap:wrap;gap:10px;margin:14px 0 6px}
.btn{display:inline-flex;align-items:center;gap:8px;min-height:46px;padding:0 18px;border-radius:12px;font-weight:700;text-decoration:none;border:1px solid #d5dce6;background:#fff;color:#12325b}
.btn.p{background:#12325b;border-color:#12325b;color:#fff}.btn.g{background:#b8860b;border-color:#b8860b;color:#fff}
.hubs{display:grid;grid-template-columns:repeat(auto-fill,minmax(165px,1fr));gap:10px}
.hubs a{display:flex;align-items:center;gap:10px;background:#fff;border:1px solid #e3e8ef;border-radius:14px;padding:12px 14px;text-decoration:none;color:#0d1b2e}
.hubs a:hover{border-color:#1d4b85}.hubs a.on{border-color:#12325b;box-shadow:inset 0 0 0 1px #12325b}
.hubs i{font-style:normal;font-size:22px}.hubs b{display:block;font-size:14.5px;line-height:1.25}.hubs span{font-size:13px;color:#5b6778}
.list{list-style:none;margin:0;padding:0;display:grid;gap:10px}
.card{background:#fff;border:1px solid #e3e8ef;border-radius:14px;padding:14px 16px;border-inline-start:4px solid #1d4b85}
.card.s{border-inline-start-color:#c62828}
.card h3{font-size:16px;margin:0 0 6px;line-height:1.35}
.card .m{font-size:13.5px;color:#5b6778}
.card .row{display:flex;flex-wrap:wrap;gap:6px 14px;margin-top:8px;font-size:14px;align-items:center}
.tag{display:inline-block;font-size:12.5px;font-weight:600;padding:2px 9px;border-radius:20px;background:#eef2f8;color:#1d4b85}
.tag.o{background:#e3f4ec;color:#0f7b4f}
.dl{color:#c62828;font-weight:700}
.card .act{display:flex;gap:14px;margin-top:10px;font-size:14px;font-weight:600}
.chips{display:flex;flex-wrap:wrap;gap:8px}
.chips a{display:inline-flex;gap:6px;align-items:center;padding:7px 12px;border-radius:20px;background:#fff;border:1px solid #e3e8ef;text-decoration:none;color:#0d1b2e;font-size:14px}
.chips a span{color:#5b6778;font-variant-numeric:tabular-nums}
.box{background:#fff;border:1px solid #e3e8ef;border-radius:14px;padding:16px 18px}
.box ul{margin:6px 0 0;padding-inline-start:20px}.box li{margin:4px 0}
.prem{background:linear-gradient(160deg,#12325b,#0b2340);color:#fff;border-radius:16px;padding:20px;margin-top:30px;display:flex;flex-wrap:wrap;gap:14px;align-items:center}
.prem b{font-size:18px;display:block}.prem span{color:#c9d5e6}.prem .btn{margin-inline-start:auto}
details{background:#fff;border:1px solid #e3e8ef;border-radius:12px;padding:12px 16px;margin-bottom:8px}
summary{font-weight:700;cursor:pointer}
.note{font-size:13.5px;color:#5b6778;margin-top:26px}
footer{margin-top:40px;background:#0d1b2e;color:#c9d5e6;padding:28px 0 40px;font-size:14px}
footer a{color:#e7edf5;text-decoration:none}footer h4{color:#fff;margin:0 0 8px;font-size:14px}
.fcols{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:20px}
.fcols ul{list-style:none;margin:0;padding:0}.fcols li{margin:4px 0}
.more{margin-top:12px}
.hero{padding:18px 0 4px}.hero h1{font-size:clamp(28px,5.4vw,44px);max-width:820px}
.search{display:flex;gap:8px;margin:18px 0 6px;max-width:720px}
.search input{flex:1;min-width:0;min-height:52px;border:1px solid #cfd8e3;border-radius:14px;padding:0 16px;font:inherit;background:#fff;box-shadow:0 2px 10px rgba(13,27,46,.05)}
.search .btn{min-height:52px}
.steps{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:10px}
.steps i{font-style:normal;font-size:26px}.steps b{display:block;margin:6px 0 4px;font-size:16px}.steps p{margin:0;color:#3d4b5f;font-size:14.5px}
.plans{display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:12px}
.plan{background:#fff;border:1px solid #e3e8ef;border-radius:16px;padding:20px}
.plan.on{border:2px solid #b8860b;box-shadow:0 8px 30px rgba(184,134,11,.12)}
.plan>b{font-size:18px}.plan .px{font-size:26px;font-weight:700;margin:6px 0 10px;color:#12325b}
.plan ul{list-style:none;padding:0;margin:0 0 16px}.plan li{margin:7px 0;font-size:15px}
"""


def page(rel: str, titre: str, desc: str, chemin: list[tuple[str, str]], corps: str, canon: str, ld: list[dict]) -> str:
    crumb = " › ".join(f'<a href="{rel}{u}">{e(n)}</a>' if u is not None else e(n) for n, u in chemin)
    ld_crumb = {"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": [
        {"@type": "ListItem", "position": i + 1, "name": n, **({"item": SITE_URL + u} if u is not None else {})}
        for i, (n, u) in enumerate(chemin)]}
    scripts = "".join(f'<script type="application/ld+json">{json.dumps(x, ensure_ascii=False)}</script>' for x in [ld_crumb, *ld])
    return f"""<!DOCTYPE html>
<html lang="fr-MA"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{e(titre)}</title><meta name="description" content="{e(desc)}">
<link rel="canonical" href="{SITE_URL}{canon}"><meta name="robots" content="index,follow">
<meta property="og:type" content="website"><meta property="og:locale" content="fr_MA"><meta property="og:site_name" content="{NOM}">
<meta property="og:title" content="{e(titre)}"><meta property="og:description" content="{e(desc)}"><meta property="og:url" content="{SITE_URL}{canon}">
<meta property="og:image" content="{SITE_URL}app/icon-512.png"><meta name="twitter:card" content="summary">
<meta name="theme-color" content="#12325b"><link rel="icon" href="{rel}app/icon-192.png"><link rel="manifest" href="{rel}app/manifest.webmanifest">
<link rel="preconnect" href="https://fonts.googleapis.com"><link href="https://fonts.googleapis.com/css2?family=IBM+Plex+Sans:wght@400;600;700&display=swap" rel="stylesheet">
<link rel="stylesheet" href="{rel}marches/style.css">{scripts}</head><body>
<header><div class="w"><a class="brand" href="{rel}"><i>📑</i><span>Alertes <b>Marchés</b></span></a>
<nav class="top"><a href="{rel}marches/">Secteurs</a><a href="{rel}villes/">Villes</a><a href="{rel}acheteurs/">Acheteurs</a><a href="{rel}#premium">Premium</a><a class="app" href="{rel}app/">Se connecter</a></nav></div></header>
<main class="w"><div class="crumb">{crumb}</div>{corps}</main>
{{FOOTER}}</body></html>"""


def carte(o: dict, now: datetime) -> str:
    j = jours_restants(o.get("date_limite"), now)
    reste = "" if j is None else (" · aujourd'hui" if j == 0 else f" · J-{j}")
    est = montant(o.get("estimation"))
    cau = montant(o.get("caution"))
    sec = INFO[o["_sec"]]
    return f"""<li class="card{' s' if j is not None and j <= 3 else ''}"><h3>{e(o.get('objet') or 'Consultation')}</h3>
<div class="m">{e(joli_nom(o.get('acheteur')))} · 📍 {e(o.get('ville') if o.get('ville') != 'Autre' else (o.get('lieu') or 'Maroc')[:60])}</div>
<div class="row"><span class="tag">{sec['ico']} {e(sec['nom'])}</span><span class="tag o">Ouvert</span>{f'<span>{e(o.get("procedure"))}</span>' if o.get('procedure') else ''}</div>
<div class="row"><span>Date limite : <span class="dl">{e(date_fr(o.get('date_limite')))}{reste}</span></span></div>
<div class="row">{f'<span>Estimation : <b>{est}</b></span>' if est else ''}{f'<span>Caution : <b>{cau}</b></span>' if cau else ''}{f'<span class="m">Réf. {e(o.get("reference"))}</span>' if o.get('reference') else ''}</div>
<div class="act"><a href="{e(o.get('url'))}" target="_blank" rel="noopener nofollow">Voir l'annonce officielle ↗</a></div></li>"""


def liste(offres: list[dict], now: datetime, rel: str, lien_app: str, total: int) -> str:
    if not offres:
        return '<div class="box">Aucune offre ouverte pour le moment. Créez une alerte : vous serez prévenu dès la prochaine.</div>'
    plus = (f'<p class="more"><a class="btn p" href="{rel}app/{lien_app}">Voir les {total} offres dans l\'appli →</a></p>'
            if total > len(offres) else "")
    return f'<ol class="list">{"".join(carte(o, now) for o in offres)}</ol>{plus}'


def hubs(compte: Counter, rel: str, actif: str | None = None, suffixe: str = "") -> str:
    ordre = [k for k, _ in compte.most_common() if compte[k]]
    return '<div class="hubs">' + "".join(
        f'<a href="{rel}marches/{k}/{suffixe}"{" class=on" if k == actif else ""}><i>{INFO[k]["ico"]}</i><div><b>{e(INFO[k]["nom"])}</b><span>{compte[k]} ouvert{"s" if compte[k] > 1 else ""}</span></div></a>'
        for k in ordre) + "</div>"


def chips(items: list[tuple[str, str, int]]) -> str:
    return '<div class="chips">' + "".join(f'<a href="{u}">{e(n)} <span>{c}</span></a>' for n, u, c in items) + "</div>"


DOCS = ["Le dossier administratif : déclaration sur l'honneur, attestations fiscale et CNSS récentes, certificat d'immatriculation au registre du commerce",
        "Le récépissé de la caution provisoire quand l'avis en demande une",
        "Le dossier technique : note sur les moyens humains et matériels, attestations de références de marchés similaires",
        "Le certificat de qualification et de classification quand le règlement de consultation l'exige (souvent pour les travaux)",
        "L'offre financière : acte d'engagement, bordereau des prix et détail estimatif signés",
        "Le cahier des prescriptions spéciales (CPS) paraphé et signé, et le règlement de consultation"]


def faq(nom: str, n: int) -> list[tuple[str, str]]:
    return [
        (f"Où trouver les appels d'offres {nom} au Maroc ?",
         f"Cette page regroupe les {n} consultations {nom} actuellement ouvertes, reprises du Portail marocain des marchés publics et mises à jour plusieurs fois par jour. Chaque fiche renvoie vers l'annonce officielle."),
        ("Comment être prévenu des nouveaux appels d'offres ?",
         "Créez une alerte gratuite dans l'appli avec vos mots-clés, villes et catégories. Avec le pack Premium, vous recevez les nouvelles offres et les rappels avant la date limite par e-mail ou WhatsApp."),
        ("Comment répondre à un appel d'offres public ?",
         "Téléchargez le dossier de consultation sur le portail officiel, préparez les dossiers administratif, technique et financier, constituez la caution provisoire si elle est demandée, puis déposez votre offre avant la date limite, en ligne ou sur place selon l'avis."),
        ("Les informations sont-elles officielles ?",
         "Elles proviennent des avis publiés sur marchespublics.gov.ma. Vérifiez toujours le dossier officiel avant de répondre : seul l'avis publié par l'acheteur fait foi."),
    ]


def bloc_faq(q: list[tuple[str, str]]) -> tuple[str, dict]:
    htm = "<h2>Questions fréquentes</h2>" + "".join(f"<details><summary>{e(a)}</summary><p>{e(b)}</p></details>" for a, b in q)
    ld = {"@context": "https://schema.org", "@type": "FAQPage", "mainEntity": [
        {"@type": "Question", "name": a, "acceptedAnswer": {"@type": "Answer", "text": b}} for a, b in q]}
    return htm, ld


def prem(rel: str, txt: str) -> str:
    return f'<div class="prem"><div><b>⭐ {e(txt)}</b><span>Alertes chaque jour par e-mail ou WhatsApp, rappels avant chaque date limite.</span></div><a class="btn g" href="{rel}app/#alertes">Créer mon alerte</a></div>'


# ------------------------------------------------------------------ génération
def build(out: Path) -> int:
    d = json.loads((ROOT / "data" / "offres.json").read_text(encoding="utf-8"))
    now = datetime.now(MAROC)
    maj = datetime.fromisoformat(d["genere_le"]) if d.get("genere_le") else now
    offres = [o for o in d["offres"] if (jours_restants(o.get("date_limite"), now) or 0) >= 0]
    for o in offres:
        o["_sec"] = secteur(o)
        o["_v"] = slug(o["ville"]) if o.get("ville") and o["ville"] != "Autre" else ""
        o["_a"] = slug(o.get("acheteur") or "")
    offres.sort(key=lambda o: o.get("date_limite") or "9")
    demo = d.get("demo")
    maj_txt = f"{maj.day} {MOIS[maj.month - 1]} {maj.year} à {maj:%H:%M}"

    par_sec = defaultdict(list)
    par_ville = defaultdict(list)
    par_ach = defaultdict(list)
    nom_ville, nom_ach = {}, {}
    for o in offres:
        par_sec[o["_sec"]].append(o)
        if o["_v"]:
            par_ville[o["_v"]].append(o)
            nom_ville[o["_v"]] = o["ville"]
        if o["_a"]:
            par_ach[o["_a"]].append(o)
            nom_ach[o["_a"]] = joli_nom(o["acheteur"])
    c_sec = Counter({k: len(v) for k, v in par_sec.items()})
    urls: list[str] = []
    fichiers = 0

    villes_top = sorted(par_ville, key=lambda v: -len(par_ville[v]))[:12]
    footer = ('<footer><div class="w"><div class="fcols">'
              '<div><h4>Secteurs</h4><ul>' + "".join(f'<li><a href="{{R}}marches/{k}/">{e(INFO[k]["nom"])}</a></li>' for k, _ in c_sec.most_common(8)) + '</ul></div>'
              '<div><h4>Villes</h4><ul>' + "".join(f'<li><a href="{{R}}villes/{v}/">{e(nom_ville[v])}</a></li>' for v in villes_top[:8]) + '</ul></div>'
              '<div><h4>Explorer</h4><ul><li><a href="{R}app/">L\'appli et les alertes</a></li><li><a href="{R}#premium">Pack Premium</a></li><li><a href="{R}marches/">Tous les secteurs</a></li><li><a href="{R}villes/">Toutes les villes</a></li><li><a href="{R}acheteurs/">Tous les acheteurs</a></li></ul></div>'
              '<div><h4>À savoir</h4><p>Données reprises des avis publiés sur le Portail marocain des marchés publics (marchespublics.gov.ma). Seul l\'avis officiel fait foi.</p></div>'
              '</div></div></footer>')

    def ecrire(chemin: str, htm: str):
        nonlocal fichiers
        prof = chemin.count("/") + 1 if chemin else 0
        rel = "../" * prof
        p = out / chemin / "index.html" if chemin else out / "index.html"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(htm.replace("{FOOTER}", footer.replace("{R}", rel)), encoding="utf-8")
        if chemin:
            urls.append(chemin + "/")
        fichiers += 1

    def kpis(lot):
        soon = sum(1 for o in lot if (jours_restants(o.get("date_limite"), now) or 99) <= 3)
        neuf = sum(1 for o in lot if o.get("vu_le", "")[:10] == now.date().isoformat())
        ach = len({o["_a"] for o in lot})
        return (f'<div class="kpi"><div><b>{len(lot)}</b><span>offres ouvertes</span></div><div class="g"><b>{neuf}</b><span>nouvelles aujourd\'hui</span></div>'
                f'<div class="r"><b>{soon}</b><span>clôturent sous 3 jours</span></div><div><b>{ach}</b><span>acheteurs publics</span></div></div>')

    note = ('<p class="note">Sélection reprise automatiquement des avis publiés sur marchespublics.gov.ma, mise à jour plusieurs fois par jour. '
            'Elle peut ne pas être exhaustive : vérifiez toujours le dossier officiel avant de répondre.'
            + (" <b>Données d'exemple en attendant la collecte réelle.</b>" if demo else "") + "</p>")
    docs = '<h2>Documents souvent demandés</h2><div class="box"><ul>' + "".join(f"<li>{e(x)}</li>" for x in DOCS) + "</ul></div>"

    # --- page d'accueil du site (adresse principale)
    rel = ""
    prix = str((d.get("premium") or {}).get("prix") or "")
    prix_txt = prix if prix and "définir" not in prix else "Sur demande"
    neuves = sorted([o for o in offres if o.get("vu_le", "")[:10] == now.date().isoformat()], key=lambda o: o.get("vu_le", ""), reverse=True)
    neuves = neuves if len(neuves) < len(offres) * 0.8 else sorted(offres, key=lambda o: o.get("publie") or "", reverse=True)
    q = faq("publics", len(offres))
    fh, fl = bloc_faq(q)
    etapes = [("🔎", "Cherchez", "Par mots-clés, ville, secteur ou acheteur. La recherche IA comprend aussi les fautes et les synonymes."),
              ("🔔", "Créez vos alertes", "Enregistrez vos critères : l'appli vous signale chaque nouvelle offre qui vous correspond."),
              ("📅", "Ne ratez aucune date", "Rappels avant chaque date limite, ajout au calendrier et lien direct vers le dossier officiel.")]
    plans = [("Gratuit", "0 DH", ["Toutes les offres ouvertes, mises à jour toute la journée", "Recherche IA et filtres avancés", "Alertes dans l'appli, favoris, rappels calendrier"], False),
             ("Premium", prix_txt, ["Alertes automatiques par e-mail ou WhatsApp", "Envois à 8 h, 12 h et 18 h, nouveautés seulement", "Rappels avant chaque date limite", "Plusieurs alertes et filtres sur mesure"], True)]
    corps = (f'<section class="hero"><h1>Tous les appels d\'offres publics du Maroc, au même endroit</h1>'
             f'<p class="lede">{len(offres)} marchés ouverts repris du portail officiel, mis à jour plusieurs fois par jour. Recherche intelligente, alertes et rappels avant chaque date limite.</p>'
             f'<form class="search" action="app/" onsubmit="location.href=\'app/#q=\'+encodeURIComponent(this.q.value);return false">'
             f'<input name="q" type="search" placeholder="Ex. : voirie Meknès, matériel informatique, nettoyage…" aria-label="Rechercher un appel d\'offres"><button class="btn p">Rechercher</button></form>'
             f'<div class="cta"><a class="btn g" href="app/">Créer un compte gratuit</a><a class="btn" href="#premium">Voir le Premium</a></div></section>'
             f'{kpis(offres)}'
             f'<h2>Par secteur</h2>{hubs(c_sec, rel)}<p class="more"><a href="marches/">Tous les secteurs →</a></p>'
             f'<h2>🆕 Dernières publiées</h2>{liste(neuves[:6], now, rel, "#pub=0", len(neuves))}'
             f'<h2>⏰ Clôturent bientôt</h2>{liste(offres[:6], now, rel, "#delai=3", len(offres))}'
             '<h2>Comment ça marche</h2><div class="steps">' + "".join(f'<div class="box"><i>{a}</i><b>{e(b)}</b><p>{e(c)}</p></div>' for a, b, c in etapes) + '</div>'
             f'<h2>Par ville</h2>{chips([(nom_ville[v], f"villes/{v}/", len(par_ville[v])) for v in sorted(par_ville, key=lambda v: -len(par_ville[v]))[:24]])}<p class="more"><a href="villes/">Toutes les villes →</a></p>'
             f'<h2>Acheteurs les plus actifs</h2>{chips([(nom_ach[a], f"acheteurs/{a}/", len(par_ach[a])) for a in sorted(par_ach, key=lambda a: -len(par_ach[a]))[:12]])}<p class="more"><a href="acheteurs/">Tous les acheteurs →</a></p>'
             '<h2 id="premium">Nos offres</h2><div class="plans">' + "".join(
                 f'<div class="plan{" on" if hot else ""}"><b>{e(n)}</b><div class="px">{e(px)}</div><ul>' + "".join(f"<li>✓ {e(x)}</li>" for x in li) + "</ul>"
                 + (f'<a class="btn g" href="app/#premium">Demander le Premium</a>' if hot else f'<a class="btn" href="app/">Commencer gratuitement</a>') + "</div>"
                 for n, px, li, hot in plans) + '</div>'
             f'{docs}{fh}{note}'
             '<script>if(/=|^#(alertes|premium)$/.test(location.hash)&&location.hash!=="#premium")location.replace("app/"+location.hash);'
             'else if(matchMedia("(display-mode: standalone)").matches||navigator.standalone)location.replace("app/")</script>')
    site_ld = {"@context": "https://schema.org", "@type": "WebSite", "name": NOM, "url": SITE_URL,
               "potentialAction": {"@type": "SearchAction", "target": SITE_URL + "app/#q={search_term_string}", "query-input": "required name=search_term_string"}}
    ecrire("", page(rel, f"Appels d'offres et marchés publics au Maroc : {len(offres)} offres ouvertes | {NOM}",
                    f"Tous les appels d'offres publics du Maroc : {len(offres)} marchés ouverts, par secteur, ville et acheteur. Recherche IA, alertes e-mail et WhatsApp, rappels avant la date limite.",
                    [("Accueil", None)], corps, "", [fl, site_ld]))

    # --- index des secteurs
    rel = "../"
    q = faq("publics", len(offres))
    fh, fl = bloc_faq(q)
    corps = (f'<h1>Appels d\'offres et marchés publics au Maroc</h1><p class="lede">Toutes les consultations ouvertes, classées par secteur, ville et acheteur. '
             f'Mis à jour le {maj_txt}.</p>{kpis(offres)}<div class="cta"><a class="btn p" href="{rel}app/">🔍 Rechercher avec l\'IA</a><a class="btn" href="{rel}app/#alertes">🔔 Créer une alerte</a></div>'
             f'<h2>Par secteur</h2>{hubs(c_sec, rel)}'
             f'<h2>Clôturent bientôt</h2>{liste(offres[:12], now, rel, "#delai=3", len(offres))}'
             f'<h2>Par ville</h2>{chips([(nom_ville[v], f"{rel}villes/{v}/", len(par_ville[v])) for v in sorted(par_ville, key=lambda v: -len(par_ville[v]))[:40]])}'
             f'<p class="more"><a href="{rel}villes/">Toutes les villes →</a></p>'
             f'<h2>Acheteurs les plus actifs</h2>{chips([(nom_ach[a], f"{rel}acheteurs/{a}/", len(par_ach[a])) for a in sorted(par_ach, key=lambda a: -len(par_ach[a]))[:12]])}'
             f'<p class="more"><a href="{rel}acheteurs/">Tous les acheteurs →</a></p>{prem(rel, "Ne ratez plus un appel d’offres")}{docs}{fh}{note}')
    ecrire("marches", page(rel, f"Appels d'offres au Maroc : {len(offres)} marchés publics ouverts | {NOM}",
                           f"{len(offres)} appels d'offres publics ouverts au Maroc, par secteur, ville et acheteur. Dates limites, estimations, cautions et alertes e-mail ou WhatsApp.",
                           [("Accueil", ""), ("Secteurs", None)], corps, "marches/", [fl]))

    # --- un secteur, puis secteur × ville
    for k, lot in par_sec.items():
        nom = INFO[k]["nom"]
        rel = "../../"
        cv = Counter(o["_v"] for o in lot if o["_v"])
        ca = Counter(o["_a"] for o in lot if o["_a"])
        fh, fl = bloc_faq(faq(nom, len(lot)))
        app = f"#cat={quote(lot[0]['categorie'])}" if len({o['categorie'] for o in lot}) == 1 else ""
        corps = (f'<h1>Appels d\'offres {e(nom)} au Maroc</h1><p class="lede">{len(lot)} marchés publics {e(nom.lower())} ouverts, du plus urgent au plus lointain. Mis à jour le {maj_txt}.</p>'
                 f'{kpis(lot)}<div class="cta"><a class="btn p" href="#liste">Voir les {len(lot)} marchés ouverts</a><a class="btn" href="{rel}app/#alertes">🔔 Alerte {e(nom)}</a></div>'
                 f'<h2>Autres secteurs</h2>{hubs(c_sec, rel, k)}'
                 f'<h2 id="liste">Marchés {e(nom)} ouverts</h2>{liste(lot[:LISTE_MAX], now, rel, app, len(lot))}'
                 f'<h2>Villes actives</h2>{chips([(nom_ville[v], f"{rel}marches/{k}/{v}/" if c >= MIN_COMBO else f"{rel}villes/{v}/", c) for v, c in cv.most_common(60)])}'
                 f'<h2>Acheteurs actifs</h2>{chips([(nom_ach[a], f"{rel}acheteurs/{a}/", c) for a, c in ca.most_common(10)])}'
                 f'{prem(rel, "Recevez les marchés " + nom + " dès leur publication")}{docs}{fh}{note}')
        ecrire(f"marches/{k}", page(rel, f"Appels d'offres {nom} au Maroc : {len(lot)} marchés ouverts | {NOM}",
                                    f"{len(lot)} appels d'offres {nom} ouverts au Maroc : dates limites, estimations, cautions, villes et acheteurs. Alertes gratuites.",
                                    [("Accueil", ""), ("Secteurs", "marches/"), (nom, None)], corps, f"marches/{k}/", [fl]))
        for v, c in cv.items():
            if c < MIN_COMBO:
                continue
            sous = [o for o in lot if o["_v"] == v]
            rel = "../../../"
            vn = nom_ville[v]
            corps = (f'<h1>Appels d\'offres {e(nom)} à {e(vn)}</h1><p class="lede">{len(sous)} marchés publics {e(nom.lower())} ouverts à {e(vn)} et dans sa province. Mis à jour le {maj_txt}.</p>'
                     f'{kpis(sous)}<div class="cta"><a class="btn p" href="{rel}app/#ville={quote(vn)}">Ouvrir dans l\'appli</a><a class="btn" href="{rel}marches/{k}/">Tout le secteur {e(nom)}</a></div>'
                     f'<h2>Marchés ouverts</h2>{liste(sous[:LISTE_MAX], now, rel, "#ville=" + quote(vn), len(sous))}'
                     f'<h2>Autres secteurs à {e(vn)}</h2>{hubs(Counter(o["_sec"] for o in par_ville[v]), rel, k, "")}'
                     f'{prem(rel, "Alerte " + nom + " à " + vn)}{note}')
            ecrire(f"marches/{k}/{v}", page(rel, f"Appels d'offres {nom} à {vn} : {len(sous)} marchés ouverts | {NOM}",
                                            f"{len(sous)} appels d'offres {nom} ouverts à {vn} : dates limites, estimations et acheteurs publics.",
                                            [("Accueil", ""), ("Secteurs", "marches/"), (nom, f"marches/{k}/"), (vn, None)], corps, f"marches/{k}/{v}/", []))

    # --- villes
    rel = "../"
    ordre = sorted(par_ville, key=lambda v: fold(nom_ville[v]))
    corps = (f'<h1>Appels d\'offres par ville au Maroc</h1><p class="lede">{len(par_ville)} villes et provinces avec des marchés publics ouverts. Mis à jour le {maj_txt}.</p>'
             f'{chips([(nom_ville[v], f"{rel}villes/{v}/", len(par_ville[v])) for v in ordre])}{prem(rel, "Une alerte pour votre ville")}{note}')
    ecrire("villes", page(rel, f"Appels d'offres par ville au Maroc | {NOM}", "Marchés publics ouverts dans chaque ville du Maroc : Casablanca, Rabat, Marrakech, Tanger, Fès, Agadir…",
                          [("Accueil", ""), ("Villes", None)], corps, "villes/", []))
    for v, lot in par_ville.items():
        rel = "../../"
        vn = nom_ville[v]
        cs = Counter(o["_sec"] for o in lot)
        ca = Counter(o["_a"] for o in lot)
        fh, fl = bloc_faq(faq("à " + vn, len(lot)))
        corps = (f'<h1>Appels d\'offres à {e(vn)}</h1><p class="lede">{len(lot)} marchés publics ouverts à {e(vn)} et dans sa province. Mis à jour le {maj_txt}.</p>'
                 f'{kpis(lot)}<div class="cta"><a class="btn p" href="{rel}app/#ville={quote(vn)}">Ouvrir dans l\'appli</a><a class="btn" href="{rel}app/#alertes">🔔 Alerte {e(vn)}</a></div>'
                 f'<h2>Par secteur à {e(vn)}</h2>{chips([(INFO[s]["ico"] + " " + INFO[s]["nom"], f"{rel}marches/{s}/{v}/" if c >= MIN_COMBO else f"{rel}marches/{s}/", c) for s, c in cs.most_common()])}'
                 f'<h2>Marchés ouverts</h2>{liste(lot[:LISTE_MAX], now, rel, "#ville=" + quote(vn), len(lot))}'
                 f'<h2>Acheteurs actifs à {e(vn)}</h2>{chips([(nom_ach[a], f"{rel}acheteurs/{a}/", c) for a, c in ca.most_common(12)])}'
                 f'{prem(rel, "Alerte marchés publics à " + vn)}{fh}{note}')
        ecrire(f"villes/{v}", page(rel, f"Appels d'offres à {vn} : {len(lot)} marchés publics ouverts | {NOM}",
                                   f"{len(lot)} appels d'offres ouverts à {vn} : travaux, fournitures et services. Dates limites, estimations et alertes.",
                                   [("Accueil", ""), ("Villes", "villes/"), (vn, None)], corps, f"villes/{v}/", [fl]))

    # --- acheteurs
    rel = "../"
    ordre = sorted(par_ach, key=lambda a: (-len(par_ach[a]), fold(nom_ach[a])))
    corps = (f'<h1>Acheteurs publics au Maroc</h1><p class="lede">{len(par_ach)} administrations, offices, communes et établissements publics avec des consultations ouvertes. Mis à jour le {maj_txt}.</p>'
             f'{chips([(nom_ach[a], f"{rel}acheteurs/{a}/", len(par_ach[a])) for a in ordre])}{note}')
    ecrire("acheteurs", page(rel, f"Acheteurs publics et leurs appels d'offres | {NOM}", "Tous les acheteurs publics marocains avec des appels d'offres ouverts : ministères, offices, communes, régions, universités.",
                             [("Accueil", ""), ("Acheteurs", None)], corps, "acheteurs/", []))
    for a, lot in par_ach.items():
        rel = "../../"
        an = nom_ach[a]
        cs = Counter(o["_sec"] for o in lot)
        cv = Counter(o["_v"] for o in lot if o["_v"])
        corps = (f'<h1>Appels d\'offres de {e(an)}</h1><p class="lede">{len(lot)} consultation{"s" if len(lot) > 1 else ""} ouverte{"s" if len(lot) > 1 else ""}. Mis à jour le {maj_txt}.</p>'
                 f'{kpis(lot)}<div class="cta"><a class="btn" href="{rel}app/#alertes">🔔 Suivre cet acheteur</a></div>'
                 f'<h2>Secteurs</h2>{chips([(INFO[s]["ico"] + " " + INFO[s]["nom"], f"{rel}marches/{s}/", c) for s, c in cs.most_common()])}'
                 + (f'<h2>Lieux</h2>{chips([(nom_ville[v], f"{rel}villes/{v}/", c) for v, c in cv.most_common(12)])}' if cv else "")
                 + f'<h2>Marchés ouverts</h2>{liste(lot[:80], now, rel, "#q=" + quote(an[:40]), len(lot))}{prem(rel, "Soyez prévenu des prochains marchés de cet acheteur")}{note}')
        ecrire(f"acheteurs/{a}", page(rel, f"{an} : {len(lot)} appel{'s' if len(lot) > 1 else ''} d'offres ouvert{'s' if len(lot) > 1 else ''} | {NOM}",
                                      f"Appels d'offres ouverts de {an} : objets, dates limites, estimations et cautions.",
                                      [("Accueil", ""), ("Acheteurs", "acheteurs/"), (an, None)], corps, f"acheteurs/{a}/", []))

    (out / "marches").mkdir(parents=True, exist_ok=True)
    (out / "marches" / "style.css").write_text(CSS, encoding="utf-8")
    jour = maj.date().isoformat()
    (out / "sitemap.xml").write_text('<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
                                     + f"<url><loc>{SITE_URL}</loc><lastmod>{jour}</lastmod></url>"
                                     + "".join(f"<url><loc>{SITE_URL}{u}</loc><lastmod>{jour}</lastmod></url>" for u in urls) + "</urlset>", encoding="utf-8")
    (out / "robots.txt").write_text(f"User-agent: *\nAllow: /\nSitemap: {SITE_URL}sitemap.xml\n", encoding="utf-8")
    print(f"{fichiers} pages générées ({len(par_sec)} secteurs, {len(par_ville)} villes, {len(par_ach)} acheteurs)", file=sys.stderr)
    return fichiers


if __name__ == "__main__":
    build(Path(sys.argv[1] if len(sys.argv) > 1 else "_site"))
