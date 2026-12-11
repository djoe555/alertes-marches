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
