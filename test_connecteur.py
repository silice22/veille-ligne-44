"""Tests hors ligne : ligne 44, filtre trajet, GTFS, travaux SIRI, cache/quota,
repli, base, API, alertes.  python3 test_connecteur.py  — aucun jeton requis.

Réseau simulé (le bac à sable n'a pas accès à internet).
"""

import io
import json
import threading
import unittest
import urllib.error
import urllib.request
import zipfile
from unittest.mock import patch

import alertes
import api
import connecteur as c
import db
import gares as g
import gtfs as gtfs_mod
import soire
from collecteur import surveiller
from travaux import parse_siri_sx


def faux_get(url, token=None, timeout=15):
    if "trainnomade" in url:
        # livrable sncf.json réel : trains par numéro, arrêts par code UIC,
        # retard r en secondes, an=1 si supprimé (doc trainnomade.fr/api)
        return {
            "collecte_le": "2026-12-20T16:08:37+01:00",
            "trains": {
                "8667201": {"p": "regionalRail", "r": 360, "ar": [
                    {"s": "87581009", "d": 25200},
                    {"s": "87581801", "d": 25380},
                    {"s": "87582700", "d": 25800},
                    {"s": "87582775", "a": 26100, "d": 26160},
                    {"s": "87586545", "a": 27600, "d": 27660},
                    {"s": "87586008", "a": 28800},
                ]},
                "8667202": {"p": "regionalRail", "an": 1, "ar": [
                    {"s": "87586545", "d": 30000},
                    {"s": "87586651", "a": 30600},
                    {"s": "87586693", "a": 30900},
                    {"s": "87586008", "a": 31300},
                ]},
                "8667203": {"p": "regionalRail", "ar": [
                    {"s": "87113001", "d": 45960},
                    {"s": "87581009", "a": 52800},
                ]},
                "8711": {"p": "highSpeedRail", "r": 1500, "ar": [
                    {"s": "87113001", "d": 45960, "rd": 1200},
                    {"s": "87212027", "a": 52800, "ra": 1500},
                ]},
            }
        }
    if "departures" in url:
        return {
            "departures": [
                {
                    "display_informations": {"headsign": "8667201"},
                    "route": {"direction": "Agen (Lot-et-Garonne)"},
                    "stop_date_time": {
                        "base_departure_date_time": "20261214T072400",
                        "departure_date_time": "20261214T073100",
                        "departure_status": "delayed",
                    },
                    "stop_point": {"name": "Voie 13"},
                },
                {
                    "display_informations": {"headsign": "8667202"},
                    "route": {"direction": "Langon (Gironde)"},
                    "stop_date_time": {
                        "base_departure_date_time": "20261214T083400",
                        "departure_date_time": "20261214T083400",
                        "departure_status": "on_time",
                    },
                    "stop_point": {"name": "Voie 12"},
                },
            ]
        }
    raise AssertionError(f"url inattendue: {url}")


def gtfs_zip_demo() -> bytes:
    """Mini GTFS de démonstration en mémoire (ligne 44 + bruit)."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("stops.txt", "stop_id,stop_name,parent_station\n"
                                 "S_BX,Bordeaux Saint-Jean,\n"
                                 "S_BE,Beautiran,\n"
                                 "S_LG,Langon,\n"
                                 "S_MM,Marmande,\n"
                                 "S_AG,Agen,\n"
                                 "S_PA,Paris Montparnasse,\n")
        zf.writestr("routes.txt", "route_id,route_short_name\n44,44\n")
        zf.writestr("trips.txt", "route_id,service_id,trip_id\n44,S1,T1\n44,S1,T2\n44,S1,T3\n")
        zf.writestr("stop_times.txt",
                    "trip_id,stop_id,stop_sequence,departure_time,arrival_time\n"
                    "T1,S_BX,1,07:24:00,07:24:00\n"
                    "T1,S_BE,2,07:40:00,07:40:00\n"
                    "T1,S_LG,3,08:00:00,08:00:00\n"
                    "T1,S_MM,4,08:40:00,08:40:00\n"
                    "T1,S_AG,5,09:20:00,09:20:00\n"
                    "T2,S_MM,1,06:30:00,06:30:00\n"
                    "T2,S_AG,2,07:10:00,07:10:00\n"
                    "T3,S_PA,1,09:00:00,09:00:00\n"
                    "T3,S_BX,2,12:00:00,12:00:00\n")
    return buf.getvalue()


SIRI_SX_DEMO = """<?xml version="1.0" encoding="UTF-8"?>
<Siri xmlns="http://www.siri.org.uk/siri" version="2.0">
  <ServiceDelivery>
    <SituationExchangeDelivery>
      <Situations>
        <PtSituationElement>
          <Summary>Interruption des circulations entre Bordeaux Saint-Jean et Langon</Summary>
          <Description>Autocars de substitution, capacité limitée.</Description>
          <ValidityPeriod><StartTime>2027-01-16T15:00:00+01:00</StartTime>
                          <EndTime>2027-01-17T13:00:00+01:00</EndTime></ValidityPeriod>
          <Affects><StopPoints><AffectedStopPoint>
            <StopPointRef>stop_point:OCE:SP:87581009</StopPointRef>
            <StopPointName>Bordeaux Saint-Jean</StopPointName>
          </AffectedStopPoint></StopPoints></Affects>
        </PtSituationElement>
        <PtSituationElement>
          <Summary>Travaux d'adaptation des quais à Marmande</Summary>
          <Description>Travaux de nuit, pas d'impact en journée.</Description>
          <ValidityPeriod><StartTime>2026-12-01T00:00:00+01:00</StartTime>
                          <EndTime>2027-01-15T23:59:00+01:00</EndTime></ValidityPeriod>
          <Affects><StopPoints><AffectedStopPoint>
            <StopPointName>Marmande</StopPointName>
          </AffectedStopPoint></StopPoints></Affects>
        </PtSituationElement>
        <PtSituationElement>
          <Summary>Perturbation sur la ligne Paris - Lille</Summary>
          <Description>Signalisation défaillante.</Description>
          <Affects><StopPoints><AffectedStopPoint>
            <StopPointName>Paris Montparnasse</StopPointName>
          </AffectedStopPoint></StopPoints></Affects>
        </PtSituationElement>
      </Situations>
    </SituationExchangeDelivery>
  </ServiceDelivery>
</Siri>
"""


class TestGares(unittest.TestCase):
    def test_ordre_ligne(self):
        self.assertEqual(len(g.GARES_LIGNE_44), 25)
        self.assertEqual(g.index_gare("Bordeaux Saint-Jean"), 0)
        self.assertEqual(g.index_gare("Agen"), 24)

    def test_normalisation(self):
        self.assertEqual(g.index_gare("bordeaux"), 0)
        self.assertEqual(g.index_gare("Beautiran"), 5)
        self.assertEqual(g.index_gare("Port-Ste-Marie"), 23)
        self.assertEqual(g.index_gare("Agen (Lot-et-Garonne)"), 24)

    def test_couple(self):
        arrets = ["Bordeaux Saint-Jean", "Bègles", "Beautiran", "Langon", "Marmande", "Agen"]
        self.assertTrue(g.dessert_couple("Beautiran", "Agen", arrets))
        self.assertFalse(g.dessert_couple("Agen", "Beautiran", arrets))
        self.assertFalse(g.dessert_couple("La Réole", "Agen", arrets))
        self.assertFalse(g.dessert_couple("Langon", "Langon", arrets))


class TestGTFS(unittest.TestCase):
    def test_chargement_et_couple(self):
        chemin = "/tmp/gtfs_demo.zip"
        with open(chemin, "wb") as f:
            f.write(gtfs_zip_demo())
        gtfs = gtfs_mod.charger_gtfs(chemin)
        self.assertEqual(len(gtfs["circulations"]), 2)  # T3 exclu (1 seule gare ligne)
        aller = gtfs_mod.circulations_pour_couple(gtfs, "Beautiran", "Agen")
        self.assertEqual([t["trip_id"] for t in aller], ["T1"])
        self.assertEqual(aller[0]["heure_depart"], "07:40")
        self.assertEqual(aller[0]["heure_arrivee"], "09:20")
        retour = gtfs_mod.circulations_pour_couple(gtfs, "Agen", "Beautiran")
        self.assertEqual(retour, [])


def gtfs_zip_avec_calendrier() -> bytes:
    """Mini GTFS avec calendrier et vrais numéros de trains."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("stops.txt", "stop_id,stop_name,parent_station\n"
                                 "S_BX,Bordeaux Saint-Jean,\n"
                                 "S_LR,La Réole,\n"
                                 "S_AG,Agen,\n"
                                 "S_PA,Paris Montparnasse,\n")
        zf.writestr("routes.txt", "route_id,route_short_name\n44,44\n")
        # trip_id GTFS SNCF : contient le numéro de train (ex. 865340)
        zf.writestr("trips.txt", "route_id,service_id,trip_id\n"
                                 "44,S_TOUS,865340-20261221-LR-BX\n"
                                 "44,S_JOURNEE,865342-20261222-LR-BX\n"
                                 "44,S_JAMAIS,865576-20261221-LR-BX\n")
        zf.writestr("calendar.txt",
                    "service_id,monday,tuesday,wednesday,thursday,friday,saturday,sunday,"
                    "start_date,end_date\n"
                    "S_TOUS,1,1,1,1,1,1,1,20260101,20271231\n"
                    "S_JOURNEE,1,1,1,1,1,1,1,20260101,20271231\n"
                    "S_JAMAIS,0,0,0,0,0,0,0,20260101,20271231\n")
        # le 865342 (S_JOURNEE) est retiré le 21/12/2026 (grève) ;
        # le 865576 (S_JAMAIS) est ajouté exceptionnellement ce jour-là
        zf.writestr("calendar_dates.txt",
                    "service_id,date,exception_type\n"
                    "S_JOURNEE,20261221,2\n"
                    "S_JAMAIS,20261221,1\n")
        zf.writestr("stop_times.txt",
                    "trip_id,stop_id,stop_sequence,departure_time,arrival_time\n"
                    "865340-20261221-LR-BX,S_LR,1,06:49:00,06:49:00\n"
                    "865340-20261221-LR-BX,S_BX,2,07:38:00,07:38:00\n"
                    "865342-20261222-LR-BX,S_LR,1,11:04:00,11:04:00\n"
                    "865342-20261222-LR-BX,S_BX,2,11:53:00,11:53:00\n"
                    "865576-20261221-LR-BX,S_LR,1,17:10:00,17:10:00\n"
                    "865576-20261221-LR-BX,S_BX,2,18:00:00,18:00:00\n")
    return buf.getvalue()


SIRI_SUPPRESSION_DEMO = """<?xml version="1.0"?>
<Siri><ServiceDelivery><SituationExchangeDelivery><Situations>
  <PtSituationElement>
    <ValidityPeriod><StartTime>2026-12-20T01:27:00+01:00</StartTime>
                    <EndTime>2026-12-21T01:27:00+01:00</EndTime></ValidityPeriod>
    <Summary xml:lang="FR">Incident lors de la préparation du train : Votre TER du 21/12 sera supprimé.</Summary>
    <Description xml:lang="FR">Votre TER du 21/12 sera supprimé. Bus de substitution mis en place.</Description>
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
  <PtSituationElement>
    <Summary xml:lang="FR">Incident Nevers : Votre TER du 20/12 sera supprimé.</Summary>
    <ValidityPeriod><StartTime>2026-12-20T08:00:00+01:00</StartTime>
                    <EndTime>2026-12-20T12:00:00+01:00</EndTime></ValidityPeriod>
    <Consequences><Consequence><Affects><VehicleJourneys>
      <AffectedVehicleJourney><VehicleJourneyRef>865340</VehicleJourneyRef>
    </AffectedVehicleJourney></VehicleJourneys></Affects></Consequence></Consequences>
  </PtSituationElement>
</Situations></SituationExchangeDelivery></ServiceDelivery></Siri>
"""


class TestSoire(unittest.TestCase):
    """Niveau 2 : veille du soir (GTFS daté + situations par numéro)."""

    @classmethod
    def setUpClass(cls):
        chemin = "/tmp/gtfs_calendrier.zip"
        with open(chemin, "wb") as f:
            f.write(gtfs_zip_avec_calendrier())
        cls.gtfs = gtfs_mod.charger_gtfs(chemin)

    def test_numero_extrait_du_trip_id(self):
        numeros = sorted(c["numero"] for c in self.gtfs["circulations"])
        self.assertEqual(numeros, ["865340", "865342", "865576"])

    def test_calendrier_et_exceptions(self):
        # le 21/12/2026 (lundi) : S_TOUS retiré, S_JAMAIS ajouté
        demain = "2026-12-21"
        trains = gtfs_mod.circulations_pour_couple(
            self.gtfs, "La Réole", "Bordeaux Saint-Jean", demain)
        self.assertEqual([t["numero"] for t in trains], ["865340", "865576"])
        # le 22/12 : calendrier normal, S_JAMAIS ne circule pas
        trains = gtfs_mod.circulations_pour_couple(
            self.gtfs, "La Réole", "Bordeaux Saint-Jean", "2026-12-22")
        self.assertEqual([t["numero"] for t in trains], ["865340", "865342"])

    def test_situations_par_numero_et_par_gare(self):
        # numéros de demain : 865340 et 865576 (cf. calendrier)
        numeros = {"865340", "865576"}
        res = soire.situations_pour_demain(
            SIRI_SUPPRESSION_DEMO, "2026-12-21", numeros,
            ["La Réole", "Bordeaux Saint-Jean"])
        titres = [r["titre"] for r in res]
        # 865340 (par référence SIRI), 865872 (gare Agen du trajet ? non :
        # gares du trajet = La Réole/Bordeaux ; 865872 ne cite pas ces gares
        # et n'est pas dans numeros -> exclu). Nevers = jour 20/12 -> exclu.
        self.assertEqual(len(res), 1, titres)
        self.assertIn("865340", res[0]["numeros"])

    def test_situation_par_gare_du_trajet(self):
        xml = SIRI_SUPPRESSION_DEMO.replace(
            "Le TER n° 865872 Monsempron-Libos 09:56 Agen 10:43 du 21/12/26",
            "Le TER n° 999999 La Réole 06:49 Bordeaux 07:38 du 21/12/26")
        res = soire.situations_pour_demain(
            xml, "2026-12-21", {"865340"}, ["La Réole", "Bordeaux Saint-Jean"])
        self.assertEqual(len(res), 2)  # 865340 (numéro) + gare La Réole citée

    def test_compose_email(self):
        res = soire.situations_pour_demain(
            SIRI_SUPPRESSION_DEMO, "2026-12-21", {"865340"},
            ["La Réole", "Bordeaux Saint-Jean"])
        sujet, corps = soire.compose_email(
            "2026-12-21", "La Réole", "Bordeaux Saint-Jean",
            [{"numero": "865340", "heure_depart": "06:49", "heure_arrivee": "07:38"}],
            [], res)
        self.assertIn("suppression", sujet)
        self.assertIn("TER n° 865340 : 06:49 → 07:38", corps)
        self.assertIn("lundi 21 décembre 2026", corps)

    def test_gravite_et_publication_json(self):
        """La veille du soir publie annonces-demain.json pour l'appli web."""
        res = soire.situations_pour_demain(
            SIRI_SUPPRESSION_DEMO, "2026-12-21", {"865340"},
            ["La Réole", "Bordeaux Saint-Jean"])
        self.assertEqual(res[0]["gravite"], "rouge")  # « sera supprimé »
        chemin = "/tmp/annonces-demain.json"
        aller = [{"numero": "866821", "heure_depart": "06:49", "heure_arrivee": "07:38"}]
        soire.ecrire_annonces(chemin, "2026-12-21", "La Réole", "Bordeaux Saint-Jean",
                              aller, [], res)
        with open(chemin, encoding="utf-8") as f:
            data = json.load(f)
        self.assertEqual(data["date"], "2026-12-21")
        self.assertEqual(len(data["annonces"]), 1)
        self.assertEqual(data["annonces"][0]["numeros"], ["865340"])
        self.assertEqual(data["annonces"][0]["gravite"], "rouge")
        # liste des trains de demain pour l'affichage web
        self.assertEqual(data["aller"],
                         [{"numero": "866821", "depart": "06:49", "arrivee": "07:38"}])
        self.assertEqual(data["retour"], [])
        self.assertEqual(data["circulations"], [])

    def test_circulations_demain_compactes(self):
        donnees = {
            "calendrier": {"S1": {"2026-12-21"}},
            "circulations": [
                {"numero": "866821", "service_id": "S1",
                 "arrets": [{"gare_idx": 0, "heure": "06:49"},
                            {"gare_idx": 17, "heure": "07:38"}]},
                {"numero": "866822", "service_id": "S2",   # pas le 21/12
                 "arrets": [{"gare_idx": 0, "heure": "07:00"}]},
                {"numero": "866823", "service_id": "",
                 "arrets": [{"gare_idx": 24, "heure": "08:10"}]},
            ],
        }
        circs = soire.circulations_demain(donnees, "2026-12-21")
        self.assertEqual([c["numero"] for c in circs], ["866821", "866823"])
        self.assertEqual(circs[0]["arrets"], [[0, "06:49"], [17, "07:38"]])


class TestTravauxSIRI(unittest.TestCase):
    def test_parse_et_filtre_ligne(self):
        evenements, non_reconnus = parse_siri_sx(SIRI_SX_DEMO)
        self.assertEqual(len(evenements), 2)   # Paris-Lille hors ligne
        self.assertEqual(non_reconnus, 1)
        self.assertEqual(evenements[0]["titre"],
                         "Interruption des circulations entre Bordeaux Saint-Jean et Langon")
        self.assertEqual(evenements[0]["gravite"], "rouge")
        self.assertIn("sam. 16 janv.", evenements[0]["periode"])
        self.assertEqual(evenements[0]["gares"], ["Bordeaux Saint-Jean"])
        self.assertEqual(evenements[1]["gravite"], "orange")  # travaux -> orange

    def test_langue_francaise_et_filtre_wagen(self):
        """Le flux SIRI est multilingue : on doit afficher la variante FR.

        Piège réel (20/12/2026) : « Wagen » (voiture en allemand) contenait
        « agen » et faisait passer des messages hors ligne pour des messages
        de la ligne 44, affichés en allemand.
        """
        xml = """<Siri xmlns="http://www.siri.org.uk/siri"><SituationExchangeDelivery>
<Situations><PtSituationElement>
<Summary xml:lang="DE">Wagen nicht am Bahnsteig am Bahnhof Courville</Summary>
<Summary xml:lang="FR">Voiture non à quai en gare de Courville</Summary>
<StartTime>2026-12-19T00:00:00Z</StartTime><EndTime>2026-12-24T00:00:00Z</EndTime>
<Affects><StopPoints><StopPoint><Name>Langon</Name></StopPoint></StopPoints></Affects>
</PtSituationElement></Situations></SituationExchangeDelivery></Siri>"""
        evenements, non_reconnus = parse_siri_sx(xml)
        self.assertEqual(non_reconnus, 0)
        self.assertEqual(len(evenements), 1)
        self.assertEqual(evenements[0]["titre"], "Voiture non à quai en gare de Courville")
        # la même situation sur une gare hors ligne ne doit rien produire
        xml_hors_ligne = xml.replace("<Name>Langon</Name>", "<Name>Courville-sur-Eure</Name>")
        evts2, non2 = parse_siri_sx(xml_hors_ligne)
        self.assertEqual((evts2, non2), ([], 1))

    def test_greve_ligne_sans_gare_citee(self):
        """Annonce de grève : « ligne Bordeaux-Agen » sans nommer de gare doit passer,
        une grève sur une autre ligne doit être écartée."""
        xml = """<Siri xmlns="http://www.siri.org.uk/siri"><SituationExchangeDelivery>
<Situations><PtSituationElement>
<Summary xml:lang="FR">En raison d'un mouvement social, la circulation des trains sur la ligne Bordeaux-Agen est fortement perturbée le 22/12/2026.</Summary>
<StartTime>2026-12-22T00:00:00Z</StartTime><EndTime>2026-12-22T23:59:00Z</EndTime>
<Affects><StopPoints><StopPoint><Name>Toulouse Matabiau</Name></StopPoint></StopPoints></Affects>
</PtSituationElement></Situations></SituationExchangeDelivery></Siri>"""
        evts, non = parse_siri_sx(xml)
        self.assertEqual((len(evts), non), (1, 0))
        self.assertIn("mouvement social", evts[0]["titre"])
        self.assertEqual(evts[0]["gravite"], "orange")
        evts2, non2 = parse_siri_sx(xml.replace("Bordeaux-Agen", "Lyon-Grenoble"))
        self.assertEqual((evts2, non2), ([], 1))


class TestTrainNomade(unittest.TestCase):
    @patch.object(c, "_get", faux_get)
    def test_sans_cle(self):
        conn = c.ConnecteurTrainNomade()
        releves = conn.trains_du_jour(g.GARES_LIGNE_44)
        self.assertEqual({r["train"] for r in releves}, {"8667201", "8667202", "8667203"})
        self.assertEqual(releves[0]["source"], "Train Nomade")

    @patch.object(c, "_get", faux_get)
    def test_cache(self):
        conn = c.ConnecteurTrainNomade()
        conn.trains_du_jour(g.GARES_LIGNE_44)
        with patch.object(c, "_get", self.fail):
            conn.trains_du_jour(g.GARES_LIGNE_44)


class TestCollecteur(unittest.TestCase):
    @patch.object(c, "_get", faux_get)
    def test_sans_token_nomade_primaire(self):
        col = c.Collecteur(None, g.GARES_LIGNE_44)
        releves, source = col.prochains_departs("x")
        self.assertEqual(source, "Train Nomade")
        self.assertEqual(len(releves), 3)

    @patch.object(c, "_get", faux_get)
    def test_avec_token_sncf_primaire(self):
        col = c.Collecteur("fake", g.GARES_LIGNE_44)
        releves, source = col.prochains_departs("stop_area:OCE:SA:87581009")
        self.assertEqual(source, "API SNCF")
        self.assertEqual(releves[0]["destination"], "Agen")
        self.assertEqual(releves[0]["retard_min"], 7)
        self.assertEqual(releves[0]["statut"], "delayed")

    @patch.object(c, "_get", faux_get)
    def test_quota_epuise_bascule(self):
        col = c.Collecteur("fake", g.GARES_LIGNE_44)
        col.sncf.quota.limite = 0
        _, source = col.prochains_departs("stop_area:OCE:SA:87581009")
        self.assertEqual(source, "Train Nomade")

    def test_quota(self):
        conn = c.ConnecteurSNCF("fake-token")
        conn.quota.limite = 2
        conn.quota.consommer()
        conn.quota.consommer()
        with self.assertRaises(c.QuotaError):
            conn.quota.consommer()

    def test_surveiller_mon_trajet(self):
        releves = [
            {"train": "8667201", "arrets": ["Bordeaux Saint-Jean", "Bègles", "Beautiran", "Langon", "Marmande", "Agen"]},
            {"train": "8667202", "arrets": ["Marmande", "Tonneins", "Aiguillon", "Agen"]},
        ]
        aller = surveiller("Beautiran", "Agen", releves)
        self.assertEqual([r["train"] for r in aller], ["8667201"])
        retour = surveiller("Agen", "Beautiran", releves)
        self.assertEqual(retour, [])


class TestBase(unittest.TestCase):
    def setUp(self):
        self.con = db.ouvrir(":memory:")

    def test_releve_et_stats(self):
        r = {"train": "8667201", "heure_theorique": "07:24", "retard_min": 6,
             "statut": "retarde", "source": "Train Nomade", "releve_a": "07:10"}
        db.enregistrer_releve(self.con, r, "Bordeaux Saint-Jean", jour="2026-12-14")
        db.enregistrer_releve(self.con, {**r, "train": "8667202", "retard_min": 0,
                                         "statut": "à l'heure"}, "Langon", jour="2026-12-14")
        db.enregistrer_releve(self.con, {**r, "train": "8667203", "statut": "supprime"},
                              "Agen", jour="2026-12-14")
        stats = db.ponctualite(self.con)
        self.assertEqual(stats["total"], 3)
        self.assertEqual(stats["ponctualite_pct"], 33.3)
        self.assertEqual(stats["suppressions"], 1)

    def test_evenements_travaux(self):
        ev = {"titre": "Interruption Bordeaux - Langon",
              "periode": "sam. 16 janv. → dim. 17 janv. 2027",
              "gares": ["Bordeaux Saint-Jean", "Langon"],
              "substitution": "Autocars", "source": "SIRI SX Lite SNCF (open data)",
              "gravite": "rouge"}
        db.enregistrer_evenement(self.con, ev)
        db.enregistrer_evenement(self.con, ev)  # doublon -> ignoré
        liste = db.evenements(self.con)
        self.assertEqual(len(liste), 1)
        self.assertEqual(liste[0]["gravite"], "rouge")
        self.assertEqual(liste[0]["gares"], ["Bordeaux Saint-Jean", "Langon"])

    def test_abonnements(self):
        db.ajouter_abonnement(self.con, "moi@mail.fr", "Langon", "Bordeaux Saint-Jean", 5)
        db.ajouter_abonnement(self.con, "moi@mail.fr", "Langon", "Bordeaux Saint-Jean", 10)
        actifs = db.abonnements_actifs(self.con)
        self.assertEqual(len(actifs), 1)  # même couple -> remplacé
        self.assertEqual(actifs[0]["seuil"], 10)
        self.assertEqual(actifs[0]["depart"], "Langon")


class TestAlertes(unittest.TestCase):
    def setUp(self):
        self.con = db.ouvrir(":memory:")
        db.ajouter_abonnement(self.con, "moi@mail.fr", "Beautiran", "Agen", 5)

    def releves(self):
        return [
            {"train": "8667201", "retard_min": 6, "supprime": False,
             "arrets": ["Bordeaux Saint-Jean", "Bègles", "Beautiran", "Langon", "Marmande", "Agen"],
             "source": "Train Nomade", "releve_a": "07:10"},
            {"train": "8667202", "retard_min": 0, "supprime": True,
             "arrets": ["Agen", "Aiguillon", "Tonneins", "Marmande", "Langon", "Beautiran",
                        "Bordeaux Saint-Jean"],
             "source": "Train Nomade", "releve_a": "07:10"},
        ]

    def test_alerte_retard_et_suppression(self):
        emis = alertes.verifier_abonnes(self.con, self.releves())
        # 8667201 : retard 6 > seuil 5 sur l'aller ; 8667202 : suppression sur le retour
        self.assertEqual(emis, 2)

    def test_anti_spam(self):
        alertes.verifier_abonnes(self.con, self.releves())
        emis = alertes.verifier_abonnes(self.con, self.releves())  # 2e passage
        self.assertEqual(emis, 0)  # déjà notifié aujourd'hui

    def test_travaux_notifies(self):
        travaux = [{"titre": "Interruption Bordeaux - Langon",
                    "periode": "sam. 16 janv. → dim. 17 janv. 2027",
                    "gares": ["Beautiran", "Langon"],
                    "substitution": "Autocars", "source": "SIRI", "gravite": "rouge"}]
        emis = alertes.verifier_abonnes(self.con, self.releves(), travaux)
        self.assertEqual(emis, 3)  # retard + suppression + travaux (gare du couple)

    def test_envoi_smtp_simule(self):
        envoi = alertes.EnvoiEmail()
        self.assertFalse(envoi.configure)  # pas de SMTP en test -> mode journal
        with patch.object(alertes.EnvoiEmail, "envoyer", return_value=True) as m:
            emis = alertes.verifier_abonnes(self.con, self.releves(), envoi=envoi)
            self.assertEqual(emis, 2)
            self.assertEqual(m.call_count, 2)
            sujet = m.call_args_list[0][0][1]
            self.assertIn("retardé", sujet)


class TestAPI(unittest.TestCase):
    def setUp(self):
        self.etat = api.Etat(":memory:", None)
        db.enregistrer_evenement(self.etat.con,
                                 {"titre": "Travaux Marmande", "periode": "décembre 2026",
                                  "gares": ["Marmande"], "substitution": "Aucune",
                                  "source": "SIRI", "gravite": "orange"})

    @patch.object(c, "_get", faux_get)
    def test_en_direct_sans_cle(self):
        rep = self.etat.en_direct("Beautiran", "Agen", "aller")
        self.assertEqual([t["numero"] for t in rep["trains"]], ["8667201"])
        self.assertEqual(rep["trains"][0]["retard_min"], 6)
        self.assertEqual(rep["trains"][0]["source"], "Train Nomade")

    @patch.object(c, "_get", faux_get)
    def test_en_direct_retour(self):
        rep = self.etat.en_direct("Beautiran", "Agen", "retour")
        self.assertEqual(rep["depart"], "Agen")
        self.assertEqual(rep["arrivee"], "Beautiran")
        self.assertEqual(rep["trains"], [])  # aucun train Agen->Beautiran dans les relevés

    def test_travaux_et_regularite(self):
        evs = self.etat.travaux()
        self.assertEqual([e["titre"] for e in evs], ["Travaux Marmande"])
        self.assertIn("total", self.etat.regularite())

    @patch.object(c, "_get", faux_get)
    def test_serveur_http_endpoints(self):
        import http.server
        self.etat.collecteur = c.Collecteur(None, g.GARES_LIGNE_44)
        api.Handler.etat = self.etat
        serveur = http.server.HTTPServer(("127.0.0.1", 0), api.Handler)
        port = serveur.server_address[1]
        threading.Thread(target=serveur.serve_forever, daemon=True).start()
        try:
            base = f"http://127.0.0.1:{port}"
            rep = json.loads(urllib.request.urlopen(
                base + "/api/ligne44/en-direct?depart=Beautiran&arrivee=Agen").read())
            self.assertEqual([t["numero"] for t in rep["trains"]], ["8667201"])
            rep = json.loads(urllib.request.urlopen(base + "/api/ligne44/gares").read())
            self.assertEqual(len(rep["gares"]), 25)
            rep = json.loads(urllib.request.urlopen(base + "/api/ligne44/travaux").read())
            self.assertEqual(len(rep["evenements"]), 1)
            # POST abonnement
            req = urllib.request.Request(
                base + "/api/ligne44/abonnements",
                data=json.dumps({"email": "x@mail.fr", "depart": "Langon",
                                 "arrivee": "Bordeaux Saint-Jean", "seuil": 5}).encode(),
                headers={"Content-Type": "application/json"})
            rep = json.loads(urllib.request.urlopen(req).read())
            self.assertTrue(rep["ok"])
            try:
                urllib.request.urlopen(base + "/api/inconnu")
                self.fail("404 attendu")
            except urllib.error.HTTPError as e:
                self.assertEqual(e.code, 404)
        finally:
            serveur.shutdown()


class TestFicheHoraires(unittest.TestCase):
    """Lecture de la fiche PDF SNCF des circulations adaptées (ligne 44)."""

    @classmethod
    def setUpClass(cls):
        import datetime
        import fiche
        cls.fiche = fiche
        # date figurée : la fiche d'exemple concerne le 21/12/2026, vue du 20/12
        class DateFixe:
            @staticmethod
            def today():
                return datetime.date(2026, 12, 20)
        cls.fiche.date = DateFixe
        with open("fixtures/fiche_l44_adaptee.txt", encoding="utf-8") as f:
            cls.texte = f.read()
        cls.parse = fiche.parser_fiche(cls.texte)

    def test_dates_de_la_fiche(self):
        self.assertIsNotNone(self.parse)
        self.assertEqual(self.parse["circulations_le"], "2026-12-21")
        self.assertEqual(self.parse["mise_a_jour"], "2026-12-19")
        self.assertEqual(len(self.parse["sens"]), 2)

    def test_deux_sens(self):
        a, r = self.parse["sens"]
        self.assertEqual((a["provenance"], a["destination"]),
                         ("Agen", "Bordeaux Saint-Jean"))
        self.assertEqual((r["provenance"], r["destination"]),
                         ("Bordeaux Saint-Jean", "Agen"))
        self.assertEqual(len(a["circulations"]), 12)
        self.assertEqual(len(r["circulations"]), 11)

    def test_train_866804_renommage_et_horaires(self):
        a = self.parse["sens"][0]
        t = next(c for c in a["circulations"] if c["numero"] == "866804")
        self.assertEqual(t["type"], "train")
        arrets = dict(t["arrets"])
        self.assertEqual(arrets["Agen"], "06:04")
        self.assertEqual(arrets["La Réole"], "06:49")
        self.assertEqual(arrets["Bordeaux Saint-Jean"], "07:37")
        self.assertEqual(arrets["Port-Sainte-Marie"], "06:16")  # renommage
        # gares non desservies absentes des arrêts
        self.assertNotIn("Bègles", arrets)

    def test_autocars_reperes(self):
        a, r = self.parse["sens"]
        cars_a = [c for c in a["circulations"] if c["type"] == "car"]
        self.assertEqual([c["numero"] for c in cars_a],
                         ["454826", "454830", "454832"])
        # le car 454832 s'arrête à Marmande, pas au-delà
        self.assertEqual(dict(cars_a[2]["arrets"])["Marmande"], "21:21")
        car_r = next(c for c in r["circulations"] if c["numero"] == "454803")
        self.assertEqual(car_r["type"], "car")

    def test_fiche_illisible(self):
        self.assertIsNone(self.fiche.parser_fiche("Bla bla sans circulations"))
        self.assertIsNone(self.fiche.parser_fiche(""))

    def test_decoupages_du_vrai_pdf(self):
        """Le runner découpe « L44 CAR » sur deux lignes et met la date
        de mise à jour sur une seule ligne : le parser doit résister."""
        variant = self.texte.replace("Mise à\nJour le\n19/12/2026",
                                     "Mise à jour le 19/12/2026")
        variant = variant.replace("454826\nL44 CAR\nAgen",
                                  "454826\nL44\nCAR\nAgen")
        parsed = self.fiche.parser_fiche(variant)
        self.assertEqual(parsed["mise_a_jour"], "2026-12-19")
        a, r = parsed["sens"]
        cars_a = [c for c in a["circulations"] if c["type"] == "car"]
        self.assertIn("454826", [c["numero"] for c in cars_a])
        # l'autocar 454830 garde bien ses arrêts La Réole -> Bordeaux
        c = next(c for c in a["circulations"] if c["numero"] == "454830")
        arrets = dict(c["arrets"])
        self.assertEqual(arrets["La Réole"], "20:18")
        self.assertEqual(arrets["Bordeaux Saint-Jean"], "21:24")

    def test_candidats_urls(self):
        urls = self.fiche.candidats_urls()
        self.assertGreaterEqual(len(urls), 18)
        # les deux graphies observées chez la SNCF, avec et sans espace
        self.assertIn("https://ter-fiches-horaires.sncf.fr/publish/"
                      "Affiche_TERNA_L%2044_Bordeaux_Agen.pdf", urls)
        self.assertIn("https://ter-fiches-horaires.sncf.fr/publish/"
                      "Affiche_TERNA_L44_Bordeaux_Agen_v2.pdf", urls)

    def test_pour_demain_touve_la_bonne_fiche(self):
        """Le job essaie les adresses jusqu'à trouver celle du bon jour."""
        texte_v2 = self.texte.replace("LUNDI 21", "DIMANCHE 20")
        appels = []
        def faux_telecharger(url, timeout=60):
            appels.append(url)
            if url.endswith("_v2.pdf"):
                return b"pdf-factice"
            raise OSError("404")
        def faux_extraire(data):
            return texte_v2
        self.fiche.telecharger = faux_telecharger
        self.fiche.extraire_texte = faux_extraire
        try:
            parsed = self.fiche.pour_demain("2026-12-20")
            self.assertEqual(parsed["circulations_le"], "2026-12-20")
            self.assertTrue(parsed["url"].endswith("_v2.pdf"))
            # une fiche pour un autre jour est ignorée
            self.assertIsNone(self.fiche.pour_demain("2026-12-25"))
            self.assertGreater(len(appels), 0)
        finally:
            import importlib
            importlib.reload(self.fiche)


if __name__ == "__main__":
    unittest.main(verbosity=2)
