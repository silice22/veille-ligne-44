"""Veille travaux & incidents : flux SIRI SX Lite / GTFS-RT Service Alerts.

Source ouverte (sans clé, ODbL) :
  https://proxy.transport.data.gouv.fr/resource/sncf-siri-lite-situation-exchange
  https://proxy.transport.data.gouv.fr/resource/sncf-gtfs-rt-service-alerts

Le SIRI SX Lite est du XML -> parsable avec la stdlib (xml.etree), ce qui
garde le module sans dépendance. Le parseur est volontairement tolérant :
en cas de changement de format, il ignore l'élément non reconnu plutôt
que de planter, et un compteur d'alertes non reconnues permet de
détecter une évolution du schéma (cf. cahier des charges §8).
"""

from __future__ import annotations

import re
import time
import urllib.request
import xml.etree.ElementTree as ET

from connecteur import Cache
from gares import GARES_LIGNE_44, index_gare

SIRI_SX_URL = (
    "https://proxy.transport.data.gouv.fr/resource/"
    "sncf-siri-lite-situation-exchange"
)


def _texte(elem, *chemins) -> str:
    """Premier texte non vide parmi les chemins, tolérant aux namespaces."""
    for chemin in chemins:
        for e in elem.iter():
            if e.tag.split("}")[-1] == chemin.split("/")[-1] and (e.text or "").strip():
                return e.text.strip()
    return ""


def _texte_fr(elem, tag: str) -> str:
    """Variante FR d'un champ multilingue (Summary/Description SIRI : FR, DE, EN, IT, NL...)."""
    candidats = [
        e for e in elem.iter()
        if e.tag.split("}")[-1] == tag and (e.text or "").strip()
    ]
    fr = [e for e in candidats if (e.get("{http://www.w3.org/XML/1998/namespace}lang", "") or "").lower().startswith("fr")]
    sans_langue = [e for e in candidats if not e.get("{http://www.w3.org/XML/1998/namespace}lang")]
    for groupe in (fr, sans_langue, candidats):
        if groupe:
            return groupe[0].text.strip()
    return ""


def _parse_date_siri(v: str) -> str:
    """'2027-01-16T15:00:00+01:00' -> 'sam. 16 janv., 15:00' / brut sinon."""
    try:
        annee = int(v[0:4]); mois = int(v[5:7]); jour = int(v[8:10]); heure = v[11:16]
        jours = ["lun.", "mar.", "mer.", "jeu.", "ven.", "sam.", "dim."]
        mois_fr = ["janv.", "févr.", "mars", "avr.", "mai", "juin",
                   "juil.", "août", "sept.", "oct.", "nov.", "déc."]
        import datetime
        d = datetime.date(annee, mois, jour)
        return f"{jours[d.weekday()]} {jour} {mois_fr[mois-1]}, {heure}"
    except (ValueError, IndexError):
        return v or "?"


def _gares_concernees(pt: ET.Element) -> list[str]:
    """Gares de la ligne 44 mentionnées dans le bloc <Affects> de la situation."""
    affects = [e for e in pt.iter() if e.tag.split("}")[-1] == "Affects"]
    trouves = []
    for bloc in affects:
        for e in bloc.iter():
            nom = (e.text or "").strip()
            if nom and index_gare(nom) >= 0 and nom not in trouves:
                trouves.append(nom)
    return trouves


def parse_siri_sx(xml: str, gares_ligne: list[str] | None = None) -> tuple[list[dict], int]:
    """Parse un livrable SIRI SX Lite -> (événements ligne 44, non_reconnus).

    Ne retient que les situations affectant au moins une gare de la ligne.
    """
    gares_ligne = gares_ligne or GARES_LIGNE_44
    racine = ET.fromstring(xml)
    evenements, non_reconnus = [], 0
    for pt in racine.iter():
        if pt.tag.split("}")[-1] != "PtSituationElement":
            continue
        titre = _texte_fr(pt, "Summary") or "Incident signalé"
        periode_de = _texte(pt, "StartTime")
        periode_a = _texte(pt, "EndTime")
        periode = (
            f"{_parse_date_siri(periode_de)} → {_parse_date_siri(periode_a)}"
            if periode_de or periode_a
            else "période non précisée"
        )
        gares = _gares_concernees(pt)
        texte_complet = " ".join((e.text or "") for e in pt.iter()).lower()
        concerne_ligne = bool(gares) or bool(
            re.search(r"ligne\s*44|bordeaux[^a-zà-ÿœ0-9]*(agen|libourne)|agen[^a-zà-ÿœ0-9]*bordeaux",
                      texte_complet)
        )
        if not concerne_ligne:
            non_reconnus += 1
            continue
        # gravité heuristique : mot-clé dans le titre/description
        texte = (titre + " " + _texte_fr(pt, "Description")).lower()
        if any(m in texte for m in ("interruption", "supprim", "non desservie", "non desservi")):
            gravite = "rouge"
        elif any(m in texte for m in ("travaux", "retard", "substitution", "autocar",
                                       "grève", "mouvement social")):
            gravite = "orange"
        else:
            gravite = "info"
        evenements.append(
            {
                "titre": titre,
                "periode": periode,
                "gares": gares,
                "substitution": _texte_fr(pt, "Description"),
                "source": "SIRI SX Lite SNCF (open data)",
                "gravite": gravite,
                "releve_a": time.strftime("%d/%m/%Y %H:%M"),
            }
        )
    return evenements, non_reconnus


class ConnecteurTravaux:
    """Télécharge le flux SIRI SX Lite (cache 6 h) et le filtre sur la ligne."""

    def __init__(self, url: str = SIRI_SX_URL, cache_ttl_s: int = 6 * 3600):
        self.url = url
        self.cache = Cache(cache_ttl_s)

    def evenements_ligne_44(self) -> tuple[list[dict], int]:
        hit = self.cache.get("sx")
        if hit is None:
            req = urllib.request.Request(self.url, headers={"Accept": "application/xml"})
            with urllib.request.urlopen(req, timeout=30) as resp:
                xml = resp.read().decode("utf-8", errors="replace")
            hit = parse_siri_sx(xml)
            self.cache.set("sx", hit)
        return hit
