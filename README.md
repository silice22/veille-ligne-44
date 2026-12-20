# Veille Ligne 44 — collecteur + API + alertes, version SANS CLÉ

Veille de la ligne 44 TER Nouvelle-Aquitaine (Bordeaux St-Jean – Agen,
25 gares). Python 3, **aucune dépendance externe**, **aucune clé API** :
tout repose sur les jeux de données ouverts (licence ODbL).

## Version locale tout-en-un (fichier unique)

`veille44.py` fusionne tout le projet en un seul fichier exécutable,
sans dépendance ni clé. Dans un dossier contenant aussi `index.html` :

```bash
python3 veille44.py tests      # 23 tests (réseau simulé, aucune clé)
python3 veille44.py web        # application sur http://localhost:8080
python3 veille44.py complet    # web + collecteur + API + alertes (tout-en-un)
python3 veille44.py complet --gtfs horaires-sncf.zip   # + horaires théoriques
```

`web` : simple front (temps réel lu depuis le navigateur, CORS ouvert).
`complet` : ajoute le collecteur (relevés toutes les 3 min, travaux toutes
les 6 h), l'API sur 8787 et les alertes email si SMTP est configuré.
La boucle de collecte survit aux pannes réseau et respecte la fenêtre
05h-23h. Pour reconstruire le bundle après une modification des modules :
`python3 construire_bundle.py`.

## Déploiement GitHub (2 niveaux)

### Niveau 1 — 100 % GitHub, gratuit (front statique, sans alertes)

1. Créer un dépôt et pousser ce dossier
2. `Settings → Pages → Source : Deploy from a branch → main / (root)`
3. L'application `index.html` est en ligne sur `https://<pseudo>.github.io/<depot>/`

Elle interroge depuis le navigateur les sources ouvertes (CORS ouvert) :
Train Nomade pour le temps réel, SIRI SX Lite pour les travaux. Aucun
backend, aucun abonnement email. Les 23 tests Python tournent aussi sur
GitHub Actions à chaque push (`.github/workflows/tests.yml`).

### Niveau 2 — + un petit hébergeur (architecture complète, M5 inclus)

Sur un VPS ou un hébergeur gratuit (Fly.io, Render, Oracle Free Tier…) :

```bash
git clone https://github.com/<pseudo>/<depot>.git && cd <depot>
python3 collecteur.py --gtfs horaires-sncf.zip &   # boucle de veille + alertes
python3 api.py &                                    # API sur 127.0.0.1:8787
```

Puis servir `api.py` derrière un reverse proxy HTTPS (Caddy/nginx) et
mettre l'URL publique dans le champ « API du collecteur » du prototype.
Pour l'envoi des alertes : variables `SMTP_HOTE`, `SMTP_PORT`, `SMTP_USER`,
`SMTP_PASS`, `EMAIL_DE` (jamais dans le dépôt).

## Sources (aucune inscription nécessaire)

| Donnée | Source | Accès |
|---|---|---|
| Horaires théoriques (151 j) | GTFS « Horaires SNCF » (transport.data.gouv.fr) | zip à télécharger |
| Temps réel (retards, suppressions, voies) | Train Nomade (trainnomade.fr/api), relevé toutes les 2 min sur le flux GTFS-RT/SIRI SNCF | JSON, sans clé |
| Travaux & incidents | SIRI SX Lite (proxy.transport.data.gouv.fr), XML | flux ouvert, sans clé |
| Départs en gare (option confort) | API SNCF (api.sncf.com) | jeton gratuit, repli auto sur Train Nomade |

## Fichiers

| Fichier | Rôle |
|---|---|
| `gares.py` | 25 gares de la ligne, résolution de nom, filtre « mon trajet » |
| `gtfs.py` | Parseur GTFS : circulations ligne 44, requêtes par couple de gares |
| `connecteur.py` | Train Nomade (primaire, sans clé) + API SNCF (option, cache/quota) + bascule auto |
| `travaux.py` | Parseur SIRI SX Lite (XML stdlib) : travaux/incidents filtrés ligne 44 |
| `alertes.py` | Notifications des abonnés : retard > seuil, suppression, travaux |
| `collecteur.py` | Boucle de veille : temps réel (2-5 min), travaux (6 h), alertes, fenêtre 05h-23h |
| `db.py` | SQLite : circulations, événements, abonnements, notifications anti-spam, stats |
| `api.py` | API HTTP (127.0.0.1:8787) : en-direct, travaux, régularité, gares, abonnements |
| `test_connecteur.py` | 23 tests hors ligne : `python3 test_connecteur.py` |

## Mise en route (aucune clé)

```bash
python3 test_connecteur.py               # tests (réseau simulé)

# 1. Collecteur : temps réel + travaux + alertes
python3 collecteur.py --once
python3 collecteur.py                    # boucle continue
python3 collecteur.py --gtfs horaires-sncf.zip   # + horaires théoriques

# 2. API pour le front (autre terminal)
python3 api.py --gtfs horaires-sncf.zip
```

Le prototype (React) essaie `http://127.0.0.1:8787` par défaut ; un
champ dans l'en-tête permet de changer l'URL, et à défaut il affiche
ses données de démonstration.

## Alertes email (M5)

Les abonnements sont créés via l'API (`POST /api/ligne44/abonnements`)
ou directement en base (table `abonnements`). À chaque passage du
collecteur, chaque abonné reçoit un email si :
- une circulation de son couple (aller ET retour) dépasse son seuil de retard,
- une circulation est supprimée,
- un événement travaux affecte une de ses deux gares.

Anti-spam : une notification identique n'est envoyée qu'une fois par jour.

```bash
export SMTP_HOTE=smtp.monfai.fr SMTP_PORT=587
export SMTP_USER=xxx SMTP_PASS=yyy EMAIL_DE=veille@monfai.fr
```

Sans SMTP configuré : mode journal (alertes tracées, aucun envoi).

## Endpoints de l'API

```
GET  /api/ligne44/gares
GET  /api/ligne44/en-direct?depart=Langon&arrivee=Bordeaux Saint-Jean&sens=aller|retour
GET  /api/ligne44/travaux
GET  /api/ligne44/regularite
POST /api/ligne44/abonnements   { email, depart, arrivee, seuil }
```

Chaque réponse temps réel porte sa source et son heure de relevé
(`source`, `releve_a`), conformément au cahier des charges §5 bis.

## Option : jeton API SNCF

```bash
export SNCF_TOKEN=xxx    # gratuit sur numerique.sncf.com/startup/api
```

## Notes

- Cache mémoire : 60 s (API SNCF), 120 s (Train Nomade), 6 h (SIRI travaux).
- Parseur SIRI tolérant + alerte schéma si trop de situations non reconnues.
- Convention ponctualité : retard < 6 min = ponctuel (standard TER).
- Attribution obligatoire : « données SNCF / TER Nouvelle-Aquitaine » (ODbL).
- Mise en ligne publique : servir l'API derrière un reverse proxy HTTPS et
  héberger le front (attribution + mentions RGPD, cf. cahier des charges §6).
