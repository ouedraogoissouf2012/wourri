"""Le mode français consulte le corpus validé (issue #574).

Avant ce lot, `FrenchHandler` n'avait **aucune cascade IVR** : le LLM était son
chemin par défaut, et la connaissance validée par des locuteurs natifs
n'atteignait jamais les utilisateurs francophones. `pending_answers.py:98-104`
le documentait noir sur blanc — « c'est le cas en mode français, qui ne consulte
pas le corpus » — et la boucle de retour (ADR-0040) ne pouvait donc pas s'y
refermer : une question escaladée puis validée n'était jamais remise.

**Tous les parcours de ce fichier passent par `ChatService.process()`**, pas par
le handler seul. C'est la leçon de #511 : un correctif câblé dans le seul
`FrenchHandler` n'est jamais appelé en mode `both`, celui qu'utilisent
réellement les agriculteurs sur WhatsApp. Chaque comportement est donc vérifié
dans les DEUX modes.
"""
from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest

from app.models.schemas import Language
from app.services.chat.nlu_preprocessor import NLUResult
from app.services.chat_service import ChatService

INTENT = "QUESTION_ENGRAIS"
CULTURE = "CULTURE_RIZ"

REPONSE_FR = "Apportez l'engrais en deux fois, au repiquage puis à la montaison."
REPONSE_BAM = "Aw ye nɔgɔ bila siɲɛ fila: sɛnɛ waati ni a falen waati."

ENTREE = {
    "id": "riz_engrais_001",
    "reponse_bambara": REPONSE_BAM,
    "reponse_fr": REPONSE_FR,
    "cultures": CULTURE,
}


def _nlu(intent: str | None = INTENT, concepts: dict | None = None) -> NLUResult:
    return NLUResult(
        message_for_deepseek="question",
        intent=intent,
        concepts=concepts if concepts is not None else {CULTURE: True},
    )


class _Corpus:
    """Double du corpus : ne répond que pour l'intent demandé."""

    def __init__(self, entree: dict | None = ENTREE, pour_intent: str = INTENT):
        self.entree = entree
        self.pour_intent = pour_intent
        self.appels: list[str] = []

    def __call__(self, intent, cultures, conditions=None, query_text=None):
        self.appels.append(intent)
        return self.entree if intent == self.pour_intent else None


async def _process(
    language: Language,
    *,
    corpus: _Corpus | None = None,
    nlu: NLUResult | None = None,
    include_audio: bool = False,
    deepseek: AsyncMock | None = None,
    tts_fr: AsyncMock | None = None,
    tts_dyu=None,
    user_id: str | None = None,
):
    """Joue le pipeline complet pour une langue, corpus et TTS simulés."""
    corpus = corpus if corpus is not None else _Corpus()
    deepseek = deepseek if deepseek is not None else AsyncMock(return_value="Réponse du LLM.")
    tts_fr = tts_fr if tts_fr is not None else AsyncMock(return_value="/static/audio/fr.ogg")
    tts_dyu = tts_dyu if tts_dyu is not None else (lambda texte: "/static/audio/dyu.ogg")

    with (
        patch("app.services.chat_service.preprocess_nlu", return_value=nlu or _nlu()),
        patch("app.services.corpus_service.chercher_reponse_ivr", new=corpus),
        patch("app.services.corpus_service.get_phrases_for_intent", return_value=[]),
        patch("app.services.chat.ivr_searcher.get_conseil_saisonnier", return_value=None),
        patch("app.services.deepseek.chat_with_deepseek", new=deepseek),
        patch("app.services.tts_french.synthesize_french", new=tts_fr),
        patch("app.services.tts_dioula.synthesize_dioula_text", new=tts_dyu),
        patch("app.services.chat.llm_guard.guard_enabled", return_value=False),
    ):
        result = await ChatService().process(
            "comment utiliser l'engrais sur le riz",
            city="Bouaké",
            language=language,
            include_audio=include_audio,
            user_id=user_id,
        )
    return result, corpus, deepseek, tts_fr


# ─────────────────────────────────────────────────────────────────────────────
# Critère 1 — une question couverte par le corpus reçoit la réponse validée
# ─────────────────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_le_mode_francais_sert_la_reponse_validee_du_corpus():
    result, corpus, deepseek, _ = await _process(Language.FRENCH)

    assert result.response == REPONSE_FR
    assert result.meta["source"] == "ivr_exact"
    assert INTENT in corpus.appels, "le corpus n'a même pas été consulté"
    deepseek.assert_not_awaited()
    # Un francophone ne reçoit pas de dioula : ni en texte…
    assert result.response_dioula is None
    assert REPONSE_BAM not in result.response


@pytest.mark.asyncio
async def test_le_mode_francais_parle_francais():
    """…ni en audio : la voix est Piper FR, sur le texte français."""
    result, _, _, tts_fr = await _process(Language.FRENCH, include_audio=True)

    assert result.audio_language == "Français"
    assert result.audio_url == "/static/audio/fr.ogg"
    tts_fr.assert_awaited_once_with(REPONSE_FR)


@pytest.mark.asyncio
async def test_le_mode_francais_consulte_aussi_le_niveau_concept():
    """Niveau 2 de la cascade : pas de match exact, mais un match par concept."""
    corpus = _Corpus(pour_intent="CONSEIL_PRODUCTION")
    nlu = _nlu(intent="DIAGNOSTIC_PROBLEME", concepts={CULTURE: True})

    result, corpus, deepseek, _ = await _process(
        Language.FRENCH, corpus=corpus, nlu=nlu,
    )

    assert result.response == REPONSE_FR
    assert result.meta["source"] == "ivr_fallback"
    deepseek.assert_not_awaited()


@pytest.mark.asyncio
async def test_le_corpus_est_consulte_AVANT_le_garde_llm():
    """Ordre de cascade : une réponse validée ne doit pas être escaladée.

    Le garde (ADR-0039) escalade en préventif toute question hors corpus. Si le
    corpus était consulté après lui, chaque question pourtant couverte créerait
    une tâche d'amélioration inutile — et le francophone recevrait l'accusé.
    """
    escalades: list[str] = []
    corpus = _Corpus()
    deepseek = AsyncMock(return_value="Réponse du LLM.")

    with (
        patch("app.services.chat_service.preprocess_nlu", return_value=_nlu()),
        patch("app.services.corpus_service.chercher_reponse_ivr", new=corpus),
        patch("app.services.corpus_service.get_phrases_for_intent", return_value=[]),
        patch("app.services.chat.ivr_searcher.get_conseil_saisonnier", return_value=None),
        patch("app.services.deepseek.chat_with_deepseek", new=deepseek),
        patch("app.services.chat.llm_guard.guard_enabled", return_value=True),
        patch(
            "app.services.chat.llm_guard.escalate",
            new=lambda *a, **k: escalades.append(a),
        ),
    ):
        result = await ChatService().process(
            "comment utiliser l'engrais sur le riz",
            city="Bouaké",
            language=Language.FRENCH,
            include_audio=False,
        )

    assert result.response == REPONSE_FR
    assert result.meta["source"] == "ivr_exact"
    assert escalades == [], "une réponse du corpus ne doit pas être escaladée"
    deepseek.assert_not_awaited()


# ─────────────────────────────────────────────────────────────────────────────
# Critère 3 — aucune régression sur dioula et both (la leçon de #511)
# ─────────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("language", [Language.BOTH, Language.DIOULA])
@pytest.mark.asyncio
async def test_les_modes_dioula_et_both_restent_inchanges(language):
    """Même question, mêmes doubles : le mode réel des agriculteurs ne bouge pas.

    Ce test est vert AVANT comme APRÈS #574 — c'est sa raison d'être.
    """
    result, _, deepseek, tts_fr = await _process(language, include_audio=True)

    # Texte FR dans `response` (contrat #167), dioula dans `response_dioula`.
    assert result.response == REPONSE_FR
    assert result.response_dioula == REPONSE_BAM
    # Audio dioula, et surtout PAS la voix française.
    assert result.audio_language == "Dioula"
    assert result.audio_url == "/static/audio/dyu.ogg"
    tts_fr.assert_not_awaited()
    assert result.meta["source"] == "ivr_exact"
    deepseek.assert_not_awaited()


@pytest.mark.asyncio
async def test_une_action_sans_culture_demande_la_precision_en_francais():
    """Conséquence assumée : la clarification du fix #94 vaut aussi en français.

    « je veux planter » sans culture recevait une réponse de LLM sur une culture
    non précisée ; le francophone reçoit maintenant la même demande de précision
    que les modes dioula et both — en français, avec une voix française.
    """
    nlu = _nlu(intent=None, concepts={"ACTION_PLANTER": True})
    result, _, deepseek, tts_fr = await _process(
        Language.FRENCH, nlu=nlu, include_audio=True,
    )

    assert result.meta["source"] == "clarification_culture"
    assert "De quelle culture parles-tu" in result.response
    assert result.response_dioula is None
    assert result.audio_language == "Français"
    tts_fr.assert_awaited_once()
    deepseek.assert_not_awaited()


@pytest.mark.asyncio
async def test_une_action_sans_culture_reste_bilingue_en_both():
    """Le mode réel des agriculteurs garde sa clarification dioula."""
    nlu = _nlu(intent=None, concepts={"ACTION_PLANTER": True})
    result, _, _, tts_fr = await _process(
        Language.BOTH, nlu=nlu, include_audio=True,
    )

    assert result.meta["source"] == "clarification_culture"
    assert result.response_dioula and "faamu" in result.response_dioula
    assert result.audio_language == "Dioula"
    tts_fr.assert_not_awaited()


# ─────────────────────────────────────────────────────────────────────────────
# Critère 4 — repli explicite si l'entrée n'a pas de version française
# ─────────────────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_une_entree_sans_version_francaise_ne_sert_jamais_de_dioula():
    """Jamais d'invention, jamais de dioula servi à un francophone : la cascade
    continue, et c'est le LLM qui répond — comme avant #574."""
    sans_fr = dict(ENTREE, reponse_fr="")
    result, _, deepseek, _ = await _process(
        Language.FRENCH, corpus=_Corpus(entree=sans_fr),
    )

    assert result.response == "Réponse du LLM."
    assert REPONSE_BAM not in result.response
    assert result.meta.get("source") != "ivr_exact"
    deepseek.assert_awaited_once()


@pytest.mark.asyncio
async def test_une_entree_sans_version_francaise_sert_toujours_le_mode_both():
    """La même entrée reste servie en both : le repli est propre au français."""
    sans_fr = dict(ENTREE, reponse_fr="")
    result, _, deepseek, _ = await _process(
        Language.BOTH, corpus=_Corpus(entree=sans_fr),
    )

    assert result.response == REPONSE_BAM  # repli historique de la cascade
    assert result.response_dioula == REPONSE_BAM
    assert result.meta["source"] == "ivr_exact"
    deepseek.assert_not_awaited()


# ─────────────────────────────────────────────────────────────────────────────
# Critère 2 — la boucle de retour (ADR-0040) se referme en français
# ─────────────────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_la_boucle_de_retour_remet_la_reponse_validee_en_francais():
    """Une question escaladée puis validée est remise à l'agriculteur.

    `pending_answers` refuse de remettre quoi que ce soit si le rejeu retombe
    sur l'accusé du garde — ce qui était systématiquement le cas en français,
    faute de corpus. Le rejeu atteint maintenant le corpus.
    """
    tache = {"id": "tache-574", "excerpt": "comment utiliser l'engrais sur le riz"}
    livrees: list[str] = []

    with (
        patch("app.services.improvement_queue.list_deliverables", return_value=[tache]),
        patch(
            "app.services.improvement_queue.mark_delivered",
            new=lambda identifiant: livrees.append(identifiant),
        ),
    ):
        result, _, _, _ = await _process(Language.FRENCH, user_id="agriculteur-1")

    assert REPONSE_FR in result.response
    assert tache["excerpt"] in result.response  # la question est recitée
    assert livrees == ["tache-574"], "la tâche doit être marquée comme remise"
