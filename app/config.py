"""
WOURI - Configuration
"""
from pydantic import Field
from pydantic_settings import BaseSettings
from functools import lru_cache
import logging
import os
import sys

from app.core.log_retention import (
    DEFAULT_FEEDBACK_RETENTION_DAYS,
    DEFAULT_LOG_RETENTION_DAYS,
)

logger = logging.getLogger(__name__)


# Issue #258 : helper extrait vers app/core/secrets.py (2e consommateur :
# app/db/url_resolver.py pour POSTGRES_PASSWORD_FILE). L'alias privé est
# conservé — get_settings() et les importeurs historiques restent valides.
from app.core.secrets import read_file_secret as _read_file_secret


class Settings(BaseSettings):
    """Configuration de l'application"""

    # Application
    app_name: str = "WOURI"
    app_version: str = "1.0.0"
    # ENV : "development" (défaut) ou "production"
    env: str = "development"
    # debug OFF par défaut — activer via DEBUG=true dans .env uniquement en développement
    # raison : expose stack traces + info-leak en cas d'accès accidentel prod
    debug: bool = False

    # DeepSeek API
    deepseek_api_key: str = ""
    deepseek_base_url: str = "https://api.deepseek.com/v1"
    deepseek_model: str = "deepseek-chat"

    # ========== CLOUD APIs (GRATUIT) ==========
    # Note: Lingva Translate est utilise pour la traduction (pas de cle requise)

    # Open-Meteo (gratuit, pas de clé)
    openmeteo_base_url: str = "https://api.open-meteo.com/v1"

    # TTS - VivienneMultilingualNeural: voix féminine plus naturelle et expressive
    tts_french_voice: str = "fr-FR-VivienneMultilingualNeural"
    audio_output_dir: str = "static/audio"

    # Origines CORS autorisées en production (CSV) — lu depuis ALLOWED_ORIGINS.
    # Vide => aucune origine cross-origin acceptée (refus par défaut, sûr). L4 #411.
    allowed_origins: str = ""

    # Hugging Face (local, pas de clé requise)
    hf_tts_model: str = "facebook/mms-tts-bam"
    hf_translator_model: str = "facebook/nllb-200-distilled-600M"

    # Sécurité API (optionnel en dev, obligatoire en prod)
    # Mettre une valeur dans .env pour activer : API_SECRET_KEY=votre_cle_secrete
    api_secret_key: str = ""

    # Issue #222 : clé précédente acceptée TEMPORAIREMENT pendant une rotation
    # zero-downtime de WOURI_API_KEY. Quand on rotate :
    #   1. Mettre API_SECRET_KEY_PREVIOUS=$OLD + API_SECRET_KEY=$NEW dans .env
    #   2. Restart wouri-api → accepte les 2 clés
    #   3. Restart whatsapp-server → envoie $NEW (peut envoyer $OLD à la marge)
    #   4. Vider API_SECRET_KEY_PREVIOUS après quelques minutes
    # Tant que cette var est définie, un warning est loggé au démarrage pour
    # alerter l'opérateur de purger après la fenêtre de rotation.
    api_secret_key_previous: str = ""

    # Langue TTS ivoirienne par défaut
    default_ivorian_language: str = "bam"

    # ========== Rétention logs PII (issue #215, ADR-0025) ==========
    # Durées de conservation appliquées par la purge quotidienne
    # (app/core/log_retention.py). Justifications : docs/compliance/artci-logs.md.
    # - logs applicatifs wourri-YYYY-MM-DD.log : transcriptions en clair → 30 j
    # - feedback-YYYY-MM.jsonl : pseudonymisés, reporting C5 saisonnier → 365 j
    # ge=1 : une rétention ≤ 0 rendrait le fichier du jour candidat à la purge
    # (perte des logs actifs) → refusée dès le chargement de la config.
    log_retention_days: int = Field(default=DEFAULT_LOG_RETENTION_DAYS, ge=1)
    feedback_retention_days: int = Field(default=DEFAULT_FEEDBACK_RETENTION_DAYS, ge=1)
    # Interrupteur de la purge (LOG_RETENTION_ENABLED) : False dans la suite de
    # tests (le lifespan TestClient purgerait le logs/ RÉEL du repo) et pour un
    # gel ops ponctuel. La politique ARTCI exige True en production.
    log_retention_enabled: bool = True

    # ========== Rate limiting (issue #307, ADR-0018) ==========
    # Limite GLOBALE unique appliquée à toutes les routes via default_limits
    # (middleware ApiKeyExemptRateLimitMiddleware). Le trafic authentifié par
    # clé API interne (whatsapp-server) est exempté. Format lib `limits` :
    # "120/minute", "10/second", "1000/hour". Validé au démarrage (fail-fast
    # dans app/security.py). Compteurs en mémoire PAR worker uvicorn (1 en
    # prod depuis #520) : avec N workers, la limite effective serait ~N×.
    rate_limit: str = "120/minute"

    # ========== Sécurité PII (P0-05) ==========
    # Salt pour anonymisation SHA-256 des user_id dans les logs
    # Générer une valeur aléatoire stable en prod :
    #   python -c "import secrets; print(secrets.token_hex(32))"
    # Laisser vide en dev (warn sera émis au premier appel)
    pii_salt: str = ""

    # ========== ASR Quality Gate ==========
    # Langue cible pour le gate ASR (filtre blocklist par langue).
    asr_language: str = "dyu"

    # NOTE (issue #339) : le setting `asr_vocab_sources` a été RETIRÉ. C'était du
    # dead config : aucun code ne le lisait, et le `VocabularyRegistry` / `_EXTRACTORS`
    # décrits dans ses commentaires n'ont jamais existé. Le vocabulaire réellement
    # utilisé est chargé par des chemins dédiés :
    #   - normalisation post-ASR  → app/services/asr/normalizer/ (nlu_concepts.json)
    #   - quality gate agricole   → app/services/asr/chain.py (AGRI_KEYWORDS hardcodés)
    #   - filtre langue OOV       → app/services/validation/lm_filter.py (lexique en paramètre)
    # Les datasets data/hf_datasets/{koumankan,findora}.json restent sur disque pour
    # le fine-tuning ASR (cf. finetune/), pas pour le runtime.

    # Blocklist d'hallucinations ASR (fichier JSON éditable).
    asr_hallucinations_path: str = "data/asr_hallucinations_dyu.json"

    # ========== PostgreSQL + pgvector (Sprint F — ADR-0008) ==========
    # URL de connexion Postgres au format psycopg :
    #   postgresql+psycopg://user:password@host:port/database
    # Valeur par défaut vide : Phase B est purement additive, aucun code prod
    # ne se connecte à Postgres tant que Phase C (adapter + double-écriture)
    # n'est pas livrée. Le script `scripts/import_corpus_ivr.py` et les tests
    # d'intégration construisent leur propre URL à partir des variables
    # POSTGRES_* du .env quand `postgres_url` n'est pas défini.
    postgres_url: str = ""

    # NOTE (#203, ADR-0008 Phase E terminée) : le feature flag
    # `corpus_storage_mode` a été RETIRÉ — pgvector est le backend corpus
    # unique (ChromaDB supprimé : incompatible numpy 2.x, np.float_ removed).
    # Un CORPUS_STORAGE_MODE résiduel dans un .env est ignoré sans erreur
    # (Config.extra = "ignore").

    # ========== Dashboard opérateur sans PII (issue #41, ADR-0017) ==========
    # Enregistre dans PostgreSQL uniquement des métadonnées techniques :
    # route normalisée, statut, durée, intent/culture/source internes et
    # indicateurs ASR/NLU. Aucun message, transcription, user_id ou IP.
    # Best-effort : si PostgreSQL est absent, les routes restent fonctionnelles.
    admin_metrics_enabled: bool = True

    # ========== Piper TTS (FR + EN) — portabilité OS ==========
    # Tous les chemins sont configurables via env var. Defaults universellement
    # portables (binaire dans PATH système + modèles via env explicite). Aucun
    # chemin Windows hardcoded.
    #
    # Exemples par OS :
    #   Linux/Mac (binaire installé via package ou wget) :
    #     PIPER_PATH=piper
    #     PIPER_MODEL_FR=/opt/piper-voices/fr_FR-tom-medium.onnx
    #     PIPER_MODEL_EN=/opt/piper-voices/en_US-amy-medium.onnx
    #   Windows :
    #     PIPER_PATH=C:\piper-tts\piper.exe
    #     PIPER_MODEL_FR=C:\piper-tts\fr_FR-tom-medium.onnx
    #     PIPER_MODEL_EN=C:\piper-tts\en_US-amy-medium.onnx
    #
    # Comportement défaut (env vars vides) : le binaire est cherché dans PATH
    # via "piper" et les modèles non configurés désactivent silencieusement le
    # TTS de la langue concernée (graceful degradation — pas de crash).
    piper_path: str = "piper"
    piper_model_fr: str = ""
    piper_model_en: str = ""

    # ========== Performance — feature flags + lazy load (issue #42) ==========
    # Permet de désactiver entièrement ou de différer le chargement des modèles
    # ML lourds pour réduire la RAM au démarrage. Indispensable sur Windows
    # 8 GB (page file limité → crashes mkl_malloc avec ~7-8 GB de modèles
    # chargés simultanément).
    #
    # ## Flags d'activation (enable_*) : désactive complètement le modèle
    # Si False : le modèle n'est ni pré-chargé ni chargeable. Les endpoints
    # concernés retournent 503 (Service Unavailable).
    #
    # ## Flags de pré-chargement (preload_*) : différe le chargement
    # Si False : le modèle reste « chargeable » mais n'est pas pré-chargé au
    # démarrage. Il est chargé au premier appel (via `model_registry`) avec
    # un coût latence de premier appel (~5-30s selon le modèle).
    #
    # ## Profils mémoire typiques (estimation après mesures empiriques)
    #   - Minimal (EN/FR + dioula lazy)        : ~3-4 GB  (whisper off, mms_dyu lazy)
    #   - Standard (config actuelle)            : ~7-8 GB
    #   - Full (tous pré-chargés)               : ~9-10 GB
    enable_whisper: bool = True
    enable_mms_dyu: bool = True
    enable_mms_bam: bool = True
    preload_tts_dioula: bool = True
    preload_tts_bambara: bool = True

    # ========== Omnilingual ASR (ADR-0002, ADR-0003) ==========
    # Provider Omnilingual créé en Phase 2 mais NON activé dans la chain
    # (sera activé en Phase 4 après benchmark Phase 3).
    # Voir docs/benchmarks/0002-omnilingual-env-setup.md pour install reproductible.
    omnilingual_enabled: bool = False
    # Variante : "300m", "1b", "1.2b", "7b" (cf. MODEL_CARDS dans omnilingual_provider.py)
    omnilingual_model_size: str = "300m"
    # Code langue {lang}_{script} parmi les 1672 langues supportées (ex: "dyu_Latn", "bam_Latn")
    omnilingual_default_lang: str = "dyu_Latn"

    # ========== Baoulé : voix du locuteur natif (ADR-0045) ==========
    # Base des enregistrements des réponses baoulé (lus par le locuteur pendant la
    # dictée, convertis en ogg/opus) — ex. le serveur voix baoulé sur RunPod :
    # https://<pod>-8000.proxy.runpod.net/audio. Vide = réponse baoulé sans audio.
    bci_audio_base_url: str = ""

    # ========== Qualité IVR (issue #297, ADR-0028) ==========
    # Phase A1 = INSTRUMENTATION SEULE : ces réglages n'induisent AUCUN rejet.
    #
    # Seuil de confiance NLU minimum pour utiliser la phrase reconstruite,
    # externalisé de NLUService.MIN_CONFIDENCE_THRESHOLD (#297). Défaut historique
    # conservé (0.2) → comportement inchangé. ge/le : une confiance vit dans [0,1].
    nlu_min_confidence: float = Field(default=0.2, ge=0.0, le=1.0)
    # Distance cosine pgvector (`<=>`, intervalle [0,2]) maximale tolérée pour
    # accepter un match IVR. DÉCLARÉ mais NON UTILISÉ en A1 (aucun gating) —
    # réservé à la phase A2. Valeur PROVISOIRE (1.0) : sera CALIBRÉE en A2 à partir
    # de la distribution des distances observées via l'instrumentation A1
    # (logs "[VDB-PG] best=... distance=... requete=question" : seules les
    # distances question ↔ réponse comptent, cf. #528). Ne pas s'appuyer dessus
    # pour l'instant.
    ivr_max_semantic_distance: float = Field(default=1.0, ge=0.0, le=2.0)

    # ========== Garde LLM : faits vérifiables + escalade (ADR-0039) ==========
    # Interdit au LLM de répondre sur les familles de questions dont il ne PEUT pas
    # connaître la vérité (il n'a aucune donnée) : la question va au moteur
    # déterministe, et si la donnée manque → accusé explicite + escalade vers le sas
    # de validation, JAMAIS une réponse inventée. Cause de l'hallucination constatée
    # en démo le 2026-09-23 (prévision météo d'une localité, servie par le LLM).
    #
    # Rollback sans redéploiement : passer LLM_GUARD_ENABLED=False restaure le
    # comportement antérieur (le LLM répond à tout ce que la cascade n'a pas servi).
    llm_guard_enabled: bool = True
    # Familles interdites au LLM, séparées par des virgules (externalisé —
    # `constraints.md` §1.2, aucune liste métier en dur). Périmètre arbitré le
    # 2026-09-24 : météo, prix de vente, date. Élargissable sur mesure (p. ex.
    # QUESTION_SAISON_PLANTATION) sans toucher au code.
    llm_factual_intents: str = (
        "QUESTION_METEO_AGRICOLE,QUESTION_VENTE,QUESTION_DATE"
    )

    # ========== Boucle de retour à l'agriculteur (ADR-0040) ==========
    # Tient la promesse « reviens me voir, je te donnerai la réponse » : à chaque
    # message, on regarde si une question escaladée de CET agriculteur a été validée
    # depuis, et on la lui remet. Recherche par empreinte dans le SENS DIRECT —
    # aucune table de ré-identification, aucune PII supplémentaire (ADR-0031/0025).
    # À False : le rappel est désactivé sans redéploiement (l'escalade, elle,
    # continue de fonctionner).
    pending_answers_enabled: bool = True

    # ========== Filtre LM anti-hallucination ASR (ADR-0029, issue #94) ==========
    # Rescoring KenLM (4-gram dioula CI) sur la transcription normalisée pour
    # détecter les hallucinations ASR type "ka ka aw" (kakawo fragmenté).
    # Câblé dans app/services/asr/chain.py APRÈS normalisation.
    #
    # OFF par défaut. Le filtre reste PASS-THROUGH (verdict HIGH, zéro impact)
    # tant que ce flag est False OU que le binaire KenLM est absent → aucune
    # régression du comportement ASR actuel. Activation en prod subordonnée à :
    #   1. binaire KenLM provisionné en V3 (monté en volume, cf. ci-dessous) ;
    #   2. benchmark WER sur ≥30 voix réelles + validation locuteur natif.
    # Ces 2 pré-requis sont une DETTE tracée (#94 / ADR-0029), hors de cette PR.
    enable_lm_rescoring: bool = False

    # Binaire KenLM : chemin surchargeable via l'env KENLM_DYU_PATH (même pattern
    # que MMS_DYU_ADAPTER_PATH — chemin d'artefact ML décidé au déploiement), lu
    # dans app/services/validation/lm_filter.py. Défaut : data/models/kenlm_dyu_agri.binary.
    # NE PAS versionner le binaire dans git. En V3, le monter en volume dans
    # data/models/ (répertoire déjà gitignored ET dockerignored via `models/`,
    # donc le binaire ne peut pas être commité ni embarqué par erreur), ex.
    # docker-compose.prod.yml (service wouri-api) :
    #   volumes: - ./data/models:/app/data/models:ro
    # Le défaut du chemin pointant déjà là, KENLM_DYU_PATH n'est utile que pour
    # un emplacement non standard.
    #
    # Seuils de verdict externalisés (calibrables sans redéploiement de code).
    # Défauts = littérature ASR langues basse-ressource (Kumar et al. 2023).
    # Field : hardening d'entrée — un seuil négatif/ratio hors [0,1] est refusé
    # dès le chargement de la config (cohérent avec log_retention_days). Ordering
    # attendu (non contraint tant que MEDIUM est inerte dans la chaîne) :
    # lm_ppl_caution < lm_ppl_reject et lm_oov_caution <= lm_oov_reject.
    lm_ppl_reject: float = Field(default=500.0, gt=0)       # ppl_norm > → REJECT (absurde)
    lm_ppl_caution: float = Field(default=150.0, gt=0)      # ppl_norm 150-500 → MEDIUM (faible confiance)
    lm_oov_reject: float = Field(default=0.40, ge=0, le=1)  # >40% mots hors-vocabulaire → REJECT
    lm_oov_caution: float = Field(default=0.15, ge=0, le=1)  # 15-40% OOV → MEDIUM (faible confiance)
    lm_repeat_max_reject: int = Field(default=3, ge=1)      # >3 répétitions d'un bigramme → REJECT

    # ========== Classification météo (issue #517, ADR-0038) ==========
    # Les templates dioula validés nativement sont PROSPECTIFS (`sanji bɛ na`
    # = « la pluie vient »). Ils sont donc alimentés par la précipitation
    # ATTENDUE sur la fenêtre à venir, et non plus par le bloc `current`
    # d'Open-Meteo qui mesure 15 minutes (`interval: 900`).
    #
    # Dernière heure incluse dans la fenêtre, en heure locale. 23 = jusqu'à la
    # fin de journée, l'horizon de décision d'une journée de travail.
    meteo_window_end_hour: int = Field(default=23, ge=0, le=23)

    # ⚠ SEUILS NON SOURCÉS — dette tracée par ADR-0038 §5.
    # Ces valeurs sont HÉRITÉES : elles n'ont jamais fait l'objet d'une
    # validation agronomique, ni pour la fenêtre de 15 min d'origine, ni pour
    # la fenêtre de prévision actuelle. Les externaliser ici les rend
    # ajustables sans redéploiement ; cela ne les légitime PAS.
    # Sourçage à obtenir auprès du CNRA ou de l'ANADER — cf. issue de suivi.
    #
    # Un cumul de précipitation ne vaut que rapporté à SA fenêtre (issue #524) :
    # 5 mm attendus d'ici la fin de journée et 5 mm sur les 24 h de demain ne
    # décrivent pas le même phénomène. Les deux chemins ont donc chacun leur
    # réglage — ils partageaient le même avant #524, et recalibrer l'un
    # déplaçait silencieusement l'autre.
    #
    # Fenêtre intra-journalière : cumul de l'heure courante à
    # `meteo_window_end_hour` (`precipitation_attendue`), servi par
    # `meteo_injector.build_meteo_bambara`.
    meteo_seuil_grosse_pluie_mm: float = Field(default=5.0, ge=0)
    meteo_seuil_pluie_legere_mm: float = Field(default=0.0, ge=0)

    # Journée entière : cumul des 24 h de demain (`precipitation_sum`
    # d'Open-Meteo), servi par `meteo_injector.build_meteo_prevision` (#355).
    #
    # ⚠ Défauts volontairement IDENTIQUES à ceux de la fenêtre intra-journalière :
    # les différencier est une décision AGRONOMIQUE, hors de portée de #524 qui
    # ne fait que découpler les deux réglages. Tant que le sourçage CNRA/ANADER
    # n'est pas obtenu, aucune valeur distincte n'est inventée ici — la
    # séparation rend ce recalibrage possible sans redéploiement de code.
    meteo_seuil_grosse_pluie_mm_journalier: float = Field(default=5.0, ge=0)
    meteo_seuil_pluie_legere_mm_journalier: float = Field(default=0.0, ge=0)

    # Seuil de chaleur : porte sur un MAXIMUM de température, pas sur un cumul.
    # Un maximum sur la fin de journée et un maximum sur 24 h sont la même
    # grandeur statistique — ce seuil n'a donc pas à être dédoublé (#524).
    meteo_seuil_chaleur_c: float = Field(default=33.0)

    @property
    def is_production(self) -> bool:
        return self.env.lower() == "production"

    @property
    def cors_allowed_origins(self) -> list[str]:
        """Origines CORS autorisées (parse ALLOWED_ORIGINS en liste, CSV)."""
        return [o.strip() for o in self.allowed_origins.split(",") if o.strip()]

    class Config:
        env_file = ".env"
        env_file_encoding = "utf-8"
        # Tolère les variables du .env lues ailleurs via os.getenv (FFMPEG_PATH
        # par app/services/_ffmpeg.py, HF_TOKEN par les services HuggingFace...)
        # sans les redéclarer ici. Sans ça, Pydantic lève extra_forbidden et
        # l'API ne démarre pas quand ces variables sont présentes dans .env.
        extra = "ignore"


@lru_cache()
def get_settings() -> Settings:
    """Retourne les settings (cached).

    Issues #213 + #259 : si `API_SECRET_KEY_FILE` / `API_SECRET_KEY_PREVIOUS_FILE`
    sont définis (pattern Docker secrets), leur contenu OVERRIDE les
    valeurs lues depuis `.env`. Cela permet de stocker les secrets dans
    des fichiers mode 0600 sur la VM plutôt que dans des env vars
    (visibles via `docker inspect`).
    """
    # Construire les overrides depuis Docker secrets si présents.
    overrides: dict[str, str] = {}
    if file_secret := _read_file_secret("API_SECRET_KEY"):
        overrides["api_secret_key"] = file_secret
    # Issue #259 : clé PRÉCÉDENTE en fichier (rotation zero-downtime sans
    # remettre de clé en clair dans l'env). Fichier vide (état normal hors
    # rotation) → pas d'override → fallback env/.env, '' par défaut.
    if file_secret := _read_file_secret("API_SECRET_KEY_PREVIOUS"):
        overrides["api_secret_key_previous"] = file_secret

    s = Settings(**overrides)
    # En production : forcer debug=False et exiger API_SECRET_KEY
    if s.is_production:
        if not s.api_secret_key:
            logger.critical(
                "[SECURITY] ERREUR : ENV=production mais API_SECRET_KEY est vide. "
                "Configurez API_SECRET_KEY dans .env avant de démarrer en production."
            )
            sys.exit(1)
        # Forcer debug=False même si le .env dit debug=True
        object.__setattr__(s, "debug", False)
    return s


# Créer le dossier audio si nécessaire
settings = get_settings()
os.makedirs(settings.audio_output_dir, exist_ok=True)
