"""
WOURI — DioulaHandler : cascade IVR exact → concept → DeepSeek (ADR-0015 PR 2/4).

Deuxieme handler implementant le Protocol `LanguageHandler`. Orchestre la
**cascade 3 niveaux** historique pour le mode dioula :

    Niveau 1 — IVR exact      : match intent + culture dans le corpus
    Niveau 2 — IVR concept    : fallback par concept seul (CULTURE_RIZ, etc.)
    Niveau 3 — DeepSeek dioula : LLM externe + traduction NLLB → TTS MMS-dyu

Chaque niveau peut retourner un `ChatResult` ; si None, le suivant est tente.
La cascade est equivalente strict a la logique historique de
`chat_service.process()` lignes 90-109 (extrait pour OCP + tests isoles).

Pattern : classe stateless. Les fonctions de cascade restent dans leurs
modules dedies (`ivr_searcher`, `deepseek_router`) — DioulaHandler ne fait
que les orchestrer dans le bon ordre. Cela preserve la separation des
responsabilites et garde les tests existants verts.

Ref : ADR-0015 docs/adr/0015-strategy-pattern-cascade-chat-et-anglais.md
Issue : #277 (PR 2/4)
"""
from __future__ import annotations

import asyncio
import logging
from typing import Optional

from app.models.schemas import Language
from app.services.chat._types import ChatResult
from app.services.chat.nlu_preprocessor import NLUResult
from app.services.chat.weather_access import WeatherSource

logger = logging.getLogger(__name__)


class DioulaHandler:
    """Handler pour `Language.DIOULA` : cascade IVR exact → concept → DeepSeek dioula.

    La cascade preserve la priorite historique :
      1. Si `nlu.intent` existe : tenter IVR exact (intent + culture).
      2. Sinon ou si IVR exact echoue : tenter IVR concept (par culture seule).
      2.5. Question météo PURE (`QUESTION_METEO_AGRICOLE`, issue #355 T4) :
           réponse construite depuis Open-Meteo + templates dioula validés,
           au lieu du fallback DeepSeek. Ignoré pour tout autre intent.
      3. Fallback final : DeepSeek + traduction NLLB FR→BAM + TTS dioula.

    Note : `try_ivr_concept` peut declencher `clarify_missing_culture` quand une
    action agricole est detectee sans culture (fix #94 — pas de fallback silencieux
    vers CULTURE_MAIS). Ce comportement est preserve.
    """

    async def process(
        self,
        nlu: NLUResult,
        weather_data: WeatherSource,
        city: str,
        include_audio: bool,
        language: Language,
        user_id: Optional[str],
    ) -> ChatResult:
        """Orchestre la cascade 3 niveaux. Retourne TOUJOURS un ChatResult."""
        from app.services.chat.deepseek_router import try_deepseek_dioula
        from app.services.chat.ivr_searcher import try_ivr_concept, try_ivr_exact
        from app.services.chat.meteo_responder import (
            build_meteo_response,
            is_pure_weather_intent,
        )

        # Niveau 1 : IVR exact (uniquement si intent NLU detecte)
        if nlu.intent:
            result = await try_ivr_exact(
                nlu=nlu,
                city=city,
                weather_data=weather_data,
                include_audio=include_audio,
                language=language,
            )
            if result is not None:
                return result

        # Niveau 2 : IVR concept (par culture seule)
        # Peut retourner une clarification si action sans culture (fix #94).
        result = await try_ivr_concept(
            nlu=nlu,
            city=city,
            include_audio=include_audio,
            language=language,
        )
        if result is not None:
            return result

        # Niveau 2.5 : question météo PURE (issue #355 T4). Répondre depuis la
        # prévision/météo construite (dioula validé, weather_conditions) plutôt
        # que d'inventer du dioula via DeepSeek+NLLB. Placé APRÈS l'IVR : quand
        # le corpus météo natif (T5) existera, try_ivr_exact gagnera
        # (source=ivr_exact, critère de succès #355) sans re-toucher ce routage.
        if is_pure_weather_intent(nlu):
            result = await build_meteo_response(
                nlu=nlu,
                weather_data=weather_data,
                city=city,
                include_audio=include_audio,
                language=language,
            )
            if result is not None:
                return result

        # Niveau 2.6 : question de DATE (« quelle est la date »). Réponse déterministe
        # avec la VRAIE date (datetime.now), AVANT DeepSeek → évite le refus HORS_SUJET
        # et la date hallucinée. Rendue en français (dette dioula tracée, ADR-0014 :
        # formulation dioula de la date = validation native).
        from app.services.chat.date_responder import (
            build_date_response,
            is_date_intent,
        )

        if is_date_intent(nlu):
            result = await build_date_response(
                nlu=nlu,
                city=city,
                include_audio=include_audio,
                language=language,
            )
            if result is not None:
                return result

        # Niveau 2.7 : « quelle culture pour ma zone » (#543). Intent DÉDIÉ
        # (QUESTION_CULTURE_ZONE) UNIQUEMENT — on ne touche pas au comportement
        # dioula existant de QUESTION_GENERALE. Réponse déterministe depuis la zone
        # agro-écologique, rendue en français (dette dioula tracée ADR-0014, comme
        # date_responder). Évite le refus HORS_SUJET en mode both (démo SODEXAM).
        from app.services.chat.culture_zone_responder import (
            CULTURE_ZONE_INTENT,
            build_culture_zone_response,
        )

        if nlu.intent == CULTURE_ZONE_INTENT:
            result = await build_culture_zone_response(
                nlu=nlu,
                city=city,
                include_audio=include_audio,
                language=language,
            )
            if result is not None:
                return result

        # Niveau 2.9 — GARDE LLM (ADR-0039). Dernier filtre avant le LLM :
        #   - famille à réponse VÉRIFIABLE (météo/prix/date) → le LLM est interdit
        #     (il n'a pas la donnée) : accusé explicite + escalade, jamais d'invention ;
        #   - sinon → le LLM répond, mais la question est escaladée en préventif
        #     pour produire une réponse validée qui la remplacera.
        from app.services.chat.llm_guard import (
            SOURCE_LLM_ESCALATED,
            build_escalation_response,
            escalate,
            guard_enabled,
            is_factual_intent,
        )

        if guard_enabled():
            if is_factual_intent(nlu):
                return await build_escalation_response(
                    nlu=nlu,
                    city=city,
                    include_audio=include_audio,
                    language=language,
                    user_id=user_id,
                )
            await asyncio.to_thread(escalate, nlu, city, user_id, SOURCE_LLM_ESCALATED)

        # Niveau 3 : DeepSeek dioula + traduction NLLB + TTS
        return await try_deepseek_dioula(
            nlu=nlu,
            weather_data=weather_data,
            city=city,
            include_audio=include_audio,
            language=language,
            user_id=user_id,
        )
