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


def jours_restants(iso: str | None, now: datetime) -> int | None:
    if not iso:
        return None
    return (datetime.fromisoformat(iso).date() - now.date()).days



# ------------------------------------------------------------------ langues, dates, traductions des titres
from i18n_site import LANGS, JOURS, MOIS, t, secteur_nom, procedure  # noqa: E402

try:
    from traduire import cle as cle_trad  # noqa: E402
except Exception:  # requests absent : pas de traduction des titres
    import hashlib

    def cle_trad(texte: str) -> str:
        return hashlib.sha1(re.sub(r"\s+", " ", texte.strip().lower()).encode()).hexdigest()[:16]

TRAD: dict = {}


def objet(o: dict, lg: str) -> str:
    txt = o.get("objet") or ""
    if lg == "fr" or not txt:
        return txt
    return (TRAD.get(cle_trad(txt.strip())) or {}).get(lg) or txt


def date_txt(d: datetime, lg: str, jour=True) -> str:
    j = f"{JOURS[lg][d.weekday()]} " if jour else ""
    if lg == "en":
        return f"{j}{MOIS[lg][d.month - 1]} {d.day}, {d.year} {t(lg, 'at')} {d:%H:%M}"
    return f"{j}{d.day} {MOIS[lg][d.month - 1]} {d.year} {t(lg, 'at')} {d:%H:%M}"


def date_iso(iso, lg):
    return date_txt(datetime.fromisoformat(iso), lg) if iso else "—"


def nb(n: int, lg: str) -> str:
    return f"{n:,}".replace(",", " " if lg in ("fr", "es") else ",") if n >= 10000 else str(n)


def chips(items: list[tuple[str, str, int]]) -> str:
    return '<div class="chips">' + "".join(f'<a href="{u}">{e(n)} <span>{c}</span></a>' for n, u, c in items) + "</div>"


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

.lang{min-height:38px;border:1px solid #d5dce6;border-radius:10px;background:#fff;padding:0 6px;font:inherit;font-size:14px;font-weight:600;color:#12325b;margin-inline-start:6px}
[dir=rtl] body,[dir=rtl] .search input{font-family:"IBM Plex Sans Arabic","IBM Plex Sans",system-ui,sans-serif}
.gveil{position:fixed;inset:34vh 0 0 0;z-index:40;backdrop-filter:blur(7px);-webkit-backdrop-filter:blur(7px);background:linear-gradient(to bottom,rgba(244,246,249,0),rgba(244,246,249,.75) 22%,rgba(244,246,249,.94));animation:gf .25s ease-out}
.gcard{position:fixed;z-index:41;inset-inline:0;bottom:0;margin:0 auto;max-width:520px;background:#fff;border-radius:22px 22px 0 0;box-shadow:0 -10px 40px rgba(13,27,46,.18);padding:24px 22px calc(26px + env(safe-area-inset-bottom));text-align:center;animation:gu .3s ease-out}
.gcard i{display:inline-grid;place-items:center;width:52px;height:52px;border-radius:15px;background:#12325b;color:#fff;font-style:normal;font-size:24px;margin-bottom:8px}
.gcard h2{margin:6px 0 8px;font-size:21px}.gcard p{margin:0 0 18px;color:#3d4b5f}
.gcard .btn{width:100%;justify-content:center;margin-top:8px}
@media(min-width:700px){.gcard{bottom:6vh;border-radius:22px}}
@keyframes gf{from{opacity:0}to{opacity:1}}@keyframes gu{from{transform:translateY(40px);opacity:0}to{transform:none;opacity:1}}
body.gated{overflow:hidden}
.brand,nav.top a{white-space:nowrap}
@media(max-width:640px){header .w{gap:8px}.brand{font-size:15.5px;gap:7px}.brand i{width:30px;height:30px}nav.top a.app{padding:8px 11px;font-size:14px}.lang{max-width:92px;font-size:13px}}
@media(max-width:430px){.brand span{display:none}}
"""

SITE_JS = r"""(function(){
var d=document.documentElement,lg=d.getAttribute("lang").slice(0,2),S=null,app=d.dataset.app;
try{S=localStorage.getItem("am-session")}catch(e){}
// langue : le choix est gardé (aussi pour l'appli) ; on suit le dernier choix sur toutes les pages
var sel=document.querySelector("select.lang");
if(sel)sel.onchange=function(){var o=sel.options[sel.selectedIndex];try{localStorage.setItem("am-lang",o.value)}catch(e){}location.href=o.dataset.href};
try{var w=localStorage.getItem("am-lang");if(w&&w!==lg&&sel){var o=sel.querySelector('option[value="'+w+'"]');if(o&&o.dataset.href)location.replace(o.dataset.href)}}catch(e){}
if(S)return;
// sans compte : tout clic ouvre l'invitation (seul le choix de la langue reste libre)
var G=JSON.parse(d.dataset.gate);
function gate(cible){if(document.querySelector(".gcard"))return;try{sessionStorage.setItem("am-retour",cible||location.href)}catch(e){}
 document.body.classList.add("gated");
 var v=document.createElement("div");v.className="gveil";
 var c=document.createElement("div");c.className="gcard";c.setAttribute("role","dialog");c.setAttribute("aria-modal","true");
 c.innerHTML='<i>📑</i><h2></h2><p></p><a class="btn g" data-ok href="'+app+'#inscription"></a><a class="btn" data-ok href="'+app+'#connexion"></a>';
 c.querySelector("h2").textContent=G.t;c.querySelector("p").textContent=G.s;var b=c.querySelectorAll("a");b[0].textContent=G.c;b[1].textContent=G.l;
 document.body.appendChild(v);document.body.appendChild(c);window.scrollTo({top:0,behavior:"smooth"});b[0].focus()}
document.addEventListener("click",function(e){var a=e.target.closest("a,button,summary,input,select,label");if(!a||a.closest(".gcard")||a.matches("select.lang"))return;
 if(a.matches("input[type=search],input[type=text]"))return;
 e.preventDefault();e.stopPropagation();gate(a.href)},true);
document.addEventListener("submit",function(e){e.preventDefault();var q=e.target.q;gate(app+(q&&q.value?"#q="+encodeURIComponent(q.value):""))},true);
document.addEventListener("keydown",function(e){if(e.key==="Enter"&&e.target.closest("a,summary"))e.preventDefault()},true);
})();"""


def html_page(lg: str, chemin: str, rel: str, titre: str, desc: str, crumb: list, corps: str, ld: list, footer: str) -> str:
    """chemin : adresse de la page sans préfixe de langue ('' = accueil, 'marches/x/'…)."""
    L = LANGS[lg]
    base = rel + L["pre"]
    url = SITE_URL + L["pre"] + chemin
    alt = "".join(f'<link rel="alternate" hreflang="{LANGS[x]["html"][:2]}" href="{SITE_URL}{LANGS[x]["pre"]}{chemin}">' for x in LANGS)
    alt += f'<link rel="alternate" hreflang="x-default" href="{SITE_URL}{chemin}">'
    opts = "".join(f'<option value="{x}" data-href="{rel}{LANGS[x]["pre"]}{chemin}"{" selected" if x == lg else ""}>{LANGS[x]["nom"]}</option>' for x in LANGS)
    cr = " › ".join(f'<a href="{base}{u}">{e(n)}</a>' if u is not None else e(n) for n, u in crumb)
    ld_crumb = {"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": [
        {"@type": "ListItem", "position": i + 1, "name": n, **({"item": SITE_URL + L["pre"] + u} if u is not None else {})}
        for i, (n, u) in enumerate(crumb)]}
    scripts = "".join(f'<script type="application/ld+json">{json.dumps(x, ensure_ascii=False)}</script>' for x in [ld_crumb, *ld])
    gate = json.dumps({k: t(lg, "g_" + k) for k in ("t", "s", "c", "l")}, ensure_ascii=False)
    return f"""<!DOCTYPE html>
<html lang="{L['html']}" dir="{L['dir']}" data-app="{rel}app/" data-gate='{e(gate)}'><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{e(titre)} | {NOM}</title><meta name="description" content="{e(desc)}">
<link rel="canonical" href="{url}">{alt}<meta name="robots" content="index,follow">
<meta property="og:type" content="website"><meta property="og:locale" content="{L['og']}"><meta property="og:site_name" content="{NOM}">
<meta property="og:title" content="{e(titre)}"><meta property="og:description" content="{e(desc)}"><meta property="og:url" content="{url}">
<meta property="og:image" content="{SITE_URL}app/icon-512.png"><meta name="twitter:card" content="summary">
<meta name="theme-color" content="#12325b"><link rel="icon" href="{rel}app/icon-192.png">
<link rel="preconnect" href="https://fonts.googleapis.com"><link href="https://fonts.googleapis.com/css2?family=IBM+Plex+Sans:wght@400;600;700&family=IBM+Plex+Sans+Arabic:wght@400;600;700&display=swap" rel="stylesheet">
<link rel="stylesheet" href="{rel}site.css">{scripts}<script src="{rel}site.js" defer></script></head><body>
<header><div class="w"><a class="brand" href="{base}"><i>📑</i><span>Alertes <b>Marchés</b></span></a>
<nav class="top"><a href="{base}marches/">{t(lg, 'sectors')}</a><a href="{base}villes/">{t(lg, 'cities')}</a><a href="{base}acheteurs/">{t(lg, 'buyers')}</a><a href="{base}#premium">{t(lg, 'premium')}</a><a class="app" href="{rel}app/#connexion">{t(lg, 'login')}</a></nav>
<select class="lang" aria-label="{t(lg, 'lang')}">{opts}</select></div></header>
<main class="w">{'<div class="crumb">' + cr + '</div>' if len(crumb) > 1 else ''}{corps}</main>
{footer}</body></html>"""


# ------------------------------------------------------------------ génération
def build(out: Path) -> int:
    global TRAD
    d = json.loads((ROOT / "data" / "offres.json").read_text(encoding="utf-8"))
    tp = ROOT / "data" / "traductions.json"
    TRAD = json.loads(tp.read_text(encoding="utf-8")) if tp.exists() else {}
    now = datetime.now(MAROC)
    maj = datetime.fromisoformat(d["genere_le"]) if d.get("genere_le") else now
    offres = [o for o in d["offres"] if (jours_restants(o.get("date_limite"), now) or 0) >= 0]
    for o in offres:
        o["_sec"] = secteur(o)
        o["_v"] = slug(o["ville"]) if o.get("ville") and o["ville"] != "Autre" else ""
        o["_a"] = slug(o.get("acheteur") or "")
    offres.sort(key=lambda o: o.get("date_limite") or "9")
    demo = d.get("demo")

    par_sec, par_ville, par_ach = defaultdict(list), defaultdict(list), defaultdict(list)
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
    villes_tri = sorted(par_ville, key=lambda v: -len(par_ville[v]))
    ach_tri = sorted(par_ach, key=lambda a: -len(par_ach[a]))
    prix = str((d.get("premium") or {}).get("prix") or "")
    urls: list[str] = []
    n_fichiers = 0

    for lg in LANGS:
        pre = LANGS[lg]["pre"]
        maj_txt = date_txt(maj, lg, jour=False)

        def sn(k):
            return secteur_nom(k, lg)

        def carte(o):
            j = jours_restants(o.get("date_limite"), now)
            reste = "" if j is None else (" · " + t(lg, "today") if j == 0 else f" · J-{j}")
            est, cau = montant(o.get("estimation")), montant(o.get("caution"))
            lieu = o.get("ville") if o.get("ville") != "Autre" else (o.get("lieu") or "Maroc")[:60]
            pr = procedure(o.get("procedure") or "", lg)
            l_pr = f"<span>{e(pr)}</span>" if pr else ""
            l_est = f'<span>{t(lg, "estimate")} : <b>{est}</b></span>' if est else ""
            l_cau = f'<span>{t(lg, "bond")} : <b>{cau}</b></span>' if cau else ""
            l_ref = f'<span class="m">{t(lg, "ref")} {e(o.get("reference"))}</span>' if o.get("reference") else ""
            urg = " s" if j is not None and j <= 3 else ""
            return (f'<li class="card{urg}"><h3>{e(objet(o, lg) or "—")}</h3>'
                    f'<div class="m">{e(joli_nom(o.get("acheteur")))} · 📍 {e(lieu)}</div>'
                    f'<div class="row"><span class="tag">{INFO[o["_sec"]]["ico"]} {e(sn(o["_sec"]))}</span><span class="tag o">{t(lg, "open")}</span>{l_pr}</div>'
                    f'<div class="row"><span>{t(lg, "deadline")} : <span class="dl">{e(date_iso(o.get("date_limite"), lg))}{reste}</span></span></div>'
                    f'<div class="row">{l_est}{l_cau}{l_ref}</div>'
                    f'<div class="act"><a href="{e(o.get("url"))}" target="_blank" rel="noopener nofollow">{t(lg, "official")}</a></div></li>')

        def liste(lot, rel, lien_app, total):
            if not lot:
                return f'<div class="box">{t(lg, "none")}</div>'
            plus = (f'<p class="more"><a class="btn p" href="{rel}app/{lien_app}">{t(lg, "see_all_app", total)}</a></p>' if total > len(lot) else "")
            return f'<ol class="list">{"".join(carte(o) for o in lot)}</ol>{plus}'

        def hubs(compte, base, actif=None):
            return '<div class="hubs">' + "".join(
                f'<a href="{base}marches/{k}/"{" class=on" if k == actif else ""}><i>{INFO[k]["ico"]}</i><div><b>{e(sn(k))}</b><span>{t(lg, "open_n", compte[k])}</span></div></a>'
                for k, _ in compte.most_common() if compte[k]) + "</div>"

        def kpis(lot):
            soon = sum(1 for o in lot if 0 <= (jours_restants(o.get("date_limite"), now) if o.get("date_limite") else 99) <= 3)
            neuf = sum(1 for o in lot if o.get("vu_le", "")[:10] == now.date().isoformat())
            return (f'<div class="kpi"><div><b>{nb(len(lot), lg)}</b><span>{t(lg, "k_open")}</span></div><div class="g"><b>{nb(neuf, lg)}</b><span>{t(lg, "k_new")}</span></div>'
                    f'<div class="r"><b>{soon}</b><span>{t(lg, "k_soon")}</span></div><div><b>{len({o["_a"] for o in lot})}</b><span>{t(lg, "k_buyers")}</span></div></div>')

        def faq(nom, n):
            q = t(lg, "faq", nom, n)
            htm = f'<h2>{t(lg, "faq_h")}</h2>' + "".join(f"<details><summary>{e(a)}</summary><p>{e(b)}</p></details>" for a, b in q)
            return htm, {"@context": "https://schema.org", "@type": "FAQPage", "mainEntity": [
                {"@type": "Question", "name": a, "acceptedAnswer": {"@type": "Answer", "text": b}} for a, b in q]}

        def prem(rel, txt):
            return (f'<div class="prem"><div><b>⭐ {e(txt)}</b><span>{t(lg, "prem_s")}</span></div>'
                    f'<a class="btn g" href="{rel}app/#alertes">{t(lg, "prem_btn")}</a></div>')

        note = (f'<p class="note">{t(lg, "note")}' + (f' {t(lg, "note_tr")}' if lg != "fr" else "")
                + (" <b>Demo.</b>" if demo else "") + "</p>")
        docs = f'<h2>{t(lg, "docs_h")}</h2><div class="box"><ul>' + "".join(f"<li>{e(x)}</li>" for x in t(lg, "docs")) + "</ul></div>"

        def ecrire(chemin, titre, desc, crumb, corps, ld):
            nonlocal n_fichiers
            prof = (1 if pre else 0) + chemin.count("/")
            rel = "../" * prof
            base = rel + pre
            footer = ('<footer><div class="w"><div class="fcols">'
                      f'<div><h4>{t(lg, "sectors")}</h4><ul>' + "".join(f'<li><a href="{base}marches/{k}/">{e(sn(k))}</a></li>' for k, _ in c_sec.most_common(8)) + '</ul></div>'
                      f'<div><h4>{t(lg, "cities")}</h4><ul>' + "".join(f'<li><a href="{base}villes/{v}/">{e(nom_ville[v])}</a></li>' for v in villes_tri[:8]) + '</ul></div>'
                      f'<div><h4>{t(lg, "f_explore")}</h4><ul><li><a href="{rel}app/">{t(lg, "f_app")}</a></li><li><a href="{base}#premium">{t(lg, "f_pack")}</a></li>'
                      f'<li><a href="{base}marches/">{t(lg, "sectors")}</a></li><li><a href="{base}villes/">{t(lg, "cities")}</a></li><li><a href="{base}acheteurs/">{t(lg, "buyers")}</a></li></ul></div>'
                      f'<div><h4>{t(lg, "f_know")}</h4><p>{t(lg, "f_know_t")}</p></div></div></div></footer>')
            htm = html_page(lg, chemin, rel, titre, desc, crumb, corps(rel, base), ld, footer)
            p = out / pre / chemin / "index.html"
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(htm, encoding="utf-8")
            urls.append(pre + chemin)
            n_fichiers += 1

        H = [(t(lg, "home"), "")]

        # --- accueil
        neuves = sorted([o for o in offres if o.get("vu_le", "")[:10] == now.date().isoformat()], key=lambda o: o.get("vu_le", ""), reverse=True)
        if len(neuves) >= len(offres) * 0.8:
            neuves = sorted(offres, key=lambda o: o.get("publie") or "", reverse=True)
        fh, fl = faq(t(lg, "faq_pub"), len(offres))
        prix_txt = prix if prix and "définir" not in prix else t(lg, "on_request")
        plans = [(t(lg, "free"), "0 DH", t(lg, "free_li"), False), ("Premium", prix_txt, t(lg, "prem_li"), True)]

        def c_home(rel, base):
            return (f'<section class="hero"><h1>{t(lg, "h1_home")}</h1><p class="lede">{t(lg, "lede_home", nb(len(offres), lg))}</p>'
                    f'<form class="search" action="{rel}app/"><input name="q" type="search" placeholder="{e(t(lg, "search_ph"))}" aria-label="{e(t(lg, "search"))}"><button class="btn p">{t(lg, "search")}</button></form>'
                    f'<div class="cta"><a class="btn g" href="{rel}app/#inscription">{t(lg, "signup_free")}</a><a class="btn" href="#premium">{t(lg, "see_premium")}</a></div></section>'
                    f'{kpis(offres)}<h2>{t(lg, "by_sector")}</h2>{hubs(c_sec, base)}<p class="more"><a href="{base}marches/">{t(lg, "all_sectors")}</a></p>'
                    f'<h2>{t(lg, "latest")}</h2>{liste(neuves[:6], rel, "#pub=0", len(neuves))}'
                    f'<h2>{t(lg, "closing")}</h2>{liste(offres[:6], rel, "#delai=3", len(offres))}'
                    f'<h2>{t(lg, "how")}</h2><div class="steps">' + "".join(f'<div class="box"><i>{a}</i><b>{e(b)}</b><p>{e(c)}</p></div>' for a, b, c in t(lg, "steps")) + '</div>'
                    f'<h2>{t(lg, "by_city")}</h2>{chips([(nom_ville[v], f"{base}villes/{v}/", len(par_ville[v])) for v in villes_tri[:24]])}<p class="more"><a href="{base}villes/">{t(lg, "all_cities")}</a></p>'
                    f'<h2>{t(lg, "top_buyers")}</h2>{chips([(nom_ach[a], f"{base}acheteurs/{a}/", len(par_ach[a])) for a in ach_tri[:12]])}<p class="more"><a href="{base}acheteurs/">{t(lg, "all_buyers")}</a></p>'
                    f'<h2 id="premium">{t(lg, "plans")}</h2><div class="plans">' + "".join(
                        f'<div class="plan{" on" if hot else ""}"><b>{e(n)}</b><div class="px">{e(px)}</div><ul>' + "".join(f"<li>✓ {e(x)}</li>" for x in li) + "</ul>"
                        + (f'<a class="btn g" href="{rel}app/#premium">{t(lg, "ask_premium")}</a>' if hot else f'<a class="btn" href="{rel}app/#inscription">{t(lg, "start_free")}</a>') + "</div>"
                        for n, px, li, hot in plans) + f'</div>{docs}{fh}{note}'
                    '<script>if(/=/.test(location.hash)||location.hash==="#alertes")location.replace(document.documentElement.dataset.app+location.hash);'
                    'else if(matchMedia("(display-mode: standalone)").matches||navigator.standalone)location.replace(document.documentElement.dataset.app)</script>')
        site_ld = {"@context": "https://schema.org", "@type": "WebSite", "name": NOM, "url": SITE_URL + pre, "inLanguage": LANGS[lg]["html"],
                   "potentialAction": {"@type": "SearchAction", "target": SITE_URL + "app/#q={search_term_string}", "query-input": "required name=search_term_string"}}
        ecrire("", t(lg, "t_home", len(offres)), t(lg, "d_home", len(offres)), [(t(lg, "home"), None)], c_home, [fl, site_ld])

        # --- index des secteurs
        fh, fl = faq(t(lg, "faq_pub"), len(offres))
        ecrire("marches/", t(lg, "t_all", len(offres)), t(lg, "d_home", len(offres)), H + [(t(lg, "sectors"), None)],
               lambda rel, base: (f'<h1>{t(lg, "h1_all")}</h1><p class="lede">{t(lg, "lede_all", maj_txt)}</p>{kpis(offres)}'
                                  f'<div class="cta"><a class="btn p" href="{rel}app/">{t(lg, "ai")}</a><a class="btn" href="{rel}app/#alertes">{t(lg, "alert")}</a></div>'
                                  f'<h2>{t(lg, "by_sector")}</h2>{hubs(c_sec, base)}<h2>{t(lg, "closing")}</h2>{liste(offres[:12], rel, "#delai=3", len(offres))}'
                                  f'<h2>{t(lg, "by_city")}</h2>{chips([(nom_ville[v], f"{base}villes/{v}/", len(par_ville[v])) for v in villes_tri[:40]])}'
                                  f'<p class="more"><a href="{base}villes/">{t(lg, "all_cities")}</a></p>'
                                  f'<h2>{t(lg, "top_buyers")}</h2>{chips([(nom_ach[a], f"{base}acheteurs/{a}/", len(par_ach[a])) for a in ach_tri[:12]])}'
                                  f'<p class="more"><a href="{base}acheteurs/">{t(lg, "all_buyers")}</a></p>{prem(rel, t(lg, "prem_t"))}{docs}{fh}{note}'), [fl])

        # --- secteurs et secteur × ville
        for k, lot in par_sec.items():
            nom = sn(k)
            cv = Counter(o["_v"] for o in lot if o["_v"])
            ca = Counter(o["_a"] for o in lot if o["_a"])
            fh, fl = faq(nom, len(lot))
            app = f"#cat={quote(lot[0]['categorie'])}" if len({o['categorie'] for o in lot}) == 1 else ""

            def c_sec_page(rel, base, k=k, lot=lot, nom=nom, cv=cv, ca=ca, fh=fh, app=app):
                return (f'<h1>{e(t(lg, "h1_sec", nom))}</h1><p class="lede">{e(t(lg, "lede_sec", len(lot), nom, maj_txt))}</p>{kpis(lot)}'
                        f'<div class="cta"><a class="btn p" href="#liste">{t(lg, "see_n", len(lot))}</a><a class="btn" href="{rel}app/#alertes">{e(t(lg, "alert_x", nom))}</a></div>'
                        f'<h2>{t(lg, "other_sectors")}</h2>{hubs(c_sec, base, k)}<h2 id="liste">{e(t(lg, "open_x", nom))}</h2>{liste(lot[:LISTE_MAX], rel, app, len(lot))}'
                        f'<h2>{t(lg, "active_cities")}</h2>{chips([(nom_ville[v], f"{base}marches/{k}/{v}/" if c >= MIN_COMBO else f"{base}villes/{v}/", c) for v, c in cv.most_common(60)])}'
                        f'<h2>{t(lg, "active_buyers")}</h2>{chips([(nom_ach[a], f"{base}acheteurs/{a}/", c) for a, c in ca.most_common(10)])}'
                        f'{prem(rel, t(lg, "prem_sec", nom))}{docs}{fh}{note}')
            ecrire(f"marches/{k}/", t(lg, "t_sec", nom, len(lot)), t(lg, "d_sec", nom, len(lot)),
                   H + [(t(lg, "sectors"), "marches/"), (nom, None)], c_sec_page, [fl])
            for v, c in cv.items():
                if c < MIN_COMBO:
                    continue
                sous = [o for o in lot if o["_v"] == v]
                vn = nom_ville[v]

                def c_combo(rel, base, k=k, nom=nom, sous=sous, v=v, vn=vn):
                    return (f'<h1>{e(t(lg, "h1_secv", nom, vn))}</h1><p class="lede">{e(t(lg, "lede_secv", len(sous), nom, vn, maj_txt))}</p>{kpis(sous)}'
                            f'<div class="cta"><a class="btn p" href="{rel}app/#ville={quote(vn)}">{t(lg, "open_app")}</a><a class="btn" href="{base}marches/{k}/">{e(t(lg, "whole_sector", nom))}</a></div>'
                            f'<h2>{t(lg, "open_list")}</h2>{liste(sous[:LISTE_MAX], rel, "#ville=" + quote(vn), len(sous))}'
                            f'<h2>{e(t(lg, "other_sec_in", vn))}</h2>{hubs(Counter(o["_sec"] for o in par_ville[v]), base, k)}{prem(rel, t(lg, "prem_secv", nom, vn))}{note}')
                ecrire(f"marches/{k}/{v}/", t(lg, "t_secv", nom, vn, len(sous)), t(lg, "d_sec", nom, len(sous)),
                       H + [(t(lg, "sectors"), "marches/"), (nom, f"marches/{k}/"), (vn, None)], c_combo, [])

        # --- villes
        ordre_v = sorted(par_ville, key=lambda v: fold(nom_ville[v]))
        ecrire("villes/", t(lg, "t_cities"), t(lg, "d_cities"), H + [(t(lg, "cities"), None)],
               lambda rel, base: (f'<h1>{t(lg, "h1_cities")}</h1><p class="lede">{t(lg, "lede_cities", len(par_ville), maj_txt)}</p>'
                                  f'{chips([(nom_ville[v], f"{base}villes/{v}/", len(par_ville[v])) for v in ordre_v])}{prem(rel, t(lg, "prem_city"))}{note}'), [])
        for v, lot in par_ville.items():
            vn = nom_ville[v]
            cs = Counter(o["_sec"] for o in lot)
            ca = Counter(o["_a"] for o in lot)
            fh, fl = faq(t(lg, "faq_in", vn), len(lot))

            def c_ville(rel, base, v=v, vn=vn, lot=lot, cs=cs, ca=ca, fh=fh):
                return (f'<h1>{e(t(lg, "h1_city", vn))}</h1><p class="lede">{e(t(lg, "lede_city", len(lot), vn, maj_txt))}</p>{kpis(lot)}'
                        f'<div class="cta"><a class="btn p" href="{rel}app/#ville={quote(vn)}">{t(lg, "open_app")}</a><a class="btn" href="{rel}app/#alertes">{e(t(lg, "alert_x", vn))}</a></div>'
                        f'<h2>{e(t(lg, "by_sector_in", vn))}</h2>{chips([(INFO[s]["ico"] + " " + sn(s), f"{base}marches/{s}/{v}/" if c >= MIN_COMBO else f"{base}marches/{s}/", c) for s, c in cs.most_common()])}'
                        f'<h2>{t(lg, "open_list")}</h2>{liste(lot[:LISTE_MAX], rel, "#ville=" + quote(vn), len(lot))}'
                        f'<h2>{e(t(lg, "buyers_in", vn))}</h2>{chips([(nom_ach[a], f"{base}acheteurs/{a}/", c) for a, c in ca.most_common(12)])}'
                        f'{prem(rel, t(lg, "prem_cityx", vn))}{fh}{note}')
            ecrire(f"villes/{v}/", t(lg, "t_city", vn, len(lot)), t(lg, "d_city", vn, len(lot)), H + [(t(lg, "cities"), "villes/"), (vn, None)], c_ville, [fl])

        # --- acheteurs
        ordre_a = sorted(par_ach, key=lambda a: (-len(par_ach[a]), fold(nom_ach[a])))
        ecrire("acheteurs/", t(lg, "t_buyers"), t(lg, "d_buyers"), H + [(t(lg, "buyers"), None)],
               lambda rel, base: (f'<h1>{t(lg, "h1_buyers")}</h1><p class="lede">{t(lg, "lede_buyers", len(par_ach), maj_txt)}</p>'
                                  f'{chips([(nom_ach[a], f"{base}acheteurs/{a}/", len(par_ach[a])) for a in ordre_a])}{note}'), [])
        for a, lot in par_ach.items():
            an = nom_ach[a]
            cs = Counter(o["_sec"] for o in lot)
            cv = Counter(o["_v"] for o in lot if o["_v"])

            def c_ach(rel, base, an=an, lot=lot, cs=cs, cv=cv):
                return (f'<h1>{e(t(lg, "h1_buyer", an))}</h1><p class="lede">{e(t(lg, "lede_buyer", len(lot), maj_txt))}</p>{kpis(lot)}'
                        f'<div class="cta"><a class="btn" href="{rel}app/#alertes">{t(lg, "follow")}</a></div>'
                        f'<h2>{t(lg, "sectors")}</h2>{chips([(INFO[s]["ico"] + " " + sn(s), f"{base}marches/{s}/", c) for s, c in cs.most_common()])}'
                        + (f'<h2>{t(lg, "places")}</h2>{chips([(nom_ville[v], f"{base}villes/{v}/", c) for v, c in cv.most_common(12)])}' if cv else "")
                        + f'<h2>{t(lg, "open_list")}</h2>{liste(lot[:80], rel, "#q=" + quote(an[:40]), len(lot))}{prem(rel, t(lg, "prem_buyer"))}{note}')
            ecrire(f"acheteurs/{a}/", t(lg, "t_buyer", an, len(lot)), t(lg, "d_buyer", an), H + [(t(lg, "buyers"), "acheteurs/"), (an, None)], c_ach, [])

    (out / "site.css").write_text(CSS, encoding="utf-8")
    (out / "site.js").write_text(SITE_JS, encoding="utf-8")
    jour = maj.date().isoformat()
    (out / "sitemap.xml").write_text('<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
                                     + "".join(f"<url><loc>{SITE_URL}{u}</loc><lastmod>{jour}</lastmod></url>" for u in urls) + "</urlset>", encoding="utf-8")
    (out / "robots.txt").write_text(f"User-agent: *\nAllow: /\nSitemap: {SITE_URL}sitemap.xml\n", encoding="utf-8")
    print(f"{n_fichiers} pages générées en {len(LANGS)} langues ({len(par_sec)} secteurs, {len(par_ville)} villes, {len(par_ach)} acheteurs, "
          f"{len(TRAD)} titres traduits)", file=sys.stderr)
    return n_fichiers


if __name__ == "__main__":
    build(Path(sys.argv[1] if len(sys.argv) > 1 else "_site"))
