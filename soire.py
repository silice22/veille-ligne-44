"""Veille du soir (niveau 2) : annonces confirmées pour le lendemain.

Tourne chaque soir (GitHub Actions, ~17h05 Paris) et :

  1. télécharge (ou réutilise le cache du workflow) le GTFS « Horaires SNCF » ;
  2. extrait les circulations de DEMAIN pour le couple de gares surveillé
     (aller et retour), avec leurs numéros de train ;
  3. lit le flux SIRI SX Lite (travaux, suppressions, incidents) et retient
     les situations qui concernent soit une gare du trajet, soit un des
     numéros de trains de demain (les messages « Votre TER du 21/12 sera
     supprimé » ne citent aucune gare, uniquement un numéro) ;
  4. publie annonces-demain.json, commité dans le dépôt : la page web
     l'affiche dans le bandeau « Annonces pour demain », pour tous.

Configuration (variables d'environnement) :
  TRAJET_DEP, TRAJET_ARR   gares du trajet (défaut : La Réole / Bordeaux Saint-Jean)
  GTFS_ZIP                 chemin d'un zip GTFS déjà téléchargé (cache Actions)
  GTFS_URL                 URL directe du zip (sinon résolution automatique)

Testable hors ligne :  python3 soire.py --test
"""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import sys
import urllib.request
import xml.etree.ElementTree as ET

import gtfs as gtfs_mod
import travaux

TRAJET_DEP_DEFAUT = "La Réole"
TRAJET_ARR_DEFAUT = "Bordeaux Saint-Jean"
API_DATASETS = "https://transport.data.gouv.fr/api/datasets/horaires-sncf"
GTFS_URL_DEFAUT = (
    "https://eu.ftp.opendatasoft.com/sncf/plandata/Export_OpenData_SNCF_GTFS_NewTripId.zip"
)
MOIS_FR = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet",
           "août", "septembre", "octobre", "novembre", "décembre"]
JOURS_FR = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]


# ---------------------------------------------------------------- utilitaires

def telecharger(url: str, timeout: int = 120) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "veille-ligne-44/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def resoudre_url_gtfs() -> str:
    """Cherche l'URL de la dernière ressource GTFS du jeu « Horaires SNCF »."""
    try:
        donnees = json.loads(telecharger(API_DATASETS, timeout=60).decode("utf-8"))
        candidats = donnees.get("resources", [])
        gtfs = [
            r for r in candidats
            if "gtfs" in (r.get("format") or "").lower()
            or (r.get("url") or "").endswith(".zip")
        ]
        if gtfs:
            return gtfs[0]["url"]
    except Exception as e:  # noqa: BLE001 - repli silencieux sur l'URL canonique
        print(f"[soire] résolution auto impossible ({e}), URL canonique")
    return GTFS_URL_DEFAUT


def obtenir_gtfs(chemin_cache: str = ".cache-veille44/gtfs.zip") -> str:
    """Renvoie un chemin de zip GTFS utilisable (cache prioritaire)."""
    env = os.environ.get("GTFS_ZIP")
    if env and os.path.exists(env) and os.path.getsize(env) > 10_000:
        return env
    os.makedirs(os.path.dirname(chemin_cache), exist_ok=True)
    url = os.environ.get("GTFS_URL") or resoudre_url_gtfs()
    print(f"[soire] téléchargement GTFS : {url}")
    donnees = telecharger(url, timeout=600)
    with open(chemin_cache, "wb") as f:
        f.write(donnees)
    print(f"[soire] GTFS : {len(donnees) / 1e6:.0f} Mo -> {chemin_cache}")
    return chemin_cache


# ------------------------------------------------- situations SIRI du jour +

def _texte_fr(pt: ET.Element, tag: str) -> str:
    return travaux._texte_fr(pt, tag)


def _refs(pt: ET.Element) -> list[str]:
    """Numéros de circulation référencés par la situation."""
    refs = []
    for e in pt.iter():
        if e.tag.split("}")[-1] in ("VehicleJourneyRef", "TrainNumberRef"):
            v = (e.text or "").strip()
            if v and v not in refs:
                refs.append(v)
    return refs


def _dates_en_clair(date_cible: str) -> list[str]:
    """Formes textuelles probables de la date : '21/12', '21/12/26', '21/12/2026'."""
    d = dt.date.fromisoformat(date_cible)
    jjmm = f"{d.day:02d}/{d.month:02d}"
    return [jjmm, f"{jjmm}/{d.year % 100:02d}", f"{jjmm}/{d.year}", d.isoformat()]


def situations_pour_demain(xml: str, date_cible: str, numeros: set[str],
                           gares_trajet: list[str]) -> list[dict]:
    """Situations SIRI SX qui concernent le trajet le `date_cible`.

    Critères (cumulatif : la date doit coller, puis le trajet) :
      - date  : mention textuelle du jour OU période de validité le couvrant ;
      - trajet : gare du trajet citée, OU « ligne 44 », OU numéro de train
        (référence SIRI ou texte « TER n° 865340 ») dans la liste des
        circulations de demain.
    """
    formes = _dates_en_clair(date_cible)
    d = dt.date.fromisoformat(date_cible)
    d_min = dt.datetime(d.year, d.month, d.day, 0, 0, 1,
                        tzinfo=dt.timezone(dt.timedelta(hours=1)))
    d_max = dt.datetime(d.year, d.month, d.day, 23, 59, 59,
                        tzinfo=dt.timezone(dt.timedelta(hours=1)))

    retenues = []
    racine = ET.fromstring(xml)
    for pt in racine.iter():
        if pt.tag.split("}")[-1] != "PtSituationElement":
            continue
        titre = _texte_fr(pt, "Summary") or "Incident signalé"
        texte = " ".join(filter(None, [
            titre, _texte_fr(pt, "Description"),
            re.sub(r"<[^>]+>", " ", _texte_fr(pt, "Detail")),
        ]))
        # 1. la situation parle-t-elle de demain ?
        parle_du_jour = any(f in texte for f in formes)
        start_ok = end_ok = False
        for e in pt.iter():
            if e.tag.split("}")[-1] in ("StartTime", "EndTime"):
                try:
                    t = dt.datetime.fromisoformat((e.text or "").strip())
                except ValueError:
                    continue
                if e.tag.split("}")[-1] == "StartTime" and t <= d_max:
                    start_ok = True
                if e.tag.split("}")[-1] == "EndTime" and t >= d_min:
                    end_ok = True
        valide_demain = start_ok and end_ok  # la période chevauche la journée
        if not (parle_du_jour or valide_demain):
            continue
        # 2. concerne-t-elle le trajet ?
        refs = set(_refs(pt))
        numeros_dans_texte = set(re.findall(r"\b\d{5,6}\b", texte))
        concerne = (
            bool(refs & numeros)
            or bool(numeros_dans_texte & numeros)
            or any(g.lower() in texte.lower() for g in gares_trajet)
            or bool(re.search(r"ligne\s*44", texte.lower()))
        )
        if not concerne:
            continue
        periode = travaux._parse_date_siri(travaux._texte(pt, "StartTime"))
        periode_a = travaux._parse_date_siri(travaux._texte(pt, "EndTime"))
        texte_grav = (titre + " " + _texte_fr(pt, "Description")).lower()
        if any(m in texte_grav for m in ("supprim", "interruption", "annul")):
            gravite = "rouge"
        elif any(m in texte_grav for m in ("travaux", "retard", "substitution",
                                           "autocar", "grève", "mouvement social")):
            gravite = "orange"
        else:
            gravite = "info"
        retenues.append({
            "titre": titre,
            "description": _texte_fr(pt, "Description"),
            "periode": f"{periode} → {periode_a}",
            "numeros": sorted((refs | numeros_dans_texte) & numeros),
            "gares": travaux._gares_concernees(pt),
            "gravite": gravite,
            "source": "SIRI SX Lite SNCF (open data)",
        })
    return retenues


def circulations_demain(donnees: dict, date_cible: str) -> list[dict]:
    """Toutes les circulations de la ligne prévues ce jour-là, arrêts sur la ligne.

    Format compact pour la page web : [["gare_idx", "heure"], ...] par train.
    La page filtre selon le couple de gares choisi par l'utilisateur.
    """
    calendrier = donnees.get("calendrier") or {}
    res = []
    for circ in donnees.get("circulations", []):
        if circ.get("service_id") and date_cible not in calendrier.get(
                circ["service_id"], set()):
            continue
        res.append({
            "numero": str(circ["numero"]),
            "arrets": [[a["gare_idx"], a["heure"]] for a in circ["arrets"]],
        })
    return sorted(res, key=lambda c: (c["arrets"][0][1], c["numero"]) if c["arrets"] else ("", c["numero"]))


def ecrire_annonces(chemin: str, date_cible: str, trajet_dep: str, trajet_arr: str,
                    aller: list[dict], retour: list[dict],
                    situations: list[dict],
                    circulations: list[dict] | None = None,
                    adapte: dict | None = None,
                    aujourdhui: dict | None = None) -> None:
    """Écrit annonces-demain.json : lu par la page web (GitHub Pages).

    Le fichier est commité par le workflow ; l'appli l'affiche dans le bandeau
    « Annonces pour demain ». Tout le monde le voit, pas seulement l'abonné.
    « aujourdhui » conserve le fichier de la veille s'il concernait le jour
    en cours : l'appli peut ainsi afficher les trains du jour ET de demain.
    """
    data = {
        "date": date_cible,
        "genere_le": dt.datetime.now(dt.timezone(dt.timedelta(hours=1))
                                     ).isoformat(timespec="seconds"),
        "trajet": {"aller": f"{trajet_dep} → {trajet_arr}",
                   "retour": f"{trajet_arr} → {trajet_dep}"},
        "aller": [{"numero": t["numero"], "depart": t["heure_depart"],
                   "arrivee": t["heure_arrivee"]} for t in aller],
        "retour": [{"numero": t["numero"], "depart": t["heure_depart"],
                    "arrivee": t["heure_arrivee"]} for t in retour],
        "circulations": circulations or [],
        "adapte": adapte,
        "aujourdhui": aujourdhui,
        "annonces": [
            {
                "titre": s["titre"],
                "description": s["description"],
                "periode": s["periode"],
                "numeros": s["numeros"],
                "gares": s["gares"],
                "gravite": s["gravite"],
            }
            for s in situations
        ],
    }
    with open(chemin, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    print(f"[soire] {chemin} écrit ({len(situations)} annonce(s) pour {date_cible})")


# ------------------------------------------------------------ e-mail récap

def compose_email(date_cible: str, trajet_dep: str, trajet_arr: str,
                  aller: list[dict], retour: list[dict],
                  situations: list[dict]) -> tuple[str, str]:
    d = dt.date.fromisoformat(date_cible)
    jour = f"{JOURS_FR[d.weekday()]} {d.day} {MOIS_FR[d.month - 1]} {d.year}"
    lignes = [
        f"Veille Ligne 44 — vos trains du {jour}",
        "",
        f" Aller {trajet_dep} → {trajet_arr} :",
    ]
    if aller:
        lignes += [
            f"   • TER n° {t['numero']} : {t['heure_depart']} → {t['heure_arrivee']}"
            for t in aller
        ]
    else:
        lignes.append("   (aucune circulation prévue d'après le GTFS)")
    lignes.append(f"\n Retour {trajet_arr} → {trajet_dep} :")
    if retour:
        lignes += [
            f"   • TER n° {t['numero']} : {t['heure_depart']} → {t['heure_arrivee']}"
            for t in retour
        ]
    else:
        lignes.append("   (aucune circulation prévue d'après le GTFS)")

    lignes.append("\n Annonces SNCF pour ce jour :")
    if situations:
        for s in situations:
            detail = f" {s['description']}" if s["description"] else ""
            lignes.append(f"   • {s['titre']} — {s['periode']}{detail}")
    else:
        lignes.append("   aucune annonce particulière détectée 🎉")

    lignes += [
        "",
        "Sources : Horaires SNCF (GTFS, ODbL) + SIRI SX Lite SNCF via transport.data.gouv.fr.",
        "Horaires adaptés éventuels : ter.sncf.com/nouvelle-aquitaine/se-deplacer/info-trafic",
    ]
    sujet = f"[Ligne 44] Vos trains de demain ({d.day:02d}/{d.month:02d})"
    if any("supprim" in (s["titre"] + s["description"]).lower() for s in situations):
        sujet += " — ⚠ suppression(s)"
    return sujet, "\n".join(lignes)


# -------------------------------------------------------------------- main

def main() -> int:
    demain = (dt.date.today() + dt.timedelta(days=1)).isoformat()
    dep = os.environ.get("TRAJET_DEP", TRAJET_DEP_DEFAUT)
    arr = os.environ.get("TRAJET_ARR", TRAJET_ARR_DEFAUT)

    # 1. circulations théoriques de demain (aller + retour)
    chemin = obtenir_gtfs()
    donnees = gtfs_mod.charger_gtfs(chemin, verbose=True)
    aller = gtfs_mod.circulations_pour_couple(donnees, dep, arr, demain)
    retour = gtfs_mod.circulations_pour_couple(donnees, arr, dep, demain)
    circs = circulations_demain(donnees, demain)
    numeros = {str(t["numero"]) for t in aller + retour}
    print(f"[soire] demain {demain} : {len(aller)} aller, {len(retour)} retour")
    print(f"[soire] {len(circs)} circulations de la ligne publiées pour la page web")
    print(f"[soire] numéros surveillés : {', '.join(sorted(numeros)) or 'aucun'}")

    # 2. situations SIRI SX pour demain
    xml = telecharger(travaux.SIRI_SX_URL, timeout=60).decode("utf-8", "replace")
    situations = situations_pour_demain(xml, demain, numeros, [dep, arr])
    print(f"[soire] {len(situations)} annonce(s) pour demain")

    # 3. fiche SNCF des circulations adaptées du lendemain (grève, travaux)
    adapte = None
    try:
        import fiche as fiche_mod
        adapte = fiche_mod.pour_demain(demain)
        if adapte:
            print(f"[soire] horaires adaptés de la SNCF pour demain "
                  f"(mise à jour du {adapte['mise_a_jour']})")
            nb = sum(len(s["circulations"]) for s in adapte["sens"])
            print(f"[soire] {nb} circulations adaptées (trains et autocars)")
        else:
            print("[soire] pas de fiche d'horaires adaptés pour demain "
                  "(circulation normale présumée)")
    except Exception as e:
        print(f"[soire] fiche d'horaires adaptés indisponible : {e}")

    # 5. publication pour l'appli (visible par tous)
    #    On conserve d'abord les données du jour : le fichier publié la veille
    #    au soir concerne aujourd'hui, et l'appli l'affiche pendant la journée.
    aujourdhui = dt.date.today().isoformat()
    ancien = None
    try:
        with open("annonces-demain.json", encoding="utf-8") as f:
            ancien = json.load(f)
    except Exception:
        pass
    data_jour = None
    if isinstance(ancien, dict) and ancien.get("date") == aujourdhui:
        data_jour = {k: v for k, v in ancien.items()
                     if k not in ("aujourdhui", "genere_le")}
        print(f"[soire] données du jour conservées ({aujourdhui})")
    else:
        print(f"[soire] pas de données du {aujourdhui} à conserver")
    ecrire_annonces("annonces-demain.json", demain, dep, arr, aller, retour,
                    situations, circs, adapte, data_jour)
    print("--- récap ---")
    print(f"Vos trains du {demain} : {len(aller)} aller, {len(retour)} retour, "
          f"{len(situations)} annonce(s)")
    for s in situations:
        print(f"  • {s['titre']} (trains n° {', '.join(s['numeros']) or '?'})")
    print("-------------")
    return 0


def _autotest() -> int:
    """Test rapide hors ligne du filtrage (sans GTFS ni réseau)."""
    xml = """<Siri><SituationExchangeDeliveries><Situation>
    <PtSituationElement>
      <ValidityPeriod><StartTime>2026-12-20T01:27:00+01:00</StartTime>
      <EndTime>2026-12-21T01:27:00+01:00</EndTime></ValidityPeriod>
      <Summary xml:lang="FR">Incident lors de la préparation du train : Votre TER du 21/12 sera supprimé.</Summary>
      <Consequences><Consequence><Affects><VehicleJourneys>
        <AffectedVehicleJourney><VehicleJourneyRef>865340</VehicleJourneyRef>
      </AffectedVehicleJourney></VehicleJourneys></Affects></Consequence></Consequences>
    </PtSituationElement>
    <PtSituationElement>
      <Summary xml:lang="FR">Le TER n° 865872 Monsempron-Libos 09:56 Agen 10:43 du 21/12/26 est supprimé</Summary>
      <ValidityPeriod><StartTime>2026-12-21T08:00:00+01:00</StartTime>
      <EndTime>2026-12-21T12:00:00+01:00</EndTime></ValidityPeriod>
    </PtSituationElement>
    <PtSituationElement>
      <Summary xml:lang="FR">Travaux Lyon Perrache du 21/12</Summary>
      <ValidityPeriod><StartTime>2026-12-21T08:00:00+01:00</StartTime>
      <EndTime>2026-12-21T12:00:00+01:00</EndTime></ValidityPeriod>
    </PtSituationElement>
    </Situation></SituationExchangeDeliveries></Siri>"""
    # numéros de demain : le 865340 fait La Réole -> Bordeaux, pas le 865872
    res = situations_pour_demain(xml, "2026-12-21", {"865340"}, ["La Réole", "Bordeaux Saint-Jean"])
    titres = [r["titre"] for r in res]
    assert len(res) == 1, titres
    assert "865340" in res[0]["numeros"], res
    sujet, corps = compose_email("2026-12-21", "La Réole", "Bordeaux Saint-Jean",
                                 [{"numero": "865340", "heure_depart": "06:49",
                                   "heure_arrivee": "07:38"}],
                                 [], res)
    assert "suppression" in sujet and "TER n° 865340" in corps
    print("[autotest] OK")
    return 0


if __name__ == "__main__":
    sys.exit(_autotest() if "--test" in sys.argv else main())
