# Alertes marchés publics

Tous les appels d'offres publics du Maroc, avec recherche par mots, ville, catégorie, procédure,
acheteur, montant, date de publication et date limite. Alertes enregistrées sur le téléphone,
messages WhatsApp prêts à envoyer (nouvelles offres + rappels J-7, J-3, J-1), ajout au calendrier.

- Appli : https://djoe555.github.io/alertes-marches/
- Installable sur **Android** (bouton « Installer ») et **iPhone** (Partager › Sur l'écran d'accueil).

## Source des données

Le portail [marchespublics.gov.ma](https://www.marchespublics.gov.ma) bloque les accès automatiques depuis
des serveurs (HTTP 433). La collecte est donc **en pause** (`config.json › source.actif = false`) et l'appli
affiche des exemples réalistes. Une demande d'autorisation est en cours auprès de la TGR ; dès l'accord,
passer `actif` à `true` suffit.

## Profils de clients

`profils.json` : un bloc par client (mots, villes, catégories, rappels). Chaque matin à 7 h 17,
le message WhatsApp de chaque profil est préparé dans l'onglet « Messages ».

## Lancer à la main

```bash
pip install -r requirements.txt
python alertes.py --demo
```

## Recherche IA

Chaque matin, le modèle multilingue `paraphrase-multilingual-MiniLM-L12-v2` (français, arabe, anglais…)
calcule le sens de chaque offre et de chaque mot (`semantique.py`). L'appli s'en sert pour chercher par le sens,
instantanément et hors connexion : « ordinateur » trouve aussi « matériel informatique », « PC », « حاسوب ».
Chaque offre affiche aussi ses **offres similaires**.

## Pack Premium (alertes automatiques par e-mail ou WhatsApp)

1. Le client crée son alerte dans l'appli (onglet « Mes alertes »), puis touche **⭐ Recevoir automatiquement**,
   choisit e-mail ou WhatsApp et envoie sa demande.
2. L'administrateur prépare la ligne sur **https://djoe555.github.io/alertes-marches/admin.html**
   et l'ajoute au secret GitHub `ABONNES` (une ligne par abonné, jamais dans le dépôt public) :
   `email:client@exemple.ma | Benali BTP | q=rénovation écoles&ville=Meknès | fin=2027-06-30`
3. Chaque matin, `envoi.py` envoie les nouvelles offres et les rappels J-7/J-3/J-1. Rien n'est envoyé s'il n'y a rien de neuf.
   Tant que l'appli tourne sur des exemples, seuls les abonnés marqués `test` reçoivent un envoi.

Secrets à créer (Settings › Secrets and variables › Actions) :

| Secret | Exemple |
|---|---|
| `ABONNES` | la liste des abonnés |
| `SMTP_HOST`, `SMTP_PORT` | `smtp.gmail.com`, `587` (ou Brevo : `smtp-relay.brevo.com`, `587`) |
| `SMTP_USER`, `SMTP_PASSWORD` | adresse et mot de passe d'application |
| `SMTP_FROM` | `Alertes marchés <ton.adresse@gmail.com>` |
| `WHATSAPP_TOKEN`, `WHATSAPP_PHONE_ID` | API WhatsApp Cloud de Meta (facultatif) |
| `WHATSAPP_TEMPLATE`, `WHATSAPP_LANG` | nom du modèle approuvé (ex. `alerte_marches`), `fr` |

Modèle WhatsApp à faire approuver par Meta (catégorie « Utilité »), avec un seul paramètre :
« Bonjour, voici vos alertes marchés publics : {{1}} »

Pour le bouton « Demander l'activation », renseigner `config.json › premium.admin_whatsapp` (ex. `212600000000`)
ou `premium.admin_email`.
