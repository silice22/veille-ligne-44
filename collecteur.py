"""Point d'entrée du collecteur (M1+M3+M5) : boucle de veille ligne 44, SANS CLÉ.

Usage :
    python3 collecteur.py --once    # un seul passage
    python3 collecteur.py           # boucle continue (intervalle 180 s)

Sources par défaut (aucune inscription) :
  - Temps réel : Train Nomade (trainnomade.fr/api)
  - Théorique  : GTFS « Horaires SNCF » (--gtfs horaires-sncf.zip)
  - Travaux    : SIRI SX Lite (travaux.py), relevé toutes les 6 h
  - Alertes    : vérification des abonnements à chaque passage (alertes.py)
  - Optionnel  : SNCF_TOKEN pour les départs en gare via api.sncf.com
"""

import argparse
import os
import time

import gtfs as gtfs_mod
from alertes import EnvoiEmail, verifier_abonnes
from connecteur import Collecteur
from db import abonnements_actifs, enregistrer_evenement, enregistrer_releve, evenements, ouvrir
from gares import GARES_LIGNE_44, dessert_couple
from travaux import ConnecteurTravaux


def surveiller(trajet_depart: str, trajet_arrivee: str, releves: list[dict]) -> list[dict]:
    """Filtre les relevés temps réel sur le couple de gares « mon trajet »."""
    return [r for r in releves if dessert_couple(trajet_depart, trajet_arrivee, r.get("arrets", []))]


def passage(collecteur: Collecteur, con, gtfs: dict | None = None,
            connecteur_travaux: ConnecteurTravaux | None = None,
            envoi_email=None) -> dict:
    """Un passage de veille : temps réel + travaux + alertes. Renvoie un bilan."""
    bilan = {}
    # temps réel : un seul appel (Train Nomade ou API SNCF), filtré sur la ligne
    releves, source = collecteur.prochains_departs("ligne-44")
    for r in releves:
        for gare in r.get("arrets", GARES_LIGNE_44):
            enregistrer_releve(con, r, gare)
    bilan["temps_reel"] = f"{len(releves)} circulations ({source})"
    print(f"temps réel : {bilan['temps_reel']}")

    # théorique : circulations du couple par défaut (exemple Bordeaux -> Agen)
    if gtfs:
        theo = gtfs_mod.circulations_pour_couple(gtfs, "Bordeaux Saint-Jean", "Agen")
        bilan["theorique"] = f"{len(theo)} circulations Bordeaux -> Agen"
        print(f"théorique GTFS : {bilan['theorique']}")

    # travaux : flux SIRI SX Lite, filtré ligne 44, historisé
    evenements_ligne = evenements(con)
    if connecteur_travaux is not None:
        try:
            evts, non_reconnus = connecteur_travaux.evenements_ligne_44()
            for ev in evts:
                enregistrer_evenement(con, ev)
            evenements_ligne = evenements(con)
            bilan["travaux"] = (
                f"{len(evts)} événements ligne 44"
                + (f" ({non_reconnus} hors ligne ignorées)" if non_reconnus else "")
            )
            print(f"travaux : {bilan['travaux']}")
            if non_reconnus > 50:
                print("[alerte schéma] beaucoup de situations non reconnues, vérifier le flux SIRI")
        except Exception as e:
            bilan["travaux"] = f"flux indisponible ({e})"
            print(f"travaux : {bilan['travaux']}")

    # alertes : vérifie les abonnements sur les données fraîches du passage
    nb_abonnes = len(abonnements_actifs(con))
    if nb_abonnes:
        emis = verifier_abonnes(con, releves, evenements_ligne, envoi_email)
        bilan["alertes"] = f"{emis} alerte(s) émise(s) pour {nb_abonnes} abonné(s)"
        print(f"alertes : {bilan['alertes']}")
    con.commit()
    return bilan


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--once", action="store_true", help="un seul passage puis sortie")
    p.add_argument("--intervalle", type=int, default=180, help="secondes entre passages")
    p.add_argument("--travaux-intervalle", type=int, default=6 * 3600, help="secondes entre relevés travaux")
    p.add_argument("--db", default="veille44.db")
    p.add_argument("--gtfs", default=None, help="chemin du zip GTFS (horaires théoriques)")
    args = p.parse_args()

    gtfs = gtfs_mod.charger_gtfs(args.gtfs) if args.gtfs else None
    collecteur = Collecteur(os.environ.get("SNCF_TOKEN"), GARES_LIGNE_44)
    connecteur_travaux = ConnecteurTravaux()
    envoi_email = EnvoiEmail()
    con = ouvrir(args.db)

    dernier_travaux = 0.0
    # fenêtre de circulation 05h-23h (cf. cahier des charges §8)
    while True:
        en_fenetre = 5 <= time.localtime().tm_hour < 23
        travaux_du = time.time() - dernier_travaux >= args.travaux_intervalle
        if en_fenetre or travaux_du:
            passage(
                collecteur,
                con,
                gtfs,
                connecteur_travaux if travaux_du else None,
                envoi_email,
            )
            if travaux_du:
                dernier_travaux = time.time()
        else:
            print("hors fenêtre de circulation (05h-23h), pause")
        if args.once:
            break
        time.sleep(args.intervalle)


if __name__ == "__main__":
    main()
