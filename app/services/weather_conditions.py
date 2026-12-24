"""
WOURI — Source de vérité unique pour les textes/seuils météo (issue #356).

Regroupe les deux logiques de conseil météo qui existaient dupliquées :
  - Classification EXCLUSIVE (une seule condition retenue par priorité) :
    utilisée par le chat (`meteo_injector.build_meteo_bambara`), messages
    narratifs bambara + français. Le texte bambara est validé nativement
    (process ADR-0014) — NE PAS modifier une chaîne bam sans re-validation.
  - Conseils CUMULABLES (pluie + température + orage évalués indépendamment) :
    utilisés par l'API REST (`weather.generate_farming_advice`), français
    uniquement.

Ce ne sont pas deux traductions du même verdict : les seuils et la
sémantique (exclusif vs cumulable) diffèrent réellement (cf. issue #356).
Ce module centralise les DEUX pour qu'il n'existe plus qu'un seul endroit
où lire/modifier un texte ou un seuil météo, sans forcer une fusion des
deux logiques qui casserait soit le dioula validé, soit le comportement
actuel de l'API REST.

Issue #530 — STATUT DU RÉGIME CUMULABLE : conservé, sans consommateur à ce
jour. Relevé avant de trancher (recherche sur tout le dépôt) :

  - `advice` est produit à chaque appel de `weather.get_weather()` et ne sort
    que par `GET /api/weather/{city}` et `GET /api/weather/` ;
  - `whatsapp-server/` ne contient aucune occurrence de « weather » : le bot,
    c'est-à-dire le produit, n'appelle jamais cette route ;
  - `templates/index.html:502` l'appelle mais ne lit que `city`,
    `temperature` et `weather_description` — jamais `advice` ;
  - la plateforme API produit (ADR-0030) modélise des OBSERVATIONS
    (`convex/schema/weather.ts`, variables SODEXAM), pas une phrase de
    conseil : elle ne consommera pas ce champ non plus.

**Il n'est pas branché sur le parcours conversationnel, et ne doit pas
l'être** : le chat sert déjà un message météo (régime exclusif ci-dessus), et
y ajouter le régime cumulable reviendrait à fusionner les deux — ce que #356
a explicitement refusé — et exigerait une formulation dioula que personne n'a
validée (ADR-0014). Deux garde-fous le verrouillent dans
`tests/unit/test_meteo_sans_prescription.py`.

**Préalable à toute mise en service future** : la zone morte de température
du constat C-12 — `TEMP_ADVICE_FR` teste `> 35`, `> 30`, `< 20`, donc
l'intervalle [20, 30] ne produit AUCUN conseil de température alors que c'est
la plage la plus fréquente en Côte d'Ivoire. La corriger suppose un seuil et
un message sourcés agronomiquement (même dette que ADR-0038 §5) : rien n'est
inventé ici.

Issue #357 (conversion météo en langage simple, dioula+FR uniquement pour
ce lot) : `MeteoCondition.bam_template`/`fr_template` EST la table
condition → message par langue demandée. Anglais (ADR-0015 EnglishHandler,
DeepSeek direct sans cascade IVR) et les 6 autres langues ivoiriennes
déclarées dans `SUPPORTED_LANGUAGES` restent hors périmètre de ce lot —
décision explicite, pas un oubli. Ajouter une langue = ajouter un champ
`{lang}_template` à `MeteoCondition` (pas de moteur de règles générique
tant qu'une 3e langue n'est pas réellement demandée).
"""
from __future__ import annotations

from app.config import get_settings
from dataclasses import dataclass
from enum import Enum
from typing import Callable


class FenetreMeteo(str, Enum):
    """Fenêtre temporelle du cumul de précipitation classé (issue #524).

    Un nombre de millimètres ne dit rien sans la durée sur laquelle il a été
    cumulé : l'appelant déclare ici CE QU'IL MESURE, et `classify_meteo`
    choisit le jeu de seuils correspondant.
    """

    #: Cumul attendu de l'heure courante à `meteo_window_end_hour`
    #: (`precipitation_attendue`, issue #517 / ADR-0038).
    JOUR_RESTANT = "jour_restant"
    #: Cumul de la journée entière de demain (`precipitation_sum`, issue #355).
    JOURNALIER = "journalier"


@dataclass(frozen=True)
class SeuilsPrecipitation:
    """Seuils de précipitation attachés à UNE fenêtre temporelle (issue #524)."""

    grosse_pluie_mm: float
    pluie_legere_mm: float


@dataclass(frozen=True)
class MeteoCondition:
    key: str
    # (temp, precip, code, seuils) -> bool. `seuils` est le jeu de la fenêtre
    # déclarée par l'appelant (#524) ; le seuil de chaleur, qui porte sur un
    # maximum et non sur un cumul, reste global au module.
    predicate: Callable[[float, float, int, SeuilsPrecipitation], bool]
    bam_template: str
    fr_template: str


# Cascade exclusive : évaluée dans l'ordre, la première condition qui
# matche gagne. Ordre identique à l'ancien if/elif de build_meteo_bambara —
# ne pas réordonner sans revalider le comportement.
# Textes bambara copiés à l'identique (process ADR-0014, dioula validé).
# Seuils de classification (issue #517, ADR-0038).
#
# Lus depuis la config plutot qu'ecrits dans les predicats : contrainte
# docs/constraints.md §1.2 (aucune donnee metier en dur). Captures au niveau
# module — les lambdas ci-dessous les referencent par nom, donc un test peut
# les substituer via monkeypatch sur ce module.
#
# ⚠ NON SOURCES : valeurs heritees, jamais validees agronomiquement.
# Dette tracee ADR-0038 §5.
#
# C'est parce que ces seuils ne distinguent NI culture, NI stade, NI zone que les
# messages ci-dessous ne prescrivent plus d'acte de production. Regle appliquee :
# **garder ce qui protege, retirer ce qui prescrit**. Mettre sa recolte a l'abri
# d'un orage ou se proteger du soleil vaut quelle que soit la culture ; semer,
# preparer un champ ou irriguer n'en valent pas moins — mais cela depend de la
# culture, du stade et de la zone, que ces seuils ignorent.
# Garde-fou de non-reintroduction : tests/unit/test_meteo_sans_prescription.py.
#
# Issue #524 : DEUX jeux de seuils de précipitation, un par fenêtre temporelle.
# Un cumul de 5 mm attendu d'ici la fin de journée et un cumul de 5 mm sur les
# 24 h de demain ne décrivent pas le même phénomène ; un réglage unique ne peut
# pas être juste pour les deux. Les valeurs par défaut restent identiques —
# les différencier est une décision agronomique, cf. `app/config.py`.
_s = get_settings()
# Fenêtre intra-journalière (`FenetreMeteo.JOUR_RESTANT`).
SEUIL_GROSSE_PLUIE_MM = _s.meteo_seuil_grosse_pluie_mm
SEUIL_PLUIE_LEGERE_MM = _s.meteo_seuil_pluie_legere_mm
# Journée entière (`FenetreMeteo.JOURNALIER`).
SEUIL_GROSSE_PLUIE_MM_JOURNALIER = _s.meteo_seuil_grosse_pluie_mm_journalier
SEUIL_PLUIE_LEGERE_MM_JOURNALIER = _s.meteo_seuil_pluie_legere_mm_journalier
# Maximum de température : même grandeur quelle que soit la fenêtre, un seul seuil.
SEUIL_CHALEUR_C = _s.meteo_seuil_chaleur_c


def seuils_pour(fenetre: FenetreMeteo) -> SeuilsPrecipitation:
    """Jeu de seuils de précipitation de la fenêtre demandée (issue #524).

    Lit les constantes du module À L'APPEL (et non une table figée à l'import) :
    c'est ce qui permet à un test de substituer un seuil par monkeypatch, comme
    le faisaient déjà les lambdas de la cascade.
    """
    if fenetre is FenetreMeteo.JOURNALIER:
        return SeuilsPrecipitation(
            grosse_pluie_mm=SEUIL_GROSSE_PLUIE_MM_JOURNALIER,
            pluie_legere_mm=SEUIL_PLUIE_LEGERE_MM_JOURNALIER,
        )
    return SeuilsPrecipitation(
        grosse_pluie_mm=SEUIL_GROSSE_PLUIE_MM,
        pluie_legere_mm=SEUIL_PLUIE_LEGERE_MM,
    )


METEO_CONDITIONS: list[MeteoCondition] = [
    MeteoCondition(
        "orage",
        lambda temp, precip, code, seuils: code >= 95,
        "{city} kɔnɔ sanfɛla bɛ na. Aw ka aw ka dòn ni aw ka fɛnw bɛɛ lakana joona!",
        "Un orage arrive sur {city}. Mettez à l'abri vos grains et affaires immédiatement !",
    ),
    MeteoCondition(
        "grosse_pluie",
        lambda temp, precip, code, seuils: code >= 61 or precip > seuils.grosse_pluie_mm,
        "{city} kɔnɔ sanji bɛ na. Aw ka aw ka dòn ni aw ka fɛnw lakana, sanji bɛ se ka u bɔsi.",
        "La pluie arrive sur {city}. Protégez vos grains et affaires.",
    ),
    MeteoCondition(
        "pluie_legere",
        lambda temp, precip, code, seuils: code >= 51 or precip > seuils.pluie_legere_mm,
        "{city} kɔnɔ sanji fɛrɛn bɛ na.",
        "Légère pluie sur {city}.",
    ),
    MeteoCondition(
        "couvert",
        lambda temp, precip, code, seuils: code == 3,
        "{city} kɔnɔ sankolo bɛ fara. Sanji bɛ se ka na.",
        "Ciel couvert sur {city}. La pluie peut venir.",
    ),
    MeteoCondition(
        "chaleur",
        lambda temp, precip, code, seuils: temp > SEUIL_CHALEUR_C,
        "{city} kɔnɔ tile ka jugu, sanji tɛ. Aw ka aw ka sɛnɛ kalan dɔn kosɛbɛ ani aw yɛrɛw lakana tile la.",
        "Chaleur intense sur {city}, pas de pluie. Protégez-vous du soleil.",
    ),
    MeteoCondition(
        "degage",
        lambda temp, precip, code, seuils: True,
        "{city} kɔnɔ tile bɛ ɲɛ, sanji tɛ sisan.",
        "Ciel dégagé sur {city}, pas de pluie.",
    ),
]


def classify_meteo(
    temperature: float,
    precipitation: float,
    weather_code: int,
    fenetre: FenetreMeteo = FenetreMeteo.JOUR_RESTANT,
) -> MeteoCondition:
    """Retourne la première condition exclusive qui matche (cascade priorisée).

    `fenetre` déclare sur quelle durée `precipitation` a été cumulée (#524) et
    sélectionne le jeu de seuils correspondant. Le défaut `JOUR_RESTANT` est la
    fenêtre historique (ADR-0038) : il préserve le comportement des appelants
    antérieurs à #524.
    """
    seuils = seuils_pour(fenetre)
    for condition in METEO_CONDITIONS:
        if condition.predicate(temperature, precipitation, weather_code, seuils):
            return condition
    return METEO_CONDITIONS[-1]  # inatteignable ("degage" est toujours vrai)


# ── Conseils cumulables FR (API REST) — axes indépendants, seuils propres ──
# Copiés à l'identique depuis l'ancien generate_farming_advice (weather.py).
RAIN_ADVICE_FR: list[tuple[float | None, str]] = [
    (10, "Fortes pluies prévues. Évitez les travaux au champ et protégez vos récoltes."),
    (2, "Pluies modérées."),
    (0, "Légères pluies."),
    (None, "Pas de pluie prévue."),
]

TEMP_ADVICE_FR: list[tuple[str, float | None, str]] = [
    ("gt", 35, "Chaleur intense. Travaillez tôt le matin ou tard le soir. Hydratez-vous."),
    ("gt", 30, "Température chaude."),
    ("lt", 20, "Température fraîche."),
]

STORM_ADVICE_FR = "Orages prévus. Mettez vos outils à l'abri et évitez les zones découvertes."
STORM_THRESHOLD_CODE = 95
