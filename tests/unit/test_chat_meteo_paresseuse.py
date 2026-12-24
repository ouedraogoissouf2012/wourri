"""La météo n'est chargée que lorsqu'une réponse l'exploite (issue #538).

`ChatService.process` appelait `get_weather(city)` pour 100 % des requêtes,
avant même de savoir quel handler répondrait — donc pour une question de date,
une entrée de corpus sans tag météo ou une question escaladée, qui n'en font
aucun usage. Le cache de 15 min absorbe l'essentiel, mais le premier appel de
chaque fenêtre coûte jusqu'à 5 s sur le chemin critique.

**Ce fichier est d'abord une non-régression.** Chaque cas vérifie DEUX choses :

  1. le texte servi à l'agriculteur, caractère pour caractère ;
  2. le nombre d'appels réseau à Open-Meteo.

Les assertions de texte passent AVANT comme APRÈS le correctif : c'est la
preuve que la paresse ne change pas la réponse. Seules les assertions de
comptage basculent de rouge à vert.
"""
from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.models.schemas import Language
from app.services.chat.nlu_preprocessor import NLUResult
from app.services.chat_service import ChatService

# Météo telle que `get_weather()` la renvoie : clés instantanées + clés de
# fenêtre (issue #517). Code 0 / 28 °C / 0 mm → condition `degage`.
METEO = {
    "city": "Bouaké",
    "region": "Vallée du Bandama",
    "temperature": 28.0,
    "humidity": 70,
    "precipitation": 0.0,
    "wind_speed": 5.0,
    "weather_code": 0,
    "weather_description": "Ciel dégagé",
    "advice": "Pas de pluie prévue. Température chaude.",
    "weather_code_attendu": 0,
    "temperature_max_attendue": 28.0,
    "precipitation_attendue": 0.0,
}

# Texte météo attendu pour cette donnée, lu dans les templates plutôt qu'écrit
# en dur : c'est la condition servie qu'on vérifie.
from app.services.weather_conditions import METEO_CONDITIONS  # noqa: E402

TEXTE_METEO_FR = next(
    c.fr_template for c in METEO_CONDITIONS if c.key == "degage"
).format(city="Bouaké")


def _nlu(intent: str | None, concepts: dict | None = None) -> NLUResult:
    return NLUResult(
        message_for_deepseek="question",
        intent=intent,
        concepts=concepts if concepts is not None else {},
    )


def _compteur_meteo() -> AsyncMock:
    """Double de `get_weather` qui compte ses appels."""
    return AsyncMock(return_value=METEO)


def _entree_corpus(bam: str, fr: str) -> dict:
    return {
        "id": "IVR-TEST-001",
        "reponse_bambara": bam,
        "reponse_fr": fr,
        "cultures": "CULTURE_RIZ",
    }


# ─────────────────────────────────────────────────────────────────────────────
# Chemins qui n'exploitent PAS la météo : aucun appel réseau
# ─────────────────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_reponse_ivr_sans_tag_meteo_ne_charge_pas_la_meteo():
    """193 entrées de corpus sur 197 n'ont aucun tag météo."""
    meteo = _compteur_meteo()
    entree = _entree_corpus("Aw ye malo sɛnɛ.", "Semez le riz.")

    with (
        patch("app.services.weather.get_weather", new=meteo),
        patch(
            "app.services.chat_service.preprocess_nlu",
            return_value=_nlu("CONSEIL_PRODUCTION", {"CULTURE_RIZ": True}),
        ),
        patch(
            "app.services.corpus_service.chercher_reponse_ivr",
            return_value=entree,
        ),
        patch("app.services.corpus_service.get_phrases_for_intent", return_value=[]),
        patch(
            "app.services.chat.ivr_searcher.get_conseil_saisonnier",
            return_value=None,
        ),
    ):
        result = await ChatService().process(
            "question", city="Bouaké", language=Language.BOTH, include_audio=False,
        )

    # Non-régression : la réponse servie est inchangée.
    assert result.response == "Semez le riz."
    assert result.response_dioula == "Aw ye malo sɛnɛ."
    assert result.meta["source"] == "ivr_exact"
    # Le gain : aucun appel à Open-Meteo pour une réponse qui l'ignore.
    assert meteo.await_count == 0


@pytest.mark.asyncio
async def test_question_de_date_ne_charge_pas_la_meteo():
    """La date est déterministe (`date_responder`) — la météo n'y entre pas."""
    meteo = _compteur_meteo()

    with (
        patch("app.services.weather.get_weather", new=meteo),
        patch(
            "app.services.chat_service.preprocess_nlu",
            return_value=_nlu("QUESTION_DATE", {"TEMPS_DATE": True}),
        ),
    ):
        result = await ChatService().process(
            "quelle est la date", city="Bouaké",
            language=Language.FRENCH, include_audio=False,
        )

    assert result.response.startswith("Aujourd'hui, nous sommes le ")
    assert result.meta["source"] == "date"
    assert meteo.await_count == 0


@pytest.mark.asyncio
async def test_question_escaladee_ne_charge_pas_la_meteo():
    """Garde LLM (ADR-0039) sur une famille vérifiable : accusé + escalade,
    aucun texte construit depuis la météo."""
    meteo = _compteur_meteo()
    escalade = MagicMock(return_value="TACHE-1")

    with (
        patch("app.services.weather.get_weather", new=meteo),
        patch(
            "app.services.chat_service.preprocess_nlu",
            return_value=_nlu("QUESTION_PRIX_MARCHE", {"PRIX": True}),
        ),
        patch("app.services.chat.llm_guard.guard_enabled", return_value=True),
        patch("app.services.chat.llm_guard.is_factual_intent", return_value=True),
        patch("app.services.chat.llm_guard.escalate", new=escalade),
        # Depuis #574, le mode français consulte le corpus avant le garde : il
        # faut donc déclarer ici un corpus qui ne répond pas, sinon ce test
        # atteindrait la vraie base.
        patch("app.services.corpus_service.chercher_reponse_ivr", return_value=None),
    ):
        result = await ChatService().process(
            "le prix du cacao", city="Bouaké",
            language=Language.FRENCH, include_audio=False,
        )

    assert result.response
    assert meteo.await_count == 0


# ─────────────────────────────────────────────────────────────────────────────
# Chemins qui exploitent la météo : elle est chargée, et le texte est le même
# ─────────────────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_reponse_ivr_avec_tag_meteo_charge_la_meteo_et_l_injecte():
    """Une entrée porteuse de `{{METEO_FR}}` reçoit bien la météo réelle."""
    meteo = _compteur_meteo()
    entree = _entree_corpus(
        "Aw ye malo sɛnɛ. {{METEO_CONTEXTUEL}}", "Semez le riz. {{METEO_FR}}",
    )

    with (
        patch("app.services.weather.get_weather", new=meteo),
        patch(
            "app.services.chat_service.preprocess_nlu",
            return_value=_nlu("CONSEIL_PRODUCTION", {"CULTURE_RIZ": True}),
        ),
        patch(
            "app.services.corpus_service.chercher_reponse_ivr",
            return_value=entree,
        ),
        patch("app.services.corpus_service.get_phrases_for_intent", return_value=[]),
        patch(
            "app.services.chat.ivr_searcher.get_conseil_saisonnier",
            return_value=None,
        ),
        patch("app.data.calendrier_agricole.get_cultures_du_mois", return_value=[]),
    ):
        result = await ChatService().process(
            "question", city="Bouaké", language=Language.BOTH, include_audio=False,
        )

    assert result.response == f"Semez le riz. {TEXTE_METEO_FR}"
    assert meteo.await_count == 1


@pytest.mark.asyncio
async def test_question_meteo_pure_charge_la_meteo():
    """Le chemin météo direct (`meteo_responder`) sert la donnée réelle."""
    meteo = _compteur_meteo()

    with (
        patch("app.services.weather.get_weather", new=meteo),
        patch(
            "app.services.chat_service.preprocess_nlu",
            return_value=_nlu("QUESTION_METEO_AGRICOLE", {"TEMPS_METEO": True}),
        ),
    ):
        result = await ChatService().process(
            "il va pleuvoir ?", city="Bouaké",
            language=Language.FRENCH, include_audio=False,
        )

    assert result.response == TEXTE_METEO_FR
    assert result.meta["source"] == "meteo_actuel"
    assert meteo.await_count == 1


@pytest.mark.asyncio
async def test_le_llm_recoit_toujours_la_meteo_dans_son_contexte():
    """`chat_with_deepseek` met la météo dans le system prompt : la rendre
    paresseuse ne doit pas l'en priver, sinon la réponse change."""
    meteo = _compteur_meteo()
    deepseek = AsyncMock(return_value="Réponse du LLM.")

    with (
        patch("app.services.weather.get_weather", new=meteo),
        patch(
            "app.services.chat_service.preprocess_nlu",
            return_value=_nlu(None),
        ),
        patch("app.services.deepseek.chat_with_deepseek", new=deepseek),
    ):
        result = await ChatService().process(
            "how do I store my maize?", city="Bouaké",
            language=Language.ENGLISH, include_audio=False,
        )

    assert result.response == "Réponse du LLM."
    assert deepseek.call_args.kwargs["weather_data"] == METEO
    assert meteo.await_count == 1


# ─────────────────────────────────────────────────────────────────────────────
# L'accès paresseux lui-même
# ─────────────────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_l_acces_paresseux_ne_charge_qu_une_fois_par_requete():
    """Deux consommateurs d'une même requête voient la MÊME donnée, chargée une
    seule fois : c'est ce que garantissait l'appel unique en amont."""
    from app.services.chat.weather_access import lazy_weather, resolve_weather

    meteo = _compteur_meteo()
    with patch("app.services.weather.get_weather", new=meteo):
        acces = lazy_weather("Bouaké")
        assert meteo.await_count == 0  # rien n'est chargé tant que rien ne lit
        premier = await resolve_weather(acces)
        second = await resolve_weather(acces)

    assert premier is second
    assert meteo.await_count == 1


@pytest.mark.asyncio
async def test_l_acces_paresseux_memorise_aussi_l_absence_de_donnee():
    """Ville inconnue ou API en erreur → None, mémorisé comme le reste."""
    from app.services.chat.weather_access import lazy_weather, resolve_weather

    meteo = AsyncMock(return_value=None)
    with patch("app.services.weather.get_weather", new=meteo):
        acces = lazy_weather("Ville-Inconnue")
        assert await resolve_weather(acces) is None
        assert await resolve_weather(acces) is None

    assert meteo.await_count == 1


@pytest.mark.asyncio
async def test_resolve_weather_accepte_une_donnee_deja_chargee():
    """Rétrocompatibilité : un dict (ou None) passé en direct est rendu tel quel,
    sans appel réseau — c'est ce que font les appelants et les tests existants."""
    from app.services.chat.weather_access import resolve_weather

    assert await resolve_weather(METEO) is METEO
    assert await resolve_weather(None) is None
