"""Seuils de précipitation distincts selon la fenêtre temporelle (issue #524).

`classify_meteo` reçoit un nombre de millimètres depuis deux chemins qui ne
mesurent PAS la même durée :

  - `build_meteo_bambara` → cumul attendu de l'heure courante à la fin de
    journée locale (`precipitation_attendue`, issue #517 / ADR-0038) ;
  - `build_meteo_prevision` → cumul de la journée ENTIÈRE de demain
    (`precipitation_sum` d'Open-Meteo, 24 h, issue #355).

Avant #524, un seul réglage gouvernait les deux. Resserrer le seuil pour la
fenêtre intra-journalière déplaçait donc, sans que personne ne l'ait demandé,
la classification de la prévision à 24 h — et inversement.

Ces tests gardent la SÉPARATION des deux réglages, pas leurs valeurs : les
valeurs par défaut restent identiques et non sourcées agronomiquement (dette
tracée ADR-0038 §5).
"""
from __future__ import annotations

import pytest

from app.services import weather_conditions as wc
from app.services.chat.meteo_injector import (
    build_meteo_bambara,
    build_meteo_prevision,
)

VILLE = "Bouaké"


def _textes_attendus() -> dict[str, str]:
    """Texte FR exact de chaque condition pour VILLE, lu dans les templates.

    Évite d'écrire les phrases en dur dans le test : c'est la condition
    SERVIE qu'on vérifie, pas une chaîne de caractères.
    """
    return {c.key: c.fr_template.format(city=VILLE) for c in wc.METEO_CONDITIONS}


def _fenetre_du_jour(precip_mm: float) -> dict:
    """Météo au format `get_weather()` : cumul ATTENDU sur la fin de journée.

    Code 0 et température modérée pour que seule la précipitation décide.
    """
    return {
        "city": VILLE,
        "weather_code_attendu": 0,
        "temperature_max_attendue": 28.0,
        "precipitation_attendue": precip_mm,
        # Mesure instantanée conservée par get_weather() — ne doit pas être lue
        # ici (le repli ne joue que si la fenêtre est absente).
        "weather_code": 0,
        "temperature": 28.0,
        "precipitation": 0.0,
    }


def _prevision_journaliere(precip_mm: float) -> dict:
    """Prévision J+1 au format `get_weather_forecast_tomorrow()` : cumul 24 h."""
    return {
        "city": VILLE,
        "date": "2026-09-12",
        "weather_code": 0,
        "temperature_max": 28.0,
        "temperature_min": 22.0,
        "precipitation_probability": 60,
        "precipitation_mm": precip_mm,
    }


# ─────────────────────────────────────────────────────────────────────────────
# Le défaut : un seul réglage pour deux fenêtres
# ─────────────────────────────────────────────────────────────────────────────


def test_resserrer_la_fenetre_du_jour_ne_deplace_pas_la_prevision_24h(monkeypatch):
    """Recalibrer l'intra-journalier laisse la prévision à 24 h où elle était.

    3 mm sur la fin de journée est une averse ; 3 mm sur 24 h est une pluie
    faible. Resserrer le seuil à 2 mm pour la première ne doit rien changer à
    la seconde.
    """
    monkeypatch.setattr(wc, "SEUIL_GROSSE_PLUIE_MM", 2.0)
    textes = _textes_attendus()

    _, fr_jour = build_meteo_bambara(_fenetre_du_jour(3.0), VILLE)
    _, fr_prevision = build_meteo_prevision(_prevision_journaliere(3.0), VILLE)

    # Le réglage resserré s'applique bien à la fenêtre qu'il désigne…
    assert fr_jour == textes["grosse_pluie"]
    # …et à elle seule.
    assert textes["pluie_legere"] in fr_prevision
    assert textes["grosse_pluie"] not in fr_prevision


def test_resserrer_le_journalier_ne_deplace_pas_la_fenetre_du_jour(monkeypatch):
    """Et réciproquement : le réglage 24 h ne gouverne que la prévision."""
    monkeypatch.setattr(wc, "SEUIL_GROSSE_PLUIE_MM_JOURNALIER", 2.0)
    textes = _textes_attendus()

    _, fr_jour = build_meteo_bambara(_fenetre_du_jour(3.0), VILLE)
    _, fr_prevision = build_meteo_prevision(_prevision_journaliere(3.0), VILLE)

    assert textes["grosse_pluie"] in fr_prevision
    assert fr_jour == textes["pluie_legere"]


def test_les_deux_fenetres_ont_chacune_leur_reglage_en_configuration():
    """Les quatre seuils vivent en configuration, aucun en dur dans le code."""
    from app.config import get_settings

    settings = get_settings()
    assert settings.meteo_seuil_grosse_pluie_mm == wc.SEUIL_GROSSE_PLUIE_MM
    assert settings.meteo_seuil_pluie_legere_mm == wc.SEUIL_PLUIE_LEGERE_MM
    assert (
        settings.meteo_seuil_grosse_pluie_mm_journalier
        == wc.SEUIL_GROSSE_PLUIE_MM_JOURNALIER
    )
    assert (
        settings.meteo_seuil_pluie_legere_mm_journalier
        == wc.SEUIL_PLUIE_LEGERE_MM_JOURNALIER
    )


def test_la_fenetre_demandee_choisit_le_jeu_de_seuils(monkeypatch):
    """`classify_meteo` classe selon la fenêtre que l'appelant déclare."""
    monkeypatch.setattr(wc, "SEUIL_GROSSE_PLUIE_MM", 2.0)
    monkeypatch.setattr(wc, "SEUIL_GROSSE_PLUIE_MM_JOURNALIER", 20.0)

    assert wc.classify_meteo(28.0, 3.0, 0, wc.FenetreMeteo.JOUR_RESTANT).key == "grosse_pluie"
    assert wc.classify_meteo(28.0, 3.0, 0, wc.FenetreMeteo.JOURNALIER).key == "pluie_legere"


def test_la_fenetre_par_defaut_reste_celle_du_jour_restant(monkeypatch):
    """Sans fenêtre déclarée, le comportement historique est conservé.

    Garde-fou de rétrocompatibilité : les appelants antérieurs à #524
    classaient la fenêtre intra-journalière.
    """
    monkeypatch.setattr(wc, "SEUIL_GROSSE_PLUIE_MM", 2.0)
    monkeypatch.setattr(wc, "SEUIL_GROSSE_PLUIE_MM_JOURNALIER", 20.0)

    assert wc.classify_meteo(28.0, 3.0, 0).key == "grosse_pluie"


# ─────────────────────────────────────────────────────────────────────────────
# Non-régression : les valeurs servies aujourd'hui ne bougent pas
#
# La borne exacte mesurée dans l'issue #524 (« > 5 » strict) doit rester la
# même sur les DEUX chemins tant que la configuration n'est pas modifiée.
# ─────────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "precip_mm,condition",
    [(4.9, "pluie_legere"), (5.0, "pluie_legere"), (5.1, "grosse_pluie")],
)
def test_borne_inchangee_sur_la_fenetre_du_jour(precip_mm, condition):
    _, fr = build_meteo_bambara(_fenetre_du_jour(precip_mm), VILLE)
    assert fr == _textes_attendus()[condition]


@pytest.mark.parametrize(
    "precip_mm,condition",
    [(4.9, "pluie_legere"), (5.0, "pluie_legere"), (5.1, "grosse_pluie")],
)
def test_borne_inchangee_sur_la_prevision_journaliere(precip_mm, condition):
    _, fr = build_meteo_prevision(_prevision_journaliere(precip_mm), VILLE)
    assert _textes_attendus()[condition] in fr
