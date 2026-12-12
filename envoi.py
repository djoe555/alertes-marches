"""Pack Premium : envoi automatique des alertes par e-mail ou par WhatsApp.

Les abonnés sont activés à la main par l'administrateur, dans le secret GitHub `ABONNES`
(jamais dans le dépôt, qui est public). Une ligne par alerte :

    canal:contact | nom de l'alerte | filtres | options

  canal:contact  email:client@exemple.ma   ou   whatsapp:+212600000000
  filtres        le lien « Partager la recherche » de l'appli, ou juste ce qui suit le # :
                 q=rénovation écoles&ville=Meknès&cat=Travaux&mmin=500000
  options        fin=2027-03-31 (fin de l'abonnement) · rappels=7,3,1 · test (reçoit aussi les exemples)

Exemple :
    email:benali.btp@gmail.com | Benali BTP | q=rénovation écoles peinture&ville=Meknès&cat=Travaux | fin=2027-06-30

Chaque matin : nouvelles offres depuis le dernier envoi + rappels de date limite (J-7, J-3, J-1).
Rien n'est envoyé s'il n'y a rien de neuf. L'historique (data/envois.json) ne contient que des
empreintes anonymes et des numéros d'offres publiques, aucun contact.

Les abonnés peuvent aussi venir du Google Sheet (google-apps-script/Code.gs) : les demandes faites
dans l'appli y arrivent, l'admin les approuve d'un clic, et la liste des actifs est lue ici chaque matin.

Secrets GitHub utilisés :
    APPS_SCRIPT_URL, APPS_SCRIPT_TOKEN   le Google Sheet des abonnés (et l'envoi des e-mails via Google)
    ABONNES                       la liste ci-dessus (facultatif, en plus du Google Sheet)
    SMTP_HOST, SMTP_PORT, SMTP_USER, SMTP_PASSWORD, SMTP_FROM     pour l'e-mail (ex. Gmail, Brevo)
    WHATSAPP_TOKEN, WHATSAPP_PHONE_ID, WHATSAPP_TEMPLATE, WHATSAPP_LANG   pour WhatsApp (API Cloud de Meta)
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import smtplib
import sys
import unicodedata
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from html import escape
from pathlib import Path
from urllib.parse import parse_qsl, quote, unquote, urlencode, urlparse

ROOT = Path(__file__).parent
DATA = ROOT / "data"
MAROC = timezone(timedelta(hours=1))
APP_URL = os.environ.get("APP_URL", "https://djoe555.github.io/alertes-marches/app/")


def log(*a):
    print("[envoi]", *a, file=sys.stderr, flush=True)


def fold(s: str) -> str:
    s = (s or "").lower().replace("œ", "oe").replace("’", "'")
    return "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))


def phon(w: str) -> str:
    """Prononciation simplifiée (français) : informatique = informatik, peintur = peinture."""
    w = fold(w)
    if re.search(r"[\u0600-\u06ff]", w):
        return w
    for a, b in [(r"que$", "k"), (r"qu", "k"), (r"ck", "k"), (r"c(?=[aouklrt]|$)", "k"), (r"c(?=[eiy])", "s"), (r"ph", "f"), (r"th", "t"),
                 (r"gu(?=[ei])", "g"), (r"eaux?|aux?", "o"), (r"ai|ei", "e"), (r"y", "i"), (r"(?<!c)h", ""), (r"z", "s"), (r"(.)\1+", r"\1"), (r"(es|e|s|x|t|d)$", "")]:
        w = re.sub(a, b, w)
    return w


def mots(s: str) -> list[str]:
    return [t for t in re.findall(r"[a-z0-9\u0600-\u06ff]+", fold(s)) if len(t) >= 3]


def mask(contact: str) -> str:
    c = contact.split(":", 1)[-1]
    return (c[:2] + "•••" + c[-4:]) if len(c) > 6 else "•••"


def empreinte(ligne: dict) -> str:
    return hashlib.sha256(f"{ligne['canal']}:{ligne['contact']}|{ligne['nom']}".encode()).hexdigest()[:16]


# ---------------------------------------------------------------- lecture des abonnés

def lire_abonnes(texte: str, today) -> list[dict]:
    out = []
    for n, raw in enumerate((texte or "").splitlines(), 1):
        raw = raw.strip()
        if not raw or raw.startswith("#"):
            continue
        parts = [p.strip() for p in raw.split("|")]
        if len(parts) < 3 or ":" not in parts[0]:
            log(f"ligne {n} ignorée (format attendu : canal:contact | nom | filtres | options)")
            continue
        canal, contact = parts[0].split(":", 1)
        canal = canal.strip().lower()
        contact = contact.strip()
        if canal not in ("email", "whatsapp"):
            log(f"ligne {n} : canal inconnu « {canal} »")
            continue
        if canal == "whatsapp":
            contact = re.sub(r"[^\d+]", "", contact)
            if contact.startswith("00"):
                contact = "+" + contact[2:]
            if contact.startswith("0") and len(contact) == 10:
                contact = "+212" + contact[1:]
        filtres = parts[2]
        if "#" in filtres:
            filtres = urlparse(filtres).fragment or filtres.split("#", 1)[1]
        f = dict(parse_qsl(filtres.lstrip("#?"), keep_blank_values=False))
        filtres = urlencode(f, quote_via=quote)
        opts = {"rappels": [7, 3, 1], "fin": None, "test": False}
        for o in (parts[3] if len(parts) > 3 else "").replace(",", " ,").split():
            if o.startswith("fin="):
                try:
                    opts["fin"] = datetime.strptime(o[4:], "%Y-%m-%d").date()
                except ValueError:
                    log(f"ligne {n} : date de fin illisible")
            elif o.startswith("rappels="):
                opts["rappels"] = [int(x) for x in re.findall(r"\d+", o)] or [7, 3, 1]
            elif o == "test":
                opts["test"] = True
        if opts["fin"] and opts["fin"] < today:
            log(f"ligne {n} ({mask(contact)}) : abonnement terminé le {opts['fin']}")
            continue
        out.append({"canal": canal, "contact": contact, "nom": parts[1] or "Mon alerte", "f": f, "filtres": filtres, **opts})
    return out


def abonnes_sheet() -> str:
    """Abonnés actifs du Google Sheet, convertis au format des lignes ABONNES."""
    url, tok = os.environ.get("APPS_SCRIPT_URL"), os.environ.get("APPS_SCRIPT_TOKEN")
    if not (url and tok):
        return ""
    import requests
    try:
        r = requests.get(url, params={"action": "abonnes", "token": tok}, timeout=40)
        d = r.json()
    except Exception as e:
        log(f"Google Sheet illisible : {e!r}")
        return ""
    if not d.get("ok"):
        log(f"Google Sheet : {d.get('err')}")
        return ""
    lignes = []
    for a in d.get("abonnes", []):
        opts = " ".join(x for x in [f"fin={a['fin']}" if a.get("fin") else "", "test" if a.get("test") else ""] if x)
        lignes.append(f"{a['canal']}:{a['contact']} | {str(a['nom']).replace('|', '/')} | {a['filtres']}" + (f" | {opts}" if opts else ""))
    log(f"Google Sheet : {len(lignes)} abonné(s) actif(s)")
    return "\n".join(lignes)


# ---------------------------------------------------------------- mêmes filtres que l'appli

def jours(o: dict, now: datetime) -> int | None:
    if not o.get("date_limite"):
        return None
    return (datetime.fromisoformat(o["date_limite"]).date() - now.date()).days


def num(v) -> float | None:
    s = re.sub(r"[^\d]", "", str(v or ""))
    return float(s) if s else None


def correspond(o: dict, f: dict, now: datetime, sem: dict[str, float] | None, seuil: float) -> bool:
    j = jours(o, now)
    if j is not None and j < 0:
        return False
    if f.get("cat") and o["categorie"] != f["cat"]:
        return False
    if f.get("ville") and o["ville"] != f["ville"]:
        return False
    if f.get("proc") and o["procedure"] != f["proc"]:
        return False
    if f.get("ach") and fold(f["ach"]) not in fold(o["acheteur"]):
        return False
    q = f.get("q", "").strip()
    if q:
        texte = fold(o["objet"] + " " + o["acheteur"] + " " + o.get("reference", ""))
        requete = mots(q)
        sons = {phon(t) for t in mots(texte)}
        exact = all(w in texte or phon(w) in sons for w in requete)
        ia = f.get("ia", "1") != "0"
        if not exact and not (ia and sem is not None and sem.get(o["id"], 0) >= seuil):
            return False
    d = f.get("delai")
    if d:
        if j is None:
            return False
        if d == "31+":
            if j <= 30:
                return False
        elif j > int(d):
            return False
    if f.get("pub", "") != "":
        p = o.get("publie") or o["vu_le"][:10]
        if (now.date() - datetime.fromisoformat(p[:10]).date()).days > int(f["pub"]):
            return False
    mn, mx = num(f.get("mmin")), num(f.get("mmax"))
    if mn and not (o.get("estimation") or 0) >= mn:
        return False
    if mx and not (o.get("estimation") and o["estimation"] <= mx):
        return False
    return True


# ---------------------------------------------------------------- mise en forme

def fdl(o: dict) -> str:
    return datetime.fromisoformat(o["date_limite"]).strftime("%d/%m/%Y à %H:%M") if o.get("date_limite") else "voir le dossier"


def dh(v) -> str:
    return f"{v:,.0f} DH".replace(",", " ") if v else ""


def lien_app(a: dict) -> str:
    return APP_URL + "#" + a["filtres"]


def email_html(a: dict, nouv: list, rap: list, now: datetime, demo: bool) -> str:
    def bloc(o, rappel=False):
        j = jours(o, now)
        tag = (f'<span style="color:#c3261c;font-weight:700">{"Demain" if j == 1 else f"J-{j}"}</span> · ' if rappel else "")
        return (f'<tr><td style="padding:14px 0;border-bottom:1px solid #e2e4de">'
                f'<div style="font:700 16px/1.35 Arial,sans-serif;color:#121512">{tag}{escape(o["objet"])}</div>'
                f'<div style="font:14px/1.5 Arial,sans-serif;color:#5b625c;margin-top:4px">{escape(o["acheteur"])} · {escape(o["ville"])}'
                f'{" · " + dh(o["estimation"]) if o.get("estimation") else ""}</div>'
                f'<div style="font:14px/1.5 Arial,sans-serif;margin-top:4px">Date limite : <b>{fdl(o)}</b>'
                f'{f" ({j} j)" if j is not None and j >= 0 else ""} · <a href="{escape(o["url"])}" style="color:#0b5d36">Dossier officiel</a></div></td></tr>')
    h = [f'<div style="max-width:620px;margin:0 auto;font-family:Arial,sans-serif">',
         f'<div style="background:#0b5d36;color:#fff;padding:18px 20px"><div style="font-size:12px;letter-spacing:.06em;text-transform:uppercase;opacity:.85">Alertes marchés publics</div>'
         f'<div style="font:700 22px/1.2 Arial,sans-serif;margin-top:4px">{escape(a["nom"])}</div><div style="font-size:13px;opacity:.9;margin-top:4px">{now:%d/%m/%Y}</div></div>',
         '<div style="padding:4px 20px 20px;background:#fff">']
    if demo:
        h.append('<p style="background:#fff1b8;padding:10px;font-size:13px">Test : offres d\'exemple, pas de vrais marchés.</p>')
    if nouv:
        h.append(f'<h2 style="font:700 17px Arial,sans-serif;margin:18px 0 0;color:#0b5d36">{len(nouv)} nouvelle{"s" if len(nouv) > 1 else ""} offre{"s" if len(nouv) > 1 else ""}</h2><table width="100%" cellspacing="0">')
        h += [bloc(o) for o in nouv[:40]] + ["</table>"]
    if rap:
        h.append('<h2 style="font:700 17px Arial,sans-serif;margin:22px 0 0;color:#c3261c">Rappel : date limite proche</h2><table width="100%" cellspacing="0">')
        h += [bloc(o, True) for o in rap] + ["</table>"]
    h.append(f'<p style="margin:22px 0 0"><a href="{escape(lien_app(a))}" style="background:#0b5d36;color:#fff;padding:12px 18px;text-decoration:none;font-weight:700;display:inline-block">Voir toutes les offres dans l\'appli</a></p>'
             '<p style="font-size:12px;color:#5b625c;margin-top:18px">Source : portail marocain des marchés publics. Vérifiez toujours le dossier officiel. '
             'Pour ne plus recevoir ces alertes, répondez simplement « STOP ».</p></div></div>')
    return "".join(h)


def email_texte(a: dict, nouv: list, rap: list, now: datetime) -> str:
    L = [f"Alertes marchés publics – {a['nom']} – {now:%d/%m/%Y}", ""]
    if nouv:
        L += [f"{len(nouv)} nouvelle(s) offre(s) :", ""] + [f"- {o['objet']}\n  {o['acheteur']} · {o['ville']} · limite {fdl(o)}\n  {o['url']}" for o in nouv[:40]] + [""]
    if rap:
        L += ["Rappel, date limite proche :", ""] + [f"- J-{jours(o, now)} : {o['objet']} · limite {fdl(o)}\n  {o['url']}" for o in rap] + [""]
    L += [f"Tout voir : {lien_app(a)}", "Pour ne plus recevoir ces alertes, répondez STOP."]
    return "\n".join(L)


def whatsapp_texte(a: dict, nouv: list, rap: list, now: datetime) -> str:
    """Paramètre de modèle WhatsApp : une seule ligne (pas de retour à la ligne), 1 000 caractères max."""
    parts = []
    if nouv:
        parts.append(f"🆕 {len(nouv)} nouvelle(s) : " + " ; ".join(
            f"{k}) {o['objet'][:90]} – {o['ville']}, limite {datetime.fromisoformat(o['date_limite']).strftime('%d/%m') if o.get('date_limite') else '?'}"
            for k, o in enumerate(nouv[:5], 1)) + (f" ; +{len(nouv) - 5} autres" if len(nouv) > 5 else ""))
    if rap:
        parts.append("⏳ Rappels : " + " ; ".join(f"J-{jours(o, now)} {o['objet'][:70]}" for o in rap[:4]))
    txt = f"« {a['nom']} » · " + " · ".join(parts)
    lien = " · Tout voir : " + lien_app(a)
    return (txt[: 1000 - len(lien)] + lien).replace("\n", " ")


# ---------------------------------------------------------------- canaux

def envoyer_email(a: dict, sujet: str, html: str, texte: str) -> None:
    if not os.environ.get("SMTP_HOST") and os.environ.get("APPS_SCRIPT_URL"):
        import requests  # pas de serveur SMTP : envoi par le compte Google du Google Sheet
        r = requests.post(os.environ["APPS_SCRIPT_URL"], data=json.dumps({"action": "envoyer", "token": os.environ.get("APPS_SCRIPT_TOKEN"),
                          "messages": [{"to": a["contact"], "subject": sujet, "html": html, "text": texte}]}), timeout=60)
        d = r.json()
        if not d.get("ok") or not d.get("envoyes"):
            raise RuntimeError(f"Google : {d}")
        return
    host = os.environ["SMTP_HOST"]
    port = int(os.environ.get("SMTP_PORT") or 587)
    msg = EmailMessage()
    msg["Subject"] = sujet
    msg["From"] = os.environ.get("SMTP_FROM") or os.environ["SMTP_USER"]
    msg["To"] = a["contact"]
    msg.set_content(texte)
    msg.add_alternative(html, subtype="html")
    with (smtplib.SMTP_SSL(host, port, timeout=30) if port == 465 else smtplib.SMTP(host, port, timeout=30)) as s:
        if port != 465:
            s.starttls()
        s.login(os.environ["SMTP_USER"], os.environ["SMTP_PASSWORD"])
        s.send_message(msg)


def envoyer_whatsapp(a: dict, texte: str) -> None:
    import requests
    url = f"https://graph.facebook.com/v21.0/{os.environ['WHATSAPP_PHONE_ID']}/messages"
    body = {"messaging_product": "whatsapp", "to": a["contact"].lstrip("+"), "type": "template",
            "template": {"name": os.environ.get("WHATSAPP_TEMPLATE") or "alerte_marches",
                         "language": {"code": os.environ.get("WHATSAPP_LANG") or "fr"},
                         "components": [{"type": "body", "parameters": [{"type": "text", "text": texte}]}]}}
    r = requests.post(url, json=body, headers={"Authorization": f"Bearer {os.environ['WHATSAPP_TOKEN']}"}, timeout=30)
    if r.status_code >= 300:
        raise RuntimeError(f"WhatsApp {r.status_code}: {r.text[:200]}")


# ---------------------------------------------------------------- tournée du matin

def run(payload: dict) -> dict:
    now = datetime.now(MAROC)
    abonnes = lire_abonnes(os.environ.get("ABONNES", "") + "\n" + abonnes_sheet(), now.date())
    bilan = {"abonnes": len(abonnes), "envoyes": 0, "rien_de_neuf": 0, "erreurs": 0, "ignores_demo": 0}
    if not abonnes:
        log("aucun abonné Premium actif (secret ABONNES vide)")
        return bilan
    heures = (payload.get("premium") or {}).get("heures_envoi")
    if heures and now.hour not in heures and not os.environ.get("ENVOI_FORCE"):
        log(f"envois Premium prévus à {', '.join(f'{h} h' for h in heures)} : rien à envoyer à {now.hour} h")
        bilan["hors_horaire"] = True
        return bilan
    etat_p = DATA / "envois.json"
    etat = json.loads(etat_p.read_text(encoding="utf-8")) if etat_p.exists() else {}
    demo = payload.get("demo")
    offres = payload["offres"]
    try:
        import semantique
        seuil = semantique.seuil_requete()
    except Exception:
        semantique, seuil = None, 1.0
    cache_sem: dict[str, dict] = {}
    email_ok = all(os.environ.get(k) for k in ("SMTP_HOST", "SMTP_USER", "SMTP_PASSWORD")) or bool(os.environ.get("APPS_SCRIPT_URL") and os.environ.get("APPS_SCRIPT_TOKEN"))
    wa_ok = all(os.environ.get(k) for k in ("WHATSAPP_TOKEN", "WHATSAPP_PHONE_ID"))

    for a in abonnes:
        cle = empreinte(a)
        if demo and not a["test"]:
            bilan["ignores_demo"] += 1
            continue
        q = a["f"].get("q", "")
        if q and semantique and q not in cache_sem:
            cache_sem[q] = semantique.query_scores(q)
        trouves = [o for o in offres if correspond(o, a["f"], now, cache_sem.get(q), seuil)]
        e = etat.get(cle, {"vus": [], "rappels": []})
        vus, deja_rappel = set(e["vus"]), set(e.get("rappels", []))
        premier = not e["vus"] and not e.get("dernier")
        nouv = [o for o in trouves if o["id"] not in vus]
        rap = [o for o in trouves if o["id"] in vus and jours(o, now) in a["rappels"] and f"{o['id']}@{jours(o, now)}" not in deja_rappel]
        if not nouv and not rap:
            bilan["rien_de_neuf"] += 1
            continue
        nouv.sort(key=lambda o: o.get("date_limite") or "9")
        rap.sort(key=lambda o: o["date_limite"])
        sujet = (f"{'[TEST] ' if demo else ''}{len(nouv)} nouvelle{'s' if len(nouv) > 1 else ''} offre{'s' if len(nouv) > 1 else ''}"
                 + (f" + {len(rap)} rappel{'s' if len(rap) > 1 else ''}" if rap else "") + f" – {a['nom']}")
        if premier:
            sujet = f"{'[TEST] ' if demo else ''}Bienvenue : {len(trouves)} offre{'s' if len(trouves) > 1 else ''} en cours – {a['nom']}"
        try:
            if a["canal"] == "email":
                if not email_ok:
                    raise RuntimeError("secrets SMTP manquants")
                envoyer_email(a, sujet, email_html(a, nouv, rap, now, demo), email_texte(a, nouv, rap, now))
            else:
                if not wa_ok:
                    raise RuntimeError("secrets WhatsApp manquants")
                envoyer_whatsapp(a, whatsapp_texte(a, nouv, rap, now))
        except Exception as ex:
            bilan["erreurs"] += 1
            log(f"{a['canal']} {mask(a['contact'])} « {a['nom']} » : échec – {ex}")
            continue
        bilan["envoyes"] += 1
        log(f"{a['canal']} {mask(a['contact'])} « {a['nom']} » : {len(nouv)} nouvelle(s), {len(rap)} rappel(s)")
        ids_ouverts = {o["id"] for o in offres}
        etat[cle] = {"vus": sorted((vus | {o["id"] for o in trouves}) & ids_ouverts),
                     "rappels": sorted({r for r in deja_rappel if r.split("@")[0] in ids_ouverts} | {f"{o['id']}@{jours(o, now)}" for o in rap}),
                     "dernier": now.isoformat(timespec="seconds")}

    actifs = {empreinte(a) for a in abonnes}
    etat = {k: v for k, v in etat.items() if k in actifs}  # abonnés retirés : on oublie leur historique
    etat_p.write_text(json.dumps(etat, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    log(f"bilan : {bilan}")
    return bilan
