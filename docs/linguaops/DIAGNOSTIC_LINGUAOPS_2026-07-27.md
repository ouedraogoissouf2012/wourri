# Diagnostic WOURI LinguaOps — état réel du code

> **Date** : 2026-07-27
> **Auteur** : Assistant (Claude) — sur demande de Ouedraogo Issouf / Ruben
> **Statut** : Diagnostic fondé sur lecture du code réel. Aucune décision engagée.
> **Objet** : Établir, preuve à l'appui, ce qui existe et ce qui manque pour construire
> **WOURI LinguaOps** — le système de gestion continue des connaissances linguistiques.

---

## 0. Comment lire ce document

Toutes les affirmations ci-dessous sont **fondées sur le code réel**, cité au format
`fichier:ligne`. Rien n'est supposé. Les faits les plus structurants ont été relus
directement (feedback auto-injection, import `TRUNCATE`) ; les autres proviennent de
5 explorations parallèles du dépôt (feedback/ASR, `bambara_validator`, schéma corpus,
cascade chat, ADRs).

Ce diagnostic ne propose **aucune solution** et n'engage **aucun code**. Il sert de
base factuelle à la rédaction de **l'ADR-0016 « WOURI LinguaOps »** et aux issues
d'implémentation associées.

---

## 1. La vision LinguaOps vs. la réalité du code

La mission LinguaOps veut alimenter le corpus à partir de **7 signaux** : sources
externes, datasets, contributions communautaires, erreurs réelles des utilisateurs,
transcriptions ASR à faible confiance, feedbacks négatifs/ambigus, et mots inconnus.

Constat central : **presque aucun de ces signaux n'est capturé durablement aujourd'hui.**

| Signal voulu (vision) | État réel dans le code | Preuve (`fichier:ligne`) |
|---|---|---|
| Feedback négatif / ambigu | 👍/👎 strict uniquement, en **JSONL fichier plat**, pas de SQL. Tout feedback textuel/nuancé est **jeté**. | `whatsapp-server/lib/onboarding.js:294-306`, `wouri-api/app/routers/feedback.py:22-23` |
| Question réelle de l'utilisateur | **Jamais enregistrée** avec le vote. `reponse_bambara` est tronquée (120/200 car.). | `wouri-api/app/routers/feedback.py:53-61` |
| Transcription ASR faible confiance | **Aucun score capturé.** NeMo/Soloni retourne le texte seul, le score est ignoré. | `wouri-api/app/services/asr_soloni_nemo.py:105-107` |
| Mots inconnus (OOV) | **Rien loggé.** `DioulaLMFilter` (OOV / perplexité) existe mais est **désactivé et non câblé** — aucun import en production. | `wouri-api/app/services/validation/lm_filter.py:18-24` |
| Historique des interactions | **RAM volatile** : 10 msg max, 24 h, perdu à chaque redémarrage. Aucun corpus d'usage réel récoltable. | `wouri-api/app/services/conversation_history.py:10-14` |
| Négatifs → réécriture corpus | Le fichier dédié `data/feedback_negatif.jsonl` **n'existe même pas encore** (créé au 1er négatif `ivr_exact`). | vérifié : `ls` échoue |
| Sources externes (scraping/datasets) | `bambara_validator.py` scrape et vote, mais **n'écrit nulle part** (read-only, retour en mémoire). | `wouri-api/tools/bambara_validator.py` (tous les `open()` en lecture) |

**Conclusion 1 — Il n'y a presque rien à valider parce que rien n'est collecté.**
Avant même de parler d'un pipeline de validation, le socle de **capture** est absent.
C'est le vrai point de départ de LinguaOps.

---

## 2. Le moteur de découverte existe déjà — mais il est décapité

`wouri-api/tools/bambara_validator.py` (978 lignes) est un **moteur de vote pondéré
multi-sources**, bien structuré (interface `Source` ABC issue du refactor #233) :

- **`TfidfSource`** — TF-IDF sur paires alignées (Bayelemabaga, Koumankan, Findora).
- **`HttpScraperSource`** — scrape Bamadaba (CNRS), VOA Bambara, Bambara.org, Bamanankan.
- **`LookupSource`** — lookup direct dans `agri_dict.json`.
- **Confirmation** — bonus si le terme apparaît dans jeli-asr (oral) ou le treebank UD.
- **Orchestration** — `trouver_meilleur_terme()` fait voter les sources et classe les termes.

**Mais tout l'aval manque :**

1. **Aucune persistance.** Tous les `open()` sont en lecture seule ; la fonction retourne
   un `dict` Python en mémoire. Aucun artefact produit, aucun changelog, aucun snapshot.
2. **Aucune licence** par terme ou par source (le concept n'existe que dans un autre
   outil isolé, `download_hf_datasets.py`).
3. **Aucune quarantaine** — les termes douteux sont juste classés plus bas.
4. **Aucune validation humaine outillée** — `valider_terme_existant()` retourne une
   chaîne `"verifier_manuellement"` mais aucune file d'attente, aucun statut persisté.
5. **Aucun étiquetage `dyu` vs `bam` en sortie** — les variantes sont **fusionnées**
   dans un pool de votes ; la seule préférence dioula CI est encodée dans les *poids*.
6. **Découplé du corpus** — ce sont `inject_phrases_ivr.py` et `fix_syntax_v19*.py` qui
   écrivent réellement `corpus_ivr.json`, **sans aucun lien traçable** avec la découverte.

**Conclusion 2 — On a un « scoreur » sans aval.** LinguaOps, c'est précisément la chaîne
manquante : persistance → provenance → licence → quarantaine → validation → staging →
versionnement → promotion.

---

## 3. Le corpus est un monolithe remplacé en bloc — aucun cycle de vie

État réel du stockage (double : ChromaDB legacy + PostgreSQL/pgvector, feature-flag
`corpus_storage_mode`, défaut `chroma`) :

- **Remplacement total à l'import** : `TRUNCATE TABLE corpus_phrases_attestees,
  corpus_entries, corpus_metadata RESTART IDENTITY CASCADE` puis ré-insertion complète.
  `wouri-api/scripts/import_corpus_ivr.py:114-124`. Aucun historique n'y survit.
- **Aucun statut de cycle de vie par entrée** — pas de colonne `status`/`state`
  (`active` / `candidate` / `quarantine` / `retired`). Toute entrée est immédiatement live.
- **Aucun versionnement par entrée, aucune table d'historique/révisions.**
- **Version = string scalaire globale** dans la table `corpus_metadata` (clé/valeur) —
  ce n'est pas un registre de versions. `alembic/versions/0001_create_corpus_schema.py`.
- **`langue` (dyu/bam) perdue à l'import SQL** : elle n'existe que sur
  `phrases_attestees` dans le JSON, jamais persistée en colonne. Impossible de filtrer
  ou versionner le corpus par langue en base. `import_corpus_ivr.py:190-197`.
- **Provenance pauvre** : `source` est une string plate (`corpus_ivr` / `auto_validated`),
  sans URL, auteur, date de validation, validateur natif, ni niveau de confiance humain.
- **Rollback de contenu impossible** : le seul rollback existant est le flip du
  feature-flag de *moteur* (`chroma` ↔ `pgvector`), pas un retour à une version antérieure
  du *contenu*.
- Le mot **« quarantaine » = 0 occurrence** dans toute la documentation du dépôt.

**Conclusion 3 (la plus grave) — La règle absolue de LinguaOps est DÉJÀ violée.**
Le feedback positif auto-injecte en production sans staging ni validation humaine :

```python
# wouri-api/app/routers/feedback.py:65-79 (relu directement)
if req.source in ("ivr_fallback", "fallback_generic") and req.reponse_bambara:
    from app.services.corpus_facade import ajouter_reponse_validee
    ok = ajouter_reponse_validee(
        intent=req.intent or "CONSEIL_PRODUCTION",
        cultures=req.cultures or ["*"],
        reponse_bambara=req.reponse_bambara,
        reponse_fr=req.reponse_fr or "",
        score_validation=0.80,
        tags=["feedback_positif", "auto_appris"],
    )
```

Un simple 👍 d'un utilisateur écrit **directement dans le store de production** lu par les
agriculteurs — sans quarantaine, sans validation linguistique, sans validation humaine.
C'est exactement le flux que LinguaOps doit interdire.

---

## 4. La « zone rouge » de production (interdite à l'écriture directe)

Ressources lues **en direct** par le chat / ASR / TTS / traduction. Un pipeline de
collecte ne doit **jamais** y écrire directement ; toute mise à jour passe par un build
validé.

**Fichiers JSON de dictionnaires**
- `wouri-api/dictionnaires/corpus_ivr.json` — réponses IVR aux agriculteurs (Tiers 1-2).
- `wouri-api/dictionnaires/nlu_concepts.json` — concepts + intents NLU (lu par le NLU **et** par l'ASR normalizer).
- `wouri-api/dictionnaires/bambara_francais.json` — dictionnaire Bamadaba (traduction + ancres DeepSeek).
- `wouri-api/dictionnaires/bambara_phrases.json` — phrases parallèles.
- `wouri-api/dictionnaires/asr_corrections.json` — corrections post-ASR.

**Base vectorielle**
- `wouri-api/data/chroma_ivr/` — ChromaDB persistant, collection `corpus_ivr`
  (reconstruite depuis `corpus_ivr.json` au démarrage si la version diverge).

**Table PostgreSQL** (lue seulement si `corpus_storage_mode` ≠ `chroma`)
- Table `corpus_entries` via `corpus_service.py` / façade `corpus_facade.py`.

**Modèles ML** (chargés en direct) — adapter MMS dioula, embedding MiniLM local, et les
modèles HF (NLLB, MMS-TTS, MMS-1b, Soloni), Piper FR/EN.

**Point de configuration déterminant** : `wouri-api/app/config.py:150`
`corpus_storage_mode` vaut **`"chroma"` par défaut** → en production standard, les
réponses aux agriculteurs sont servies par ChromaDB alimenté par `corpus_ivr.json`.

---

## 5. Le terrain de gouvernance est déjà bien préparé

Des **briques déjà décidées** et directement réutilisables par LinguaOps :

- **Template ADR strict** (`docs/adr/0000-template.md`) — Contexte → Questions → Options
  A/B/C → Décision → Conséquences+rollback. **Prochain numéro disponible : ADR-0016.**
  (L'index `docs/adr/README.md` est en retard : 0014 et 0015 n'y figurent pas encore.)
- **Isolation stricte des variantes Manding** (`dyu_CI` ≠ `dyu_ML` ≠ `bam_ML`), tagging
  `variant` obligatoire et **fail-fast** si absent — ADR-0004.
- **Pattern feature-flag + double-écriture + rollback** éprouvé par la migration
  pgvector — ADR-0008.
- **Validation locuteur natif comme gate de promotion** — ADR-0014 (≥ 50 entrées,
  score ≥ 95 %).
- **Staging déjà documenté** — `docs/staging-deployment.md`.

Contraintes qui **cadrent d'emblée** LinguaOps (`docs/constraints.md`, `docs/vision.md`) :
ADR obligatoire avant tout code structurant, **pas de hardcoding** (seuils/URLs en config),
qualité du corpus non négociable, **licences vérifiées par source**, **pas d'invention
linguistique** (validation multi-sources), **GDPR-like + hébergement EU/Afrique jamais US**,
schéma DB *language-first*.

---

## 6. Ce qu'est réellement LinguaOps

LinguaOps n'est **pas « un crawler »** et **pas « un ajout »**. C'est **combler le vide
central** entre trois choses qui existent séparément et ne se parlent pas :

```
  DÉCOUVERTE                SIGNAUX D'USAGE            CORPUS DE PRODUCTION
  bambara_validator.py      feedback / ASR / OOV       corpus_ivr.json + ChromaDB
  (scoreur sans aval)       (perdus aujourd'hui)       (monolithe sans cycle de vie)
        │                          │                            │
        └──────────────────────────┴────────────────────────────┘
                                   ▼
                        ┌─────────────────────┐
                        │   VIDE = LinguaOps   │
                        │  capture → quarantaine → validation → staging → versionnement → promotion → rollback
                        └─────────────────────┘
```

**Flux cible obligatoire (rappel de la mission)** :

```
Source externe
 → artefact brut
 → candidat linguistique
 → contrôles automatiques
 → validation humaine
 → staging
 → tests
 → release versionnée
 → activation contrôlée
```

**Principe central** : *automatiser la découverte, ne jamais automatiser la vérité
linguistique.* Aucune donnée récupérée sur Internet ou générée par IA ne doit être
publiée directement dans le corpus de production.

---

## 7. Les trois chantiers et leur ordre logique

### Chantier 1 — CAPTURE (P0 recommandé)
Sans matière première, rien à valider ; le reste tourne à vide.
- Table SQL feedback (avec la **question réelle de l'utilisateur** + réf. audio + score confiance).
- Câbler le `DioulaLMFilter` déjà écrit (OOV / perplexité) pour capturer les transcriptions à faible confiance.
- Logger les mots hors-vocabulaire (OOV) rencontrés en production.

### Chantier 2 — QUARANTAINE + CYCLE DE VIE DU CORPUS
La zone où la règle absolue est aujourd'hui violée.
- Statut par entrée (`active` / `candidate` / `quarantine` / `retired`).
- Provenance et licence structurées ; `langue` en colonne (dyu/bam).
- Historique / révisions ; promotion atomique ; rollback de contenu.
- **Corriger l'auto-injection** du feedback positif → passage par la quarantaine.

### Chantier 3 — PIPELINE DE VALIDATION
Rendre la découverte utile et gouvernée.
- Brancher `bambara_validator` en amont de la quarantaine (persistance + provenance).
- Gates : contrôles automatiques → validation linguistique → validation agronomique → validation humaine.
- Staging, tests de non-régression, versionnement, activation contrôlée.

---

## 8. Prochaine étape

Ce diagnostic est structurant → **il déclenche la règle ADR obligatoire**. La suite
logique est :

1. Rédiger **ADR-0016 « WOURI LinguaOps »** (ADR chapeau) sur la base de ce diagnostic —
   avec, potentiellement, des sous-ADRs par chantier.
2. Décliner les **issues d'implémentation** (voir `docs/linguaops/ISSUES_LINGUAOPS.md`).
3. **Attendre la validation explicite de Ruben** avant toute écriture de code
   (`constraints.md` §2.4).

---

## Annexe — Inventaire des fichiers clés

**Capture / feedback**
- `wouri-api/app/routers/feedback.py` — endpoints + écriture JSONL + auto-injection C3.
- `wouri-api/logs/feedback.jsonl` — 12 entrées réelles.
- `wouri-api/data/feedback_negatif.jsonl` — **absent, pas encore créé**.
- `wouri-api/tools/analyze_feedback.py`, `wouri-api/rapport_c5.py` — analyse offline manuelle.
- `whatsapp-server/lib/onboarding.js`, `lib/response_sender.js` — orchestration 👍/👎.
- `wouri-api/app/services/conversation_history.py` — historique in-memory (volatile).

**ASR / confiance / OOV**
- `wouri-api/app/services/asr_soloni_nemo.py` — NeMo, texte seul, score ignoré.
- `wouri-api/app/services/validation/lm_filter.py` — `DioulaLMFilter` **désactivé / non câblé**.
- `wouri-api/app/routers/asr.py` — `nlu_confidence` non persisté.

**Découverte**
- `wouri-api/tools/bambara_validator.py` — moteur de vote read-only.
- `wouri-api/tools/inject_phrases_ivr.py`, `fix_syntax_v19*.py` — écrivent le corpus prod.

**Corpus / schéma**
- `wouri-api/dictionnaires/corpus_ivr.json` — v2.3, 162 entrées (zone rouge).
- `wouri-api/scripts/import_corpus_ivr.py` — import `TRUNCATE`+`INSERT`.
- `wouri-api/alembic/versions/0001_create_corpus_schema.py` — schéma (4 tables, sans statut/langue/révision).
- `wouri-api/app/services/vdb_service.py`, `corpus_service.py`, `corpus_facade.py` — accès corpus.
- `wouri-api/app/config.py:150` — `corpus_storage_mode` (défaut `chroma`).

**Gouvernance**
- `wouri-api/docs/adr/` — 12 ADRs, prochain n° = 0016, template `0000-template.md`.
- `wouri-api/docs/constraints.md`, `docs/vision.md`, `docs/staging-deployment.md`.
