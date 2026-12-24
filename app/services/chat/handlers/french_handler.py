"""
WOURI — FrenchHandler : chemin francais via DeepSeek direct (ADR-0015 PR 1/4).

Premier handler implementant le Protocol `LanguageHandler`. Extrait de
`app.services.chat.deepseek_router.try_deepseek_french` (refactor P2-09 PR 5/5).

Pipeline :
    1. DeepSeek API genere une reponse FR (cf. system prompt `Language.FRENCH`)
    2. Si include_audio : Piper TTS FR -> audio OGG Opus
    3. ChatResult avec response=FR, audio_url=TTS_FR

Pattern : classe stateless (pas d'etat instance) — l'instance dans
`HANDLERS[Language.FRENCH]` est partagee entre toutes les requetes. Toute
ressource (modele Piper, client httpx DeepSeek) est gerée via singletons
lazy dans les modules importes (`app.services.deepseek`, `app.services.tts_french`).

Ref : ADR-0015 docs/adr/0015-strategy-pattern-cascade-chat-et-anglais.md
Issue : #276 (PR 1/4)
"""
from __future__ import annotations

import asyncio
import logging
from typing import Optional

from app.models.schemas import Language
from app.services.chat._types import ChatResult
from app.services.chat.nlu_preprocessor import NLUResult
from app.services.chat.weather_access import WeatherSource, resolve_weather

logger = logging.getLogger(__name__)


class FrenchHandler:
    """Handler pour `Language.FRENCH` : DeepSeek FR direct + TTS Piper FR.

    Pas de cascade IVR : le corpus n'a pas de chemin direct FR-seulement
    (les entrees corpus servent au mode dioula/both via traduction NLLB).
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
        """Genere reponse FR via DeepSeek + TTS optionnel.

        Identique a `deepseek_router.try_deepseek_french` mais encapsule
        dans une classe respectant le Protocol `LanguageHandler`.
        """
        # Niveau meteo direct (meme logique que DioulaHandler, ajout OCP) : une
        # question meteo PURE est servie depuis Open-Meteo + weather_conditions
        # (texte FR + audio FR), AVANT DeepSeek. Repond de facon chiffree et
        # fiable meme si DeepSeek est indisponible/lent. Le fallback DeepSeek
        # ci-dessous reste inchange si la donnee meteo manque (build renvoie None).
        from app.services.chat.meteo_responder import (
            build_meteo_response,
            is_pure_weather_intent,
        )

        if is_pure_weather_intent(nlu):
            meteo = await build_meteo_response(
                nlu=nlu,
                weather_data=weather_data,
                city=city,
                include_audio=include_audio,
                language=language,
            )
            if meteo is not None:
                return meteo

        # Niveau « quelle culture pour ma zone » (#509 C2, ajout OCP) : réponse
        # déterministe depuis la zone agro-écologique, AVANT DeepSeek → répond au
        # « quelle culture pour ma région » que la démo SODEXAM laissait sans
        # résultat. Fallback DeepSeek conservé (build renvoie None si donnée absente).
        from app.services.chat.culture_zone_responder import (
            build_culture_zone_response,
            is_culture_zone_intent,
        )

        if is_culture_zone_intent(nlu):
            cz = await build_culture_zone_response(
                nlu=nlu,
                city=city,
                include_audio=include_audio,
                language=language,
            )
            if cz is not None:
                return cz

        # Niveau « quelle est la date du jour » (ajout OCP) : réponse déterministe
        # avec la VRAIE date, AVANT DeepSeek → évite la date hallucinée par DeepSeek
        # (bug prod « mardi 15 avril 2025 »).
        from app.services.chat.date_responder import (
            build_date_response,
            is_date_intent,
        )

        if is_date_intent(nlu):
            dated = await build_date_response(
                nlu=nlu,
                city=city,
                include_audio=include_audio,
                language=language,
            )
            if dated is not None:
                return dated

        # CORPUS VALIDÉ (issue #574, ajout OCP) — la connaissance validée par des
        # locuteurs natifs atteint enfin le mode français. Même cascade que
        # `DioulaHandler` (niveau 1 exact, puis niveau 2 par concept), mêmes
        # fonctions : rien n'est réécrit, le handler se câble dessus.
        #
        # PLACÉ APRÈS les réponses déterministes ci-dessus, et c'est délibéré :
        # le corpus n'a AUCUNE entrée pour leurs intents (relevé sur les 197
        # entrées de `corpus_ivr.json` : aucun `QUESTION_METEO_AGRICOLE`,
        # `QUESTION_DATE` ni `QUESTION_CULTURE_ZONE`), donc il ne leur prend
        # aucune question — tandis que le niveau 2 pourrait, lui, renvoyer une
        # demande de clarification devant une « action sans culture » et priver
        # la question de sa réponse déterministe (#509/#511).
        #
        # PLACÉ AVANT le garde LLM : une réponse déjà validée ne doit ni être
        # escaladée en préventif, ni recevoir l'accusé de réception.
        from app.services.chat.ivr_searcher import try_ivr_concept, try_ivr_exact

        if nlu.intent:
            ivr = await try_ivr_exact(
                nlu=nlu,
                city=city,
                weather_data=weather_data,
                include_audio=include_audio,
                language=language,
            )
            if ivr is not None:
                return ivr

        ivr = await try_ivr_concept(
            nlu=nlu,
            city=city,
            include_audio=include_audio,
            language=language,
        )
        if ivr is not None:
            return ivr

        # GARDE LLM (ADR-0039) — même régime qu'en dioula/both (arbitrage Q4) :
        # le LLM est interdit sur les familles à réponse vérifiable (météo/prix/date),
        # et toute question hors corpus est escaladée en préventif. Depuis #574, la
        # cascade IVR ci-dessus a déjà eu sa chance : le garde reste le rempart
        # contre une réponse inventée pour tout ce que le corpus ne couvre pas.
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

        from app.services.deepseek import chat_with_deepseek
        from app.services.tts_french import synthesize_french

        # Le system prompt EMBARQUE la meteo (deepseek.py:48-55) : chargement
        # effectif ici, et nulle part avant (issue #538).
        response_text = await chat_with_deepseek(
            message=nlu.message_for_deepseek,
            weather_data=await resolve_weather(weather_data),
            language=Language.FRENCH,
            user_id=user_id,
        )

        audio_url = None
        if include_audio:
            audio_url = await synthesize_french(response_text)

        return ChatResult(
            response=response_text,
            audio_url=audio_url,
            city=city,
            language=language.value,
            audio_language="Français" if audio_url else None,
            # #359 : sans meta, le feedback recevait source='unknown' et le
            # trafic FR était invisible dans top_sources (source IS NULL).
            # ADR-0039 : `intent` ajouté — sans lui, TOUTES les lignes LLM
            # françaises portaient intent=NULL dans admin_request_metrics (constaté
            # sur les 21 réponses LLM du 23/09), rendant impossible de savoir quelles
            # questions partent au LLM, donc de vérifier l'effet de ce garde.
            meta={"intent": nlu.intent, "source": "deepseek_french"},
        )
