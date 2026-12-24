"""
Tests pour `app/services/chat/handlers/french_handler.py` (ADR-0015 PR 1/4).

Couvre le handler FRENCH du Strategy Pattern :
    - FrenchHandler.process() : 4 branches (sans audio, avec audio, TTS echec, weather)
    - Backwards compatibility : deepseek_router.try_deepseek_french delegue au handler

Pattern de mock : on patche `app.services.deepseek.chat_with_deepseek` et
`app.services.tts_french.synthesize_french` au niveau du module deepseek_router
(pour la retrocompat) ET via l'import direct dans FrenchHandler.process().
Les imports dans process() sont locaux (`from app.services.deepseek import ...`)
donc on patche les modules d'origine.

Ref : ADR-0015 docs/adr/0015-strategy-pattern-cascade-chat-et-anglais.md
Issue : #276 (PR 1/4)
"""
from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest

from app.models.schemas import Language
from app.services.chat._types import ChatResult
from app.services.chat.handlers import HANDLERS, FrenchHandler
from app.services.chat.handlers._protocol import LanguageHandler
from app.services.chat.nlu_preprocessor import NLUResult


@pytest.fixture(autouse=True)
def corpus_vide():
    """Corpus sans réponse pour toutes les questions de ce fichier (issue #574).

    Depuis #574, `FrenchHandler` consulte le corpus validé avant le LLM. Les
    tests de ce fichier portent sur les chemins QUI SUIVENT (responders, garde,
    LLM) : ils doivent donc déclarer un corpus qui ne répond pas, sinon ils
    atteindraient la vraie base — que la garde de #638 refuse à bon droit à un
    test non déclaré, et qui en CI servirait une réponse de corpus à leur place.
    Le parcours « le corpus répond » est couvert par test_corpus_francais.py.
    """
    with patch("app.services.corpus_service.chercher_reponse_ivr", return_value=None):
        yield


def _make_nlu(intent=None, concepts=None) -> NLUResult:
    return NLUResult(
        message_for_deepseek="ma question",
        intent=intent,
        concepts=concepts or {},
    )


# ─────────────────────────────────────────────
# Protocol compliance
# ─────────────────────────────────────────────


class TestProtocolCompliance:
    """Verifie que FrenchHandler respecte le Protocol LanguageHandler."""

    def test_french_handler_is_in_registry(self):
        """HANDLERS[Language.FRENCH] doit pointer vers une instance de FrenchHandler."""
        assert Language.FRENCH in HANDLERS
        assert isinstance(HANDLERS[Language.FRENCH], FrenchHandler)

    def test_french_handler_satisfies_protocol(self):
        """Verifie que FrenchHandler() est isinstance(LanguageHandler) via duck typing."""
        # Protocol n'a pas de isinstance() strict en Python sans runtime_checkable,
        # mais on verifie que la methode process existe et est async.
        import inspect
        handler = FrenchHandler()
        assert hasattr(handler, "process")
        assert inspect.iscoroutinefunction(handler.process)


# ─────────────────────────────────────────────
# FrenchHandler.process() — 4 branches
# ─────────────────────────────────────────────


@pytest.mark.asyncio
async def test_french_handler_sans_audio():
    """include_audio=False : pas d'appel TTS, audio_url=None, audio_language=None."""
    nlu = _make_nlu()
    handler = FrenchHandler()
    with patch(
        "app.services.deepseek.chat_with_deepseek",
        new=AsyncMock(return_value="Reponse FR"),
    ) as mock_ds, patch(
        "app.services.tts_french.synthesize_french",
        new=AsyncMock(),
    ) as mock_tts:
        result = await handler.process(
            nlu=nlu,
            weather_data=None,
            city="Abidjan",
            include_audio=False,
            language=Language.FRENCH,
            user_id="u1",
        )

    assert isinstance(result, ChatResult)
    assert result.response == "Reponse FR"
    assert result.audio_url is None
    assert result.audio_language is None
    assert result.language == "french"
    assert result.city == "Abidjan"
    mock_ds.assert_called_once()
    mock_tts.assert_not_called()


@pytest.mark.asyncio
async def test_french_handler_avec_audio_succes():
    """include_audio=True + TTS retourne URL : audio_url + audio_language='Français'."""
    nlu = _make_nlu()
    handler = FrenchHandler()
    with patch(
        "app.services.deepseek.chat_with_deepseek",
        new=AsyncMock(return_value="Plantez le riz"),
    ), patch(
        "app.services.tts_french.synthesize_french",
        new=AsyncMock(return_value="/static/audio/fr_xxx.ogg"),
    ) as mock_tts:
        result = await handler.process(
            nlu=nlu,
            weather_data=None,
            city="Bouake",
            include_audio=True,
            language=Language.FRENCH,
            user_id="u1",
        )

    assert result.audio_url == "/static/audio/fr_xxx.ogg"
    assert result.audio_language == "Français"
    mock_tts.assert_called_once_with("Plantez le riz")


@pytest.mark.asyncio
async def test_french_handler_avec_audio_echec_tts():
    """include_audio=True + TTS retourne None (echec Piper) : audio_url=None, audio_language=None."""
    nlu = _make_nlu()
    handler = FrenchHandler()
    with patch(
        "app.services.deepseek.chat_with_deepseek",
        new=AsyncMock(return_value="Reponse FR"),
    ), patch(
        "app.services.tts_french.synthesize_french",
        new=AsyncMock(return_value=None),
    ):
        result = await handler.process(
            nlu=nlu,
            weather_data=None,
            city="Abidjan",
            include_audio=True,
            language=Language.FRENCH,
            user_id=None,
        )

    assert result.audio_url is None
    # FIX-OCP : audio_language n'est defini que si audio_url existe (Optional)
    assert result.audio_language is None
    assert result.response == "Reponse FR"


@pytest.mark.asyncio
async def test_french_handler_passe_weather_a_deepseek():
    """weather_data est transmis a chat_with_deepseek pour le system prompt meteo."""
    nlu = _make_nlu()
    weather = {
        "city": "Korhogo",
        "temperature": 32,
        "humidity": 65,
        "precipitation": 0,
        "wind_speed": 5,
        "weather_description": "Soleil",
    }
    handler = FrenchHandler()
    with patch(
        "app.services.deepseek.chat_with_deepseek",
        new=AsyncMock(return_value="Reponse avec meteo"),
    ) as mock_ds:
        await handler.process(
            nlu=nlu,
            weather_data=weather,
            city="Korhogo",
            include_audio=False,
            language=Language.FRENCH,
            user_id="u1",
        )

    # Verifier que weather_data a ete passe en kwarg
    call_kwargs = mock_ds.call_args.kwargs
    assert call_kwargs["weather_data"] == weather
    assert call_kwargs["language"] == Language.FRENCH
    assert call_kwargs["user_id"] == "u1"
    assert call_kwargs["message"] == "ma question"


# ─────────────────────────────────────────────
# Backwards compatibility (PR 1/4 wrapper)
#
# #495 : les deux tests qui portaient sur `ChatService._try_deepseek_french`
# ont ete retires avec le wrapper lui-meme. Celui ci-dessous couvre la vraie
# delegation (deepseek_router -> HANDLERS[FRENCH]), qui reste un contrat.
# ─────────────────────────────────────────────


@pytest.mark.asyncio
async def test_back_compat_try_deepseek_french_delegue_au_handler():
    """deepseek_router.try_deepseek_french doit deleguer a HANDLERS[FRENCH].process()."""
    from app.services.chat.deepseek_router import try_deepseek_french

    nlu = _make_nlu()
    with patch(
        "app.services.deepseek.chat_with_deepseek",
        new=AsyncMock(return_value="FR via wrapper"),
    ), patch(
        "app.services.tts_french.synthesize_french",
        new=AsyncMock(return_value="/static/audio/x.ogg"),
    ):
        result = await try_deepseek_french(
            nlu=nlu,
            weather_data=None,
            city="Abidjan",
            include_audio=True,
            language=Language.FRENCH,
            user_id="u1",
        )

    assert isinstance(result, ChatResult)
    assert result.response == "FR via wrapper"
    assert result.audio_url == "/static/audio/x.ogg"
    assert result.audio_language == "Français"


# ─────────────────────────────────────────────
# Niveau météo direct (fix : météo FR servie par le moteur, pas DeepSeek)
# ─────────────────────────────────────────────


@pytest.mark.asyncio
async def test_french_handler_meteo_pure_passe_par_moteur_direct():
    """Question météo PURE + weather_data → réponse moteur direct (meteo_actuel) ; DeepSeek PAS appelé."""
    nlu = _make_nlu(intent="QUESTION_METEO_AGRICOLE", concepts={"TEMPS_METEO": True})
    weather = {"city": "Abidjan", "weather_code": 0, "temperature": 28, "precipitation": 0}
    handler = FrenchHandler()
    with patch(
        "app.services.deepseek.chat_with_deepseek",
        new=AsyncMock(return_value="NE DOIT PAS ETRE APPELE"),
    ) as mock_ds, patch(
        "app.services.tts_french.synthesize_french",
        new=AsyncMock(return_value="/static/audio/fr_x.ogg"),
    ):
        result = await handler.process(
            nlu=nlu, weather_data=weather, city="Abidjan",
            include_audio=True, language=Language.FRENCH, user_id="u1",
        )

    assert result.meta["source"] == "meteo_actuel"   # moteur direct, pas DeepSeek
    assert result.language == "french"
    assert result.audio_language == "Français"
    mock_ds.assert_not_called()   # DeepSeek jamais sollicité quand la météo répond


@pytest.mark.asyncio
async def test_french_handler_meteo_indispo_ne_tombe_PLUS_sur_deepseek():
    """ADR-0039 — CHANGEMENT DE COMPORTEMENT ASSUMÉ.

    Avant : météo pure sans donnée → repli sur DeepSeek, qui inventait une
    prévision (hallucination constatée en démo le 2026-09-23 sur des questions
    météo localisées, servies par `deepseek_french`).
    Après : le LLM est interdit sur les faits vérifiables → accusé + escalade.
    """
    nlu = _make_nlu(intent="QUESTION_METEO_AGRICOLE", concepts={"TEMPS_METEO": True})
    handler = FrenchHandler()
    esc = ChatResult(response="je la transmets à un expert", city="Man",
                     language="french", meta={"source": "escalated_factual"})
    with patch(
        "app.services.deepseek.chat_with_deepseek",
        new=AsyncMock(return_value="Reponse DeepSeek fallback"),
    ) as mock_ds, patch(
        "app.services.chat.llm_guard.build_escalation_response",
        new=AsyncMock(return_value=esc),
    ) as mock_esc, patch(
        "app.services.tts_french.synthesize_french", new=AsyncMock(return_value=None),
    ):
        result = await handler.process(
            nlu=nlu, weather_data=None, city="Man",
            include_audio=False, language=Language.FRENCH, user_id="u1",
        )

    assert result.meta["source"] == "escalated_factual"
    mock_esc.assert_called_once()
    mock_ds.assert_not_called()   # plus jamais d'invention sur un fait vérifiable


@pytest.mark.asyncio
async def test_french_handler_non_meteo_va_a_deepseek():
    """Question NON météo → DeepSeek directement (comportement inchangé)."""
    nlu = _make_nlu(intent="CONSEIL_PRODUCTION")
    handler = FrenchHandler()
    with patch(
        "app.services.deepseek.chat_with_deepseek",
        new=AsyncMock(return_value="Conseil FR"),
    ) as mock_ds, patch(
        "app.services.tts_french.synthesize_french", new=AsyncMock(),
    ):
        result = await handler.process(
            nlu=nlu,
            weather_data={"weather_code": 0, "temperature": 30, "precipitation": 0},
            city="Bouake", include_audio=False, language=Language.FRENCH, user_id="u1",
        )

    assert result.meta["source"] == "deepseek_french"
    mock_ds.assert_called_once()


@pytest.mark.asyncio
async def test_french_handler_culture_zone_avant_deepseek():
    """QUESTION_GENERALE FR → réponse culture-zone déterministe, PAS DeepSeek (#509 C2)."""
    nlu = _make_nlu(intent="QUESTION_GENERALE", concepts={"ACTION_PLANTER": True})
    handler = FrenchHandler()
    with patch("app.data.zones_agricoles.get_cultures_zone",
               return_value=["CULTURE_COTON", "CULTURE_MAIS"]), \
         patch("app.data.zones_agricoles.get_zone_for_city", return_value="ZONE_NORD_SAVANE"), \
         patch("app.data.calendrier_agricole.get_cultures_du_mois", return_value=[]), \
         patch("app.services.tts_french.synthesize_french", new=AsyncMock(return_value=None)), \
         patch("app.services.deepseek.chat_with_deepseek",
               new=AsyncMock(return_value="NE DOIT PAS ETRE APPELE")) as mock_ds:
        result = await handler.process(
            nlu=nlu, weather_data=None, city="Korhogo",
            include_audio=False, language=Language.FRENCH, user_id="u1",
        )

    assert result.meta["source"] == "culture_zone"
    assert "coton" in result.response
    mock_ds.assert_not_called()


# ─────────────────────────────────────────────
# Garde LLM (ADR-0039, #550) — mode français
# ─────────────────────────────────────────────


@pytest.mark.asyncio
async def test_garde_bloque_le_llm_sur_un_fait_verifiable_en_francais():
    """Hors corpus, le garde reste le rempart contre une réponse inventée sur un
    fait vérifiable (le corpus est déclaré sans réponse par la fixture #574)."""
    nlu = _make_nlu(intent="QUESTION_VENTE", concepts={"ACTION_VENDRE": True})
    handler = FrenchHandler()
    esc = ChatResult(response="je la transmets à un expert", city="Bouake",
                     language="french", meta={"source": "escalated_factual"})

    with patch(
        "app.services.chat.meteo_responder.build_meteo_response", new=AsyncMock(return_value=None)
    ), patch(
        "app.services.chat.llm_guard.build_escalation_response", new=AsyncMock(return_value=esc)
    ) as mock_esc, patch(
        "app.services.deepseek.chat_with_deepseek", new=AsyncMock()
    ) as mock_ds:
        result = await handler.process(
            nlu=nlu, weather_data=None, city="Bouake",
            include_audio=False, language=Language.FRENCH, user_id="u1",
        )

    assert result is esc
    mock_esc.assert_called_once()
    mock_ds.assert_not_called()


@pytest.mark.asyncio
async def test_meta_francais_porte_l_intent():
    """ADR-0039 : sans `intent`, toutes les lignes LLM françaises portaient
    intent=NULL dans les métriques — l'effet du garde serait invérifiable."""
    nlu = _make_nlu(intent="CONSEIL_PRODUCTION", concepts={"CULTURE_RIZ": True})
    handler = FrenchHandler()

    with patch("app.services.chat.llm_guard.escalate"), patch(
        "app.services.deepseek.chat_with_deepseek", new=AsyncMock(return_value="conseil")
    ), patch(
        "app.services.tts_french.synthesize_french", new=AsyncMock(return_value=None)
    ):
        result = await handler.process(
            nlu=nlu, weather_data=None, city="Bouake",
            include_audio=False, language=Language.FRENCH, user_id="u1",
        )

    assert result.meta["intent"] == "CONSEIL_PRODUCTION"
    assert result.meta["source"] == "deepseek_french"
