# Alertes marchés publics

Chaque matin à 7 h 17 (heure du Maroc), un robot lit les appels d'offres en cours sur
[marchespublics.gov.ma](https://www.marchespublics.gov.ma), garde ceux d'**un métier** et d'**une ville**,
et prépare le message WhatsApp du jour.

Site : https://djoe555.github.io/alertes-marches/

## Changer de métier ou de ville

Modifie `config.json` :

- `metier` et `ville` : ce qui s'affiche dans le titre et le message ;
- `mots_metier` : les mots à chercher dans l'objet du marché ;
- `mots_ville` : les villes et communes à accepter (français et arabe).

## Lancer à la main

```bash
pip install -r requirements.txt
python alertes.py --demo   # exemples, sans réseau
python alertes.py          # vraie collecte
```

## Règles

- Accès poli : quelques pages par jour, 4 secondes de pause entre deux pages.
- Uniquement des avis publics ; aucune donnée personnelle.
- Le service vend le tri et l'alerte : il renvoie toujours vers le dossier officiel.
