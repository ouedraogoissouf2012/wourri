"""Les phrases attestées ne sont plus lues dans la boucle d'événements (issue #644).

`try_ivr_exact` est `async def` et appelait `get_phrases_for_intent()` en direct
— deux requêtes SQL synchrones (`corpus_service.py:487-533`, via
`engine.connect()`) exécutées sur le fil de la boucle. Pendant ces requêtes, le
processus unique ne sert personne : ni un autre agriculteur, ni l'atelier du
locuteur, ni le contrôle de santé.

Le même fichier applique pourtant la règle partout ailleurs (`asyncio.to_thread`
aux lignes 64, 102, 313 et 323 de la version d'origine) : un appel sur cinq y
échappait. Troisième occurrence de la même famille après #193 et #622.

Deux tests, deux angles :
  - l'appel s'exécute sur un AUTRE fil que celui de la boucle (déterministe) ;
  - la boucle reste disponible pendant la lecture (le dommage réel).

Et dans les deux cas, la métadonnée servie est vérifiée : la correction ne doit
rien changer à ce que reçoit l'appelant.
"""
from __future__ import annotations

import asyncio
import threading
import time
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

PHRASES = [
    {"text": "malo sɛnɛ waati", "source": "corpus"},
    {"text": "sanji daminɛ na", "source": "corpus"},
]


def _nlu() -> NLUResult:
    return NLUResult(
        message_for_deepseek="msg",
        intent="CONSEIL_PRODUCTION",
        concepts={"CULTURE_RIZ": True},
    )


async def _appeler(phrases_impl) -> object:
    """Joue `try_ivr_exact` avec un corpus simulé et `phrases_impl` en lecture.

    `include_audio=False` : le TTS n'entre pas dans la mesure.
    """
    with (
        patch(
            "app.services.corpus_service.chercher_reponse_ivr",
            return_value=ENTREE,
        ),
        patch(
            "app.services.corpus_service.get_phrases_for_intent",
            new=phrases_impl,
        ),
        patch(
            "app.services.chat.ivr_searcher.get_conseil_saisonnier",
            return_value=None,
        ),
    ):
        return await try_ivr_exact(
            nlu=_nlu(),
            city="Bouaké",
            weather_data=None,
            include_audio=False,
            language=Language.DIOULA,
        )


@pytest.mark.asyncio
async def test_les_phrases_attestees_sont_lues_hors_du_fil_de_la_boucle():
    """La lecture SQL s'exécute sur un fil de travail, pas sur celui de la boucle."""
    fil_de_la_boucle = threading.get_ident()
    vu: dict[str, int] = {}

    def _phrases(intent, cultures):
        vu["fil"] = threading.get_ident()
        return PHRASES

    result = await _appeler(_phrases)

    # Non-régression : la métadonnée servie est inchangée.
    assert result.meta["phrases_attestees"] == [
        "malo sɛnɛ waati", "sanji daminɛ na",
    ]
    assert result.meta["source"] == "ivr_exact"
    # Le correctif : l'appel bloquant a quitté le fil de la boucle.
    assert vu["fil"] != fil_de_la_boucle


@pytest.mark.asyncio
async def test_la_boucle_reste_disponible_pendant_la_lecture():
    """Le dommage réel : pendant la lecture, la boucle doit continuer à tourner.

    Une tâche concurrente bat la mesure. La lecture simulée dure 150 ms — avant
    #644 elle immobilisait le fil de la boucle, donc la tâche ne battait pas une
    seule fois pendant ce temps.
    """
    battements = {"n": 0}

    async def _battre():
        while True:
            battements["n"] += 1
            await asyncio.sleep(0.005)

    mesure: dict[str, int] = {}

    def _phrases(intent, cultures):
        mesure["avant"] = battements["n"]
        time.sleep(0.15)  # tient la place d'une requête SQL lente
        mesure["apres"] = battements["n"]
        return PHRASES

    batteur = asyncio.create_task(_battre())
    await asyncio.sleep(0)  # laisse la tâche démarrer
    try:
        result = await _appeler(_phrases)
    finally:
        batteur.cancel()

    assert result.meta["phrases_attestees"]  # la donnée est toujours servie
    # 150 ms / 5 ms ≈ 30 battements attendus ; le seuil est large à dessein,
    # seul « zéro » signe une boucle immobilisée.
    assert mesure["apres"] - mesure["avant"] >= 5, (
        "la boucle n'a pas tourné pendant la lecture des phrases attestées "
        f"(battements : {mesure})"
    )
