"""Les phrases attestées ne sont plus lues sur le chemin de réponse (issue #532).

Ce fichier gardait, depuis #644, le fait que la lecture de
`corpus_phrases_attestees` s'exécutait hors de la boucle d'événements. #532
statue sur l'usage de cette lecture et la **retire** : deux requêtes SQL par
réponse IVR exacte alimentaient `meta["phrases_attestees"]`, une clé sans
lecteur, dont la valeur pouvait décrire une AUTRE entrée que celle servie —
`get_phrases_for_intent` prend la première entrée intent + culture sans la
question, alors que depuis #528 l'entrée servie est choisie PAR la question.

Le garde-fou de #644 a donc perdu son objet, et ces tests le remplacent par son
inverse : la lecture ne doit pas revenir, et la clé ne doit pas réapparaître.

⚠️ Ce qui N'EST PAS retiré : la table `corpus_phrases_attestees` elle-même reste
utile et intacte — elle alimente le texte embarqué des embeddings
(`corpus_service.py:408-411`). C'est la clé de la réponse HTTP qui disparaît,
pas la donnée linguistique.
"""
from __future__ import annotations

from unittest.mock import patch

import pytest

from app.models.schemas import Language
from app.services.chat.ivr_searcher import try_ivr_exact
from app.services.chat.nlu_preprocessor import NLUResult

ENTREE = {
    "id": "riz_conseil_001",
    "reponse_bambara": "Aw ye malo sɛnɛ.",
    "reponse_fr": "Semez le riz.",
    "cultures": "CULTURE_RIZ",
}


def _nlu() -> NLUResult:
    return NLUResult(
        message_for_deepseek="msg",
        intent="CONSEIL_PRODUCTION",
        concepts={"CULTURE_RIZ": True},
    )


async def _appeler(language: Language = Language.DIOULA):
    """Joue `try_ivr_exact` avec un corpus simulé et un espion sur la lecture."""
    lectures: list[tuple] = []

    def _phrases(intent, cultures):
        # Un espion qui LÈVERAIT serait avalé par le `try/except` historique :
        # il enregistre.
        lectures.append((intent, cultures))
        return [{"text": "malo sɛnɛ waati", "source": "corpus"}]

    with (
        patch(
            "app.services.corpus_service.chercher_reponse_ivr",
            return_value=ENTREE,
        ),
        patch(
            "app.services.corpus_service.get_phrases_for_intent",
            new=_phrases,
        ),
        patch(
            "app.services.chat.ivr_searcher.get_conseil_saisonnier",
            return_value=None,
        ),
    ):
        result = await try_ivr_exact(
            nlu=_nlu(),
            city="Bouaké",
            weather_data=None,
            include_audio=False,
            language=language,
        )
    return result, lectures


@pytest.mark.asyncio
async def test_une_reponse_ivr_ne_lit_plus_les_phrases_attestees():
    """Aucune requête SQL de phrases attestées sur le chemin de réponse."""
    result, lectures = await _appeler()

    assert lectures == [], (
        "la lecture des phrases attestées est revenue sur le chemin de réponse"
    )
    # La réponse servie, elle, ne change pas.
    assert result.response == "Semez le riz."
    assert result.response_dioula == "Aw ye malo sɛnɛ."
    assert result.meta["source"] == "ivr_exact"


@pytest.mark.asyncio
async def test_le_contrat_de_meta_ne_porte_plus_la_cle():
    """`meta` garde exactement les trois clés que des lecteurs lisent vraiment.

    `app/routers/chat.py` et `app/routers/demo.py`, comme le serveur WhatsApp,
    ne lisent que `intent`, `cultures` et `source`.
    """
    result, _ = await _appeler()

    assert "phrases_attestees" not in result.meta
    assert set(result.meta) == {"intent", "cultures", "source"}


@pytest.mark.asyncio
async def test_le_mode_francais_non_plus():
    """Le chemin français ouvert par #574 ne la réintroduit pas davantage."""
    result, lectures = await _appeler(Language.FRENCH)

    assert lectures == []
    assert "phrases_attestees" not in result.meta
