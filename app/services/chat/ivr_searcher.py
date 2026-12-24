"""
WOURI — IVRSearcher : extraction de `chat_service.py` (refactor P2-09 PR 4/5).

Module qui gere la cascade IVR (Interactive Voice Response = corpus pre-redige
par culture/intent) :
  - `try_ivr_exact()` : niveau 1, match exact intent + culture
  - `try_ivr_concept()` : niveau 2, fallback par concept seul
  - `clarify_missing_culture()` : action agricole sans culture → demande clarif
  - `search_ivr_by_concept()` : utilitaire interne pour try_ivr_concept

Pattern : fonctions module-level (pas de classe car aucun etat persistant).
Toutes les fonctions sont async car `corpus_service` (pgvector) utilise
`asyncio.to_thread` pour wrapper l'embedding SentenceTransformer.

Refs :
  - Issue parent : #204 Sprint L item P2-09
  - PR precedente : #266 (PR 3/5 NLUPreprocessor)
  - Pattern source : #262 (PR 1/5 MeteoInjector), #265 (PR 2/5 CityDetector)
"""
from __future__ import annotations

import asyncio
import logging
import re
from typing import Optional

from app.data.calendrier_agricole import get_conseil_saisonnier
from app.models.schemas import Language
from app.services.chat._types import ChatResult
from app.services.chat.meteo_injector import inject_meteo, meteo_demandee
from app.services.chat.nlu_preprocessor import ACTION_TO_INTENT, NLUResult
from app.services.chat.weather_access import WeatherSource, resolve_weather

logger = logging.getLogger(__name__)


def _result_matches_requested_cultures(result: dict, cultures: list[str]) -> bool:
    """Refuse qu'un fallback `intent seul` réponde pour une autre culture.

    Les backends retournent `cultures` comme chaîne CSV (Chroma) ou comme
    première culture (pgvector). Une entrée générique `*` reste autorisée.
    L'absence du champ est tolérée pour les anciens adapters et les tests.
    """
    raw_cultures = result.get("cultures")
    if not raw_cultures:
        return True

    returned = {
        culture.strip()
        for culture in str(raw_cultures).split(",")
        if culture.strip()
    }
    return "*" in returned or bool(returned.intersection(cultures))


async def _audio_corpus(
    bam: str, fr: str, language: Language,
) -> tuple[Optional[str], Optional[str]]:
    """Audio d'une reponse de corpus, dans la langue demandee (issue #574).

    FRENCH -> voix francaise (Piper) sur le texte francais : servir l'audio
    dioula a un francophone n'aurait aucun sens. Tous les autres modes gardent
    l'audio dioula, comportement historique inchange.

    Meme regle, meme forme que `meteo_responder.build_meteo_response` : le choix
    de la voix suit la langue demandee, pas la langue du corpus.

    Returns:
        (audio_url, audio_language) — `(None, None)` si la synthese echoue.
    """
    if language == Language.FRENCH:
        from app.services.tts_french import synthesize_french

        url = await synthesize_french(fr)
        return url, ("Français" if url else None)

    url = await _synthesize_dioula(bam)
    return url, ("Dioula" if url else None)


async def _synthesize_dioula(text: str) -> Optional[str]:
    """Wrapper async pour synthese TTS dioula.

    Identique a `ChatService._synthesize_dioula` — duplique ici pour eviter
    un import circulaire (chat_service importe ivr_searcher). Cette
    duplication peut etre eliminee en PR 5/5 si on extrait aussi
    `synthesize_dioula` dans un module dedie.
    """
    from app.services.tts_dioula import synthesize_dioula_text
    return await asyncio.to_thread(synthesize_dioula_text, text)


# ─────────────────────────────────────────────
# Etape 3 : IVR exact (match intent + culture)
# ─────────────────────────────────────────────


async def try_ivr_exact(
    nlu: NLUResult,
    city: str,
    weather_data: WeatherSource,
    include_audio: bool,
    language: Language,
) -> Optional[ChatResult]:
    """Cherche une reponse IVR exacte par intent + culture.

    Retourne None si nlu.intent est vide, ou erreur VDB, ou pas de match
    corpus. Sinon ChatResult avec response (FR par contrat #167),
    response_dioula, audio_url (TTS si include_audio), meta complete.
    """
    # Backend corpus unique : pgvector (ADR-0008 Phase E terminée, #203 —
    # la façade multi-backend et Chroma ont été retirés).
    from app.services.corpus_service import chercher_reponse_ivr, get_phrases_for_intent

    # Ordre du NLU : première culture citée en tête (ADR-0041). Toute la liste est
    # transmise au corpus, qui sert la culture suivante quand la première n'a pas
    # d'entrée pour l'intent (repli documenté dans chercher_reponse_ivr, essai 1).
    cultures = [k for k in nlu.concepts if k.startswith("CULTURE_") or k.startswith("ANIMAL_")]
    conditions = [k for k in nlu.concepts if k.startswith("PROBLEME_") or k.startswith("TEMPS_")]

    if not nlu.intent:
        return None

    try:
        # Sprint G.2 (issue #193) : `chercher_reponse_ivr` invoque
        # `corpus_service._embed_query()` (SentenceTransformer.encode
        # ~50-200ms) qui bloque le event loop FastAPI sans `to_thread`.
        result = await asyncio.to_thread(
            chercher_reponse_ivr,
            nlu.intent,
            cultures if cultures else ["*"],
            conditions,
            # #528 : embedder la question posée, pas l'étiquette d'intent — c'est
            # elle qui départage les réponses d'une même cellule intent × culture.
            query_text=nlu.message_original,
        )
    except Exception as e:
        logger.error("[IVR] VDB erreur: %s", e)
        return None

    if not result:
        return None

    if not _result_matches_requested_cultures(result, cultures):
        logger.warning(
            "[IVR] Réponse inter-culture rejetée: id=%s demandées=%s retournée=%s",
            result.get("id"),
            cultures,
            result.get("cultures"),
        )
        return None

    logger.info("[IVR] exact: %s (intent=%s)", result["id"], nlu.intent)
    ivr_bambara = result["reponse_bambara"]
    ivr_fr = result.get("reponse_fr", "")

    # Remplacer {{METEO_CONTEXTUEL}} (bam) et {{METEO_FR}} (fr).
    # La meteo n'est CHARGEE que si la reponse servie porte un tag (issue
    # #538) : 193 entrees de corpus sur 197 n'en ont aucun.
    if meteo_demandee(ivr_bambara, ivr_fr):
        ivr_bambara, ivr_fr = inject_meteo(
            ivr_bambara, ivr_fr, await resolve_weather(weather_data), city,
        )

    # Securite : effacer tags residuels
    ivr_bambara = re.sub(r"\{\{[^}]+\}\}", "", ivr_bambara).strip()
    ivr_fr = re.sub(r"\{\{[^}]+\}\}", "", ivr_fr).strip()

    # Conseil saisonnier (bilingue) : il porte sur la culture de la réponse servie,
    # jamais sur une autre culture citée dans la question. Réponse générique (`*`)
    # ou champ absent (anciens adapters, tests) : première culture citée.
    culture_servie = result.get("cultures")
    if culture_servie in (None, "", "*"):
        culture_servie = next((c for c in cultures if c.startswith("CULTURE_")), None)
    conseil = get_conseil_saisonnier(
        [culture_servie] if culture_servie else [], intent=nlu.intent
    )
    if conseil:
        if conseil.get("phase") == "plantation_passe":
            # #509 C1 : hors saison de semis, le conseil daté fait AUTORITÉ. Le
            # texte figé du corpus suppose la bonne saison (« prépare maintenant »)
            # et contredirait « la saison est passée » → on le remplace au lieu de
            # concaténer, pour ne pas produire un message incohérent.
            ivr_fr = conseil["fr"] or ivr_fr
            ivr_bambara = conseil["bambara"] or ivr_bambara
        else:
            ivr_bambara = ivr_bambara + " " + conseil["bambara"]
            if ivr_fr:
                ivr_fr = ivr_fr + " " + conseil["fr"]

    # Mode francais (issue #574) : le corpus valide est servi en francais. Repli
    # EXPLICITE si l'entree n'a pas de version francaise — on ne sert pas du
    # dioula a un francophone et on n'invente rien (ADR-0014) : la cascade
    # continue, exactement comme avant #574. Les autres modes gardent le repli
    # historique (`response=ivr_fr or ivr_bambara`) plus bas.
    if language == Language.FRENCH and not ivr_fr:
        logger.info(
            "[IVR] exact %s sans version francaise → repli cascade (mode FR)",
            result["id"],
        )
        return None

    audio_url = None
    audio_language = None
    if include_audio:
        audio_url, audio_language = await _audio_corpus(
            ivr_bambara, ivr_fr, language,
        )

    # Phrases attestees (pour meta). Deux requetes SQL synchrones
    # (`corpus_service.get_phrases_for_intent`, via `engine.connect()`) : comme
    # l'embedding ci-dessus, elles sortent de la boucle d'evenements (#644,
    # 3e occurrence apres #193 et #622). Sans `to_thread`, le processus unique
    # ne servait personne pendant ces requetes — ni un autre agriculteur, ni
    # l'atelier du locuteur, ni le controle de sante.
    try:
        phrases_att = await asyncio.to_thread(
            get_phrases_for_intent, nlu.intent, cultures,
        )
    except Exception:
        phrases_att = []

    return ChatResult(
        # response = FR par contrat (cf. #167). Fallback bambara uniquement si
        # l'entree corpus n'a pas reponse_fr (aucune actuellement, garde-fou) —
        # et jamais en mode francais, qui a rendu la main plus haut (#574).
        response=ivr_fr or ivr_bambara,
        # Mode francais : aucun dioula servi, ni en texte ni en audio (#574).
        response_dioula=None if language == Language.FRENCH else ivr_bambara,
        audio_url=audio_url,
        city=city,
        language=language.value,
        audio_language=audio_language,
        meta={
            "intent": nlu.intent,
            "cultures": cultures,
            "source": "ivr_exact",
            "phrases_attestees": [p["text"] for p in phrases_att[:3]] if phrases_att else [],
        },
    )


# ─────────────────────────────────────────────
# Etape 4 : Fallback IVR par concept
# ─────────────────────────────────────────────


async def try_ivr_concept(
    nlu: NLUResult,
    city: str,
    include_audio: bool,
    language: Language,
) -> Optional[ChatResult]:
    """Cherche une reponse IVR approchee par concept (niveau 2)."""
    logger.info("[IVR] Hors corpus (intent=%s) → recherche concept", nlu.intent)

    # Fix #94 : detection action agricole sans culture → clarification
    has_agri_action = any(
        a in nlu.concepts for a in (
            "ACTION_PLANTER", "ACTION_CHERCHER_CONSEIL",
            "ACTION_RECOLTER", "ACTION_ARROSER",
            "ACTION_TRAITER", "ACTION_STOCKER",
        )
    )
    has_culture = any(
        k.startswith("CULTURE_") or k.startswith("ANIMAL_")
        for k in nlu.concepts
    )
    if has_agri_action and not has_culture:
        logger.info("[IVR] Action agricole sans culture → clarification")
        return await clarify_missing_culture(city, include_audio, language, nlu)

    ivr_result = await search_ivr_by_concept(nlu.concepts, query_text=nlu.message_original)
    if not ivr_result:
        return None

    ivr_bambara = ivr_result["reponse_bambara"]
    ivr_fr = ivr_result["reponse_fr"]

    # Meme repli explicite qu'au niveau 1 en mode francais (issue #574).
    if language == Language.FRENCH and not ivr_fr:
        logger.info("[IVR] concept sans version francaise → repli cascade (mode FR)")
        return None

    audio_url = None
    audio_language = None
    if include_audio:
        audio_url, audio_language = await _audio_corpus(
            ivr_bambara, ivr_fr, language,
        )

    cultures = [k for k in nlu.concepts if k.startswith("CULTURE_") or k.startswith("ANIMAL_")]
    return ChatResult(
        response=ivr_fr or ivr_bambara,
        response_dioula=None if language == Language.FRENCH else ivr_bambara,
        audio_url=audio_url,
        city=city,
        language=language.value,
        audio_language=audio_language,
        meta={"intent": nlu.intent, "cultures": cultures, "source": "ivr_fallback"},
    )


async def clarify_missing_culture(
    city: str,
    include_audio: bool,
    language: Language,
    nlu: NLUResult,
) -> ChatResult:
    """Demande a l'utilisateur de preciser la culture (fix #94)."""
    message_dyu = (
        "N'ma a faamu ka ɲɛ. I be kuma sɛnɛ fɛn juma kan? "
        "Malo, kaba, tiga, kakawo wala dɔ wɛrɛ?"
    )
    message_fr = (
        "Je n'ai pas bien compris. De quelle culture parles-tu ? "
        "Riz, maïs, arachide, cacao ou autre ?"
    )

    # Les deux formulations existent : la clarification est servie dans la
    # langue demandee, sans repli a prevoir (issue #574).
    audio_url = None
    audio_language = None
    if include_audio:
        audio_url, audio_language = await _audio_corpus(
            message_dyu, message_fr, language,
        )

    return ChatResult(
        response=message_fr,
        response_dioula=None if language == Language.FRENCH else message_dyu,
        audio_url=audio_url,
        city=city,
        language=language.value,
        audio_language=audio_language,
        meta={
            "intent": nlu.intent,
            "source": "clarification_culture",
            "detected_actions": [a for a in nlu.concepts if a.startswith("ACTION_")],
        },
    )


# ─────────────────────────────────────────────
# Utilitaire interne : recherche par concept
# ─────────────────────────────────────────────


async def search_ivr_by_concept(
    concepts: dict, query_text: Optional[str] = None
) -> Optional[dict]:
    """Recherche IVR par concept (fallback niveau 2).

    Retourne un dict {reponse_bambara, reponse_fr} pour permettre au caller
    d'envoyer la version FR dans `response` et la version dioula dans
    `response_dioula` (cf. issue #166).

    `query_text` : la question de l'agriculteur, transmise au corpus pour
    départager les entrées d'une même cellule (#528).
    """
    if not concepts:
        return None

    from app.services.corpus_service import chercher_reponse_ivr

    # Même ordre et même repli sur la culture suivante que try_ivr_exact.
    cultures = [k for k in concepts if k.startswith("CULTURE_") or k.startswith("ANIMAL_")]
    if not cultures:
        # Fix #94 : plus de fallback silencieux vers CULTURE_MAIS.
        logger.info("[IVR] Action agricole sans culture detectee → clarification necessaire")
        return None

    intent_candidat = next(
        (intent for action, intent in ACTION_TO_INTENT.items() if action in concepts),
        None,
    )

    try:
        if intent_candidat:
            result = await asyncio.to_thread(
                chercher_reponse_ivr, intent_candidat, cultures, [], query_text=query_text
            )
            if result and _result_matches_requested_cultures(result, cultures):
                logger.info("[IVR] concept: %s (intent=%s)", result["id"], intent_candidat)
                return {
                    "reponse_bambara": result["reponse_bambara"],
                    "reponse_fr": result.get("reponse_fr", ""),
                }

        result = await asyncio.to_thread(
            chercher_reponse_ivr, "CONSEIL_PRODUCTION", cultures, [], query_text=query_text
        )
        if result and _result_matches_requested_cultures(result, cultures):
            logger.info("[IVR] concept: %s (CONSEIL_PRODUCTION)", result["id"])
            return {
                "reponse_bambara": result["reponse_bambara"],
                "reponse_fr": result.get("reponse_fr", ""),
            }
    except Exception as e:
        logger.error("[IVR] erreur recherche par concept: %s", e)

    return None
