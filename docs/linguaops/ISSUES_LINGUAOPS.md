# Issues WOURI LinguaOps — backlog d'implémentation

> **Date** : 2026-07-27
> **Base factuelle** : `docs/linguaops/DIAGNOSTIC_LINGUAOPS_2026-07-27.md`
> **Statut** : Backlog de travail. **Aucune issue n'est à ouvrir ni à coder** avant
> validation explicite de Ruben et rédaction de l'**ADR-0016 « WOURI LinguaOps »**.
>
> Chaque issue est rédigée pour être copiée telle quelle dans GitHub. L'ordre reflète
> les dépendances : **L0 (ADR) → L1 (capture) → L2 (quarantaine) → L3 (validation)**.
>
> ⚠️ Rappel workflow (MEMORY.md) : avant toute mention d'un `#N`, lancer `gh pr list`.
> Les commandes git/GitHub (create/merge/close) sont exécutées par Ruben, pas par l'assistant.

---

## Vue d'ensemble

| ID | Titre | Chantier | Priorité | Bloque / dépend de |
|----|-------|----------|----------|--------------------|
| **L0-01** | ADR-0016 : architecture WOURI LinguaOps (ADR chapeau) | Gouvernance | **P0** | Bloque tout le reste |
| **L1-01** | Table SQL `feedback_events` + migration Alembic | Capture | P0 | dépend de L0-01 |
| **L1-02** | Capturer la question réelle de l'utilisateur avec le vote | Capture | P0 | dépend de L1-01 |
| **L1-03** | Capturer le feedback textuel/ambigu (ne plus le jeter) | Capture | P1 | dépend de L1-01 |
| **L1-04** | Exposer + persister le score de confiance ASR (NeMo) | Capture | P1 | dépend de L1-01 |
| **L1-05** | Câbler `DioulaLMFilter` (OOV/perplexité) en observation | Capture | P1 | dépend de L1-04 |
| **L1-06** | Journaliser les mots hors-vocabulaire (OOV) rencontrés | Capture | P2 | dépend de L1-05 |
| **L2-01** | Cycle de vie du corpus : colonne `status` par entrée | Quarantaine | **P0** | dépend de L0-01 |
| **L2-02** | Zone de quarantaine : table `corpus_candidates` | Quarantaine | P0 | dépend de L2-01 |
| **L2-03** | STOPPER l'auto-injection prod du feedback positif | Quarantaine | **P0** | dépend de L2-02 |
| **L2-04** | Provenance + licence + `langue` structurées | Quarantaine | P1 | dépend de L2-01 |
| **L2-05** | Historique / révisions du corpus (fin du TRUNCATE destructif) | Quarantaine | P1 | dépend de L2-01 |
| **L2-06** | Versionnement de corpus + rollback de contenu | Quarantaine | P2 | dépend de L2-05 |
| **L3-01** | Persister les découvertes de `bambara_validator` en candidats | Validation | P1 | dépend de L2-02 |
| **L3-02** | Gates de validation : auto → linguistique → agronomique → humaine | Validation | P1 | dépend de L2-02, L3-01 |
| **L3-03** | Console de validation humaine (file d'attente + décisions) | Validation | P2 | dépend de L3-02 |
| **L3-04** | Promotion staging → prod + tests de non-régression | Validation | P2 | dépend de L2-06, L3-02 |

---

# Chantier 0 — Gouvernance

## L0-01 — ADR-0016 : architecture WOURI LinguaOps (ADR chapeau)

**Type** : ADR / conception
**Priorité** : P0 — bloque tout le reste
**Dépend de** : rien

### Contexte
Le diagnostic `docs/linguaops/DIAGNOSTIC_LINGUAOPS_2026-07-27.md` établit qu'il n'existe
aujourd'hui **aucun pipeline formel** de collecte → validation → quarantaine → promotion
du corpus. LinguaOps est une brique structurante (nouveau sous-système, stockage,
intégration de sources externes) → la règle `constraints.md §2.3` impose un ADR **avant
tout code**. Prochain numéro disponible : **ADR-0016** (voir `docs/adr/README.md`).

### Objectif
Rédiger l'ADR chapeau qui fixe l'architecture cible de LinguaOps et le flux obligatoire :
`source → artefact brut → candidat → contrôles auto → validation humaine → staging →
tests → release versionnée → activation contrôlée`.

### Périmètre
- Copier `docs/adr/0000-template.md` → `docs/adr/0016-wouri-linguaops.md`.
- Options étudiées (A/B/C) : au minimum (A) pipeline intégré dans `wouri-api`,
  (B) service séparé, (C) statu quo outillé. Comparatif chiffré.
- Décision : périmètre des 3 chantiers, découpage en sous-ADRs éventuels (schéma
  quarantaine, gates de validation), et ce qui est P0 vs différé.
- Conséquences : migration, rollback, verrous futurs, impact GDPR-like.
- Réutilisation explicite des briques décidées : isolation `dyu_CI`/`dyu_ML`/`bam_ML`
  (ADR-0004), feature-flag + rollback (ADR-0008), gate locuteur natif (ADR-0014).

### Critères d'acceptation
- [ ] ADR-0016 respecte le format du template (toutes sections présentes).
- [ ] Le flux obligatoire de la mission est décrit explicitement.
- [ ] Le principe « ne jamais automatiser la vérité linguistique » est gravé.
- [ ] La zone rouge (§4 du diagnostic) est listée comme interdite à l'écriture directe.
- [ ] L'index `docs/adr/README.md` est mis à jour (et rattrape 0014, 0015, 0016).
- [ ] Validé explicitement par Ruben avant toute issue de code.

---

# Chantier 1 — CAPTURE (le socle : sans matière première, rien à valider)

## L1-01 — Table SQL `feedback_events` + migration Alembic

**Type** : feature / schéma
**Priorité** : P0
**Dépend de** : L0-01

### Contexte
Le feedback est aujourd'hui écrit en **JSONL fichier plat** (`app/routers/feedback.py:22-23`
→ `logs/feedback.jsonl`, `data/feedback_negatif.jsonl`). Aucune requêtabilité, aucune
intégrité, aucun lien FK vers `corpus_entries`. Le fichier négatif dédié **n'existe même
pas encore**. Aucune table feedback n'existe dans les 4 migrations Alembic actuelles.

### Objectif
Créer une table SQL `feedback_events` requêtable, avec migration Alembic, comme socle
unique de capture des signaux d'usage.

### Périmètre
- Nouvelle migration `alembic/versions/0004_create_feedback_events.py`.
- Colonnes minimales : `id`, `ts`, `user_hash` (anonymisé, cf. `core/pii_utils.py`),
  `vote` (`positif`/`negatif`/`ambigu`), `intent`, `cultures[]`, `source`,
  `langue` (dyu/bam/fr/en), `reponse_id` (FK nullable → `corpus_entries.id`),
  `reponse_bambara` (non tronquée), `question_utilisateur` (voir L1-02),
  `asr_confidence` (nullable, voir L1-04), `created_at`.
- Écrire dans la table **en plus** du JSONL dans un premier temps (double-écriture, pas
  de rupture), puis migrer `analyze_feedback.py` / `rapport_c5.py` vers SQL.

### Critères d'acceptation
- [ ] Migration `upgrade()` **et** `downgrade()` testées.
- [ ] Les 12 entrées historiques de `logs/feedback.jsonl` sont importées (script one-shot).
- [ ] `POST /api/feedback/{positif,negatif}` écrit en base sans casser le JSONL existant.
- [ ] Aucun `user_id` en clair en base (anonymisation via `anonymize_user_id`).
- [ ] Tests unitaires sur l'endpoint + la persistance.

---

## L1-02 — Capturer la question réelle de l'utilisateur avec le vote

**Type** : feature
**Priorité** : P0
**Dépend de** : L1-01

### Contexte
Le vote 👍/👎 est enregistré **sans la question de l'utilisateur** : seul un
`reponse_bambara` tronqué (120/200 car.) est loggé (`app/routers/feedback.py:53-61`).
Impossible de reconstituer la paire *(question → réponse → vote)*, qui est pourtant la
matière première la plus précieuse pour corriger le corpus.

### Objectif
Rattacher à chaque événement de feedback le texte (et si possible la référence audio) de
la question qui a produit la réponse notée.

### Périmètre
- Côté WhatsApp : ajouter la question (transcription ASR) au `pendingFeedback`
  (`whatsapp-server/lib/response_sender.js:250-258`).
- Côté API : étendre `FeedbackRequest` (`app/routers/feedback.py:26-32`) avec
  `question_texte` (+ `audio_ref` optionnel).
- Persister dans `feedback_events` (L1-01).
- Respecter GDPR-like : anonymisation, pas de PII dans la question stockée au-delà du
  nécessaire.

### Critères d'acceptation
- [ ] Un feedback en base contient la question associée.
- [ ] Aucune régression sur le flux 👍/👎 existant.
- [ ] Tests couvrant présence/absence de la question.

---

## L1-03 — Capturer le feedback textuel/ambigu (ne plus le jeter)

**Type** : feature
**Priorité** : P1
**Dépend de** : L1-01

### Contexte
Aujourd'hui, un message qui n'est ni 👍 ni 👎 pendant l'attente de feedback est
**purement jeté** : on redemande « 👍 wala 👎 » puis retour à COMPLETE
(`whatsapp-server/lib/onboarding.js:294-306`). Or une correction textuelle spontanée d'un
utilisateur (« non, on dit plutôt X ») est un signal linguistique de grande valeur.

### Objectif
Capturer le feedback textuel/ambigu comme signal (`vote="ambigu"`) au lieu de le perdre.

### Périmètre
- `whatsapp-server/lib/onboarding.js` : router le texte non-👍/👎 vers un enregistrement
  `ambigu` avant de redemander (sans dégrader l'UX).
- API : accepter `vote="ambigu"` avec le contenu textuel.
- Ces signaux alimentent la file de validation humaine (L3-03), jamais le corpus direct.

### Critères d'acceptation
- [ ] Un texte libre pendant l'attente feedback produit un `feedback_events` `ambigu`.
- [ ] L'utilisateur n'est pas bloqué (l'UX reste fluide).
- [ ] Tests sur le branchement 👍 / 👎 / texte libre.

---

## L1-04 — Exposer + persister le score de confiance ASR (NeMo)

**Type** : feature
**Priorité** : P1
**Dépend de** : L1-01

### Contexte
L'ASR bambara principal (NeMo/Soloni) retourne **uniquement `result.text`**
(`app/services/asr_soloni_nemo.py:105-107`) — le score de confiance des hypothèses est
ignoré. Aucun seuil, aucun log de faible confiance. Impossible de cibler les
transcriptions douteuses, qui sont pourtant un signal explicite de la vision LinguaOps.

### Objectif
Exposer le score de confiance de NeMo et le persister avec chaque interaction/feedback.

### Périmètre
- Modifier `transcribe_wav()` pour retourner (texte, score) sans casser les appelants.
- Propager le score jusqu'au routeur ASR (`app/routers/asr.py`) et jusqu'à
  `feedback_events.asr_confidence` (L1-01).
- Seuil de « faible confiance » **en config**, pas en dur (`constraints.md §1.2`).

### Critères d'acceptation
- [ ] Le score NeMo est disponible en sortie de transcription.
- [ ] Il est persisté avec l'interaction / le feedback.
- [ ] Aucune régression sur les appelants existants de `transcribe_wav`.
- [ ] Seuil configurable, testé.

---

## L1-05 — Câbler `DioulaLMFilter` (OOV/perplexité) en mode observation

**Type** : feature
**Priorité** : P1
**Dépend de** : L1-04

### Contexte
`app/services/validation/lm_filter.py` implémente déjà un `DioulaLMFilter` calculant
`ppl_norm`, `oov_ratio`, un `verdict ∈ {HIGH, MEDIUM, REJECT}`. **Mais il est désactivé
par défaut et n'est importé par aucun code de production** (`lm_filter.py:18-24`) ; il
requiert `ENABLE_LM_RESCORING=True` + un modèle KenLM absent, et son lexique par défaut
est vide (`oov_ratio` toujours 0).

### Objectif
Brancher le filtre **en observation** (shadow mode) : calculer et logger le verdict/OOV
sans influencer la réponse servie à l'utilisateur.

### Périmètre
- Fournir/charger un lexique dioula non vide (depuis les sources déjà présentes).
- Appeler le filtre après ASR, en mode observation uniquement (aucune décision de réponse).
- Persister `verdict` + `oov_ratio` avec l'interaction.
- **Ne pas** activer de rejet en prod à ce stade (ce serait un changement de comportement
  → ADR dédié).

### Critères d'acceptation
- [ ] Le filtre s'exécute sur le trafic réel sans changer les réponses.
- [ ] `verdict`/`oov_ratio` sont mesurés et persistés.
- [ ] Le lexique n'est pas vide (OOV réellement calculé).
- [ ] Documenté comme observation, pas comme gate.

---

## L1-06 — Journaliser les mots hors-vocabulaire (OOV) rencontrés

**Type** : feature
**Priorité** : P2
**Dépend de** : L1-05

### Contexte
Aucun mot hors-vocabulaire rencontré en production n'est capturé. Les corrections ASR
(`dictionnaires/asr_corrections.json`) sont **statiques**, jamais alimentées par les OOV
réels. C'est le signal « mots inconnus du système » de la vision, aujourd'hui inexistant.

### Objectif
Journaliser les tokens OOV détectés par le `DioulaLMFilter` (L1-05) pour en faire des
candidats de découverte.

### Périmètre
- À partir du `oov_ratio`/lexique de L1-05, extraire les tokens OOV.
- Les agréger (fréquence, contexte, langue) dans une table/vue dédiée.
- Ces OOV fréquents deviennent des entrées de la file de découverte (→ L3-01/L3-02),
  jamais du corpus direct.

### Critères d'acceptation
- [ ] Les OOV réels sont journalisés avec fréquence et contexte.
- [ ] Aucune écriture dans la zone rouge.
- [ ] Un rapport listant les OOV les plus fréquents est produisible.

---

# Chantier 2 — QUARANTAINE + CYCLE DE VIE DU CORPUS

## L2-01 — Cycle de vie du corpus : colonne `status` par entrée

**Type** : feature / schéma
**Priorité** : P0
**Dépend de** : L0-01

### Contexte
`corpus_entries` n'a **aucun statut de cycle de vie** — toute entrée est immédiatement
live (`alembic/versions/0001_create_corpus_schema.py`). Le mot « quarantaine » = 0
occurrence dans la doc. Sans statut, impossible de séparer une donnée validée d'un candidat.

### Objectif
Introduire un statut de cycle de vie par entrée : `active` / `candidate` / `quarantine`
/ `retired`.

### Périmètre
- Migration ajoutant `status` (enum/text + CHECK) à `corpus_entries`, défaut `active`
  pour l'existant.
- Les services de lecture (`vdb_service.py`, `corpus_service.py`) ne servent que
  `status='active'` aux agriculteurs.
- Miroir du statut dans les métadonnées ChromaDB (mode `chroma` par défaut).

### Critères d'acceptation
- [ ] Migration `upgrade`/`downgrade` testée ; entrées existantes = `active`.
- [ ] Le chat ne sert jamais une entrée non-`active` (test).
- [ ] Cohérence Chroma ↔ pgvector du statut vérifiée.

---

## L2-02 — Zone de quarantaine : table `corpus_candidates`

**Type** : feature / schéma
**Priorité** : P0
**Dépend de** : L2-01

### Contexte
Il n'existe **aucune zone de quarantaine** où une donnée entrante attend d'être validée.
Le flux obligatoire de la mission (`… → candidat → contrôles → validation → staging …`)
n'a pas de support de stockage.

### Objectif
Créer la table `corpus_candidates` — la zone d'attente unique de toute nouvelle donnée,
**strictement séparée** de la zone rouge de production.

### Périmètre
- Migration `corpus_candidates` : `id`, `intent`, `cultures[]`, `reponse_bambara`,
  `reponse_fr`, `langue` (dyu/bam), `provenance` (structurée), `licence`, `score_auto`,
  `verdict_linguistique`, `verdict_agronomique`, `verdict_humain`, `status_candidat`
  (`recu`/`en_controle`/`en_validation`/`accepte`/`rejete`), `created_at`.
- Aucun service de production ne lit cette table.
- Point d'entrée d'écriture unique (les sources y déposent, rien d'autre).

### Critères d'acceptation
- [ ] Table créée, isolée de la zone rouge (aucun import côté chat/ASR/TTS).
- [ ] Un candidat peut transiter par tous les statuts.
- [ ] Migration testée.

---

## L2-03 — STOPPER l'auto-injection prod du feedback positif

**Type** : correctif (dette critique) / sécurité corpus
**Priorité** : P0 — viole la règle absolue de LinguaOps
**Dépend de** : L2-02

### Contexte
**Le point le plus grave du diagnostic.** Un simple 👍 sur une réponse `ivr_fallback` /
`fallback_generic` écrit **directement dans le store de production** via
`ajouter_reponse_validee(score=0.80, tags=["auto_appris"])`
(`app/routers/feedback.py:65-79`, relu directement). Aucune quarantaine, aucune
validation linguistique, aucune validation humaine. C'est exactement le flux que
LinguaOps doit interdire.

### Objectif
Rediriger cette écriture vers la **quarantaine** (`corpus_candidates`) au lieu de la
production, sans perdre le signal positif.

### Périmètre
- Remplacer l'appel `ajouter_reponse_validee(...)` de `feedback_positif` par une insertion
  dans `corpus_candidates` (statut `recu`, provenance `feedback_positif`).
- Conserver le log JSONL/SQL du vote (aucune perte de signal).
- Documenter le changement de comportement comme **dette corrigée** (le corpus cesse de
  s'auto-modifier en prod).

### Critères d'acceptation
- [ ] Un 👍 `ivr_fallback` n'écrit **plus** dans le store de production (test explicite).
- [ ] Le signal atterrit dans `corpus_candidates`.
- [ ] Non-régression du reste du flux feedback.
- [ ] Mention explicite dans l'ADR-0016 / CHANGELOG.

---

## L2-04 — Provenance + licence + `langue` structurées

**Type** : feature / schéma
**Priorité** : P1
**Dépend de** : L2-01

### Contexte
`source` sur `corpus_entries` est une **string plate** (`corpus_ivr` / `auto_validated`),
sans URL, auteur, date, validateur, ni niveau de confiance. Pire : le champ `langue`
(dyu/bam) présent sur `phrases_attestees` dans le JSON est **perdu à l'import SQL**
(`import_corpus_ivr.py:190-197`) — impossible de filtrer/versionner par langue.

### Objectif
Structurer la provenance, la licence et la langue, conformément à la doctrine
d'isolation `dyu_CI` ≠ `dyu_ML` ≠ `bam_ML` (ADR-0004) et *language-first* (vision.md).

### Périmètre
- Ajouter à `corpus_entries` (et `corpus_candidates`) : `langue`/`variant` (fail-fast si
  absent, cf. ADR-0004), `licence`, et une provenance structurée (source, URL, auteur,
  date_validation, validateur, confiance_humaine vs auto).
- Corriger l'import pour **ne plus perdre** la langue des `phrases_attestees`.

### Critères d'acceptation
- [ ] `langue`/`variant` obligatoire à l'insertion (fail-fast testé).
- [ ] La langue des phrases attestées survit à l'import SQL.
- [ ] Provenance et licence interrogeables.

---

## L2-05 — Historique / révisions du corpus (fin du TRUNCATE destructif)

**Type** : feature / schéma
**Priorité** : P1
**Dépend de** : L2-01

### Contexte
L'import fait `TRUNCATE … RESTART IDENTITY CASCADE` (`import_corpus_ivr.py:114-124`) :
**tout l'historique est détruit** à chaque import. Aucune table de révisions. Impossible
de savoir qui a changé quoi, quand, ni de revenir en arrière au niveau contenu.

### Objectif
Conserver l'historique des entrées et remplacer le remplacement destructif par un upsert
traçable.

### Périmètre
- Table `corpus_entry_revisions` (audit : entry_id, version, diff, auteur, date, action).
- Remplacer le `TRUNCATE`+`INSERT` par un upsert idempotent qui archive l'ancienne
  version au lieu de l'effacer.
- Soft-delete (`status='retired'`) au lieu de suppression physique.

### Critères d'acceptation
- [ ] Un ré-import ne détruit plus l'historique.
- [ ] Chaque modification d'entrée crée une révision.
- [ ] Tests d'idempotence et de conservation d'historique.

---

## L2-06 — Versionnement de corpus + rollback de contenu

**Type** : feature / schéma
**Priorité** : P2
**Dépend de** : L2-05

### Contexte
La « version » du corpus est une **string scalaire globale** dans `corpus_metadata` — pas
un registre. Le seul rollback existant est le flip du feature-flag de *moteur*
(`chroma` ↔ `pgvector`), **pas** un retour à une version antérieure du *contenu*.

### Objectif
Introduire un vrai registre de versions de corpus et la capacité de rollback de contenu,
sur le modèle feature-flag + rollback d'ADR-0008.

### Périmètre
- Table `corpus_versions` (version, date, hash, statut publié/candidat, pointeur
  `active_version`).
- Mécanisme de promotion atomique (swap de version active) et de rollback vers une
  version antérieure.
- Réutiliser le pattern rollback documenté (ADR-0008, `staging-deployment.md`).

### Critères d'acceptation
- [ ] On peut lister les versions et connaître l'active.
- [ ] Rollback de contenu vers une version antérieure testé.
- [ ] Aucune interruption de service pendant un swap.

---

# Chantier 3 — PIPELINE DE VALIDATION

## L3-01 — Persister les découvertes de `bambara_validator` en candidats

**Type** : feature
**Priorité** : P1
**Dépend de** : L2-02

### Contexte
`tools/bambara_validator.py` est un moteur de vote **read-only** : il retourne un dict en
mémoire, **n'écrit nulle part**, ne garde ni provenance ni licence ni variante en sortie
(les variantes sont fusionnées dans le pool de votes). Ses découvertes sont perdues, et
l'écriture du corpus se fait ailleurs (`inject_phrases_ivr.py`) sans lien traçable.

### Objectif
Brancher la sortie du validator sur la quarantaine : chaque découverte devient un
candidat tracé (score, sources votantes, licence, variante) dans `corpus_candidates`.

### Périmètre
- Ajouter un mode « émission de candidats » au validator (sans casser le mode read-only).
- Conserver et persister : `score`, liste des sources votantes (déjà calculée en mémoire),
  licence par source, et variante `dyu`/`bam`.
- Écriture **uniquement** dans `corpus_candidates`, jamais dans la zone rouge.

### Critères d'acceptation
- [ ] Une découverte produit un candidat tracé (provenance + licence + variante).
- [ ] Le mode read-only historique reste intact.
- [ ] Aucune écriture dans la zone rouge.

---

## L3-02 — Gates de validation : auto → linguistique → agronomique → humaine

**Type** : feature
**Priorité** : P1
**Dépend de** : L2-02, L3-01

### Contexte
Aucun enchaînement de contrôles n'existe entre un candidat et sa promotion. La vision
impose des contrôles automatiques, une validation linguistique, et une validation
agronomique pour les contenus agricoles sensibles, puis une validation humaine.
`valider_terme_existant()` ne renvoie qu'une chaîne sans workflow.

### Objectif
Implémenter la chaîne de gates qui fait avancer un candidat dans `corpus_candidates`.

### Périmètre
- **Gate auto** : licence présente, langue/variante taguée (fail-fast), score minimal,
  pas de doublon prod, règles grammaticales dioula (`data/GRAMMAIRE_DIOULA_REGLES.md`).
- **Gate linguistique** : cohérence dioula CI (pas de pollution bam ML).
- **Gate agronomique** : pour les contenus agricoles sensibles.
- **Gate humaine** : décision finale d'un locuteur natif (cf. ADR-0014).
- Chaque gate met à jour `verdict_*` et `status_candidat` ; aucun candidat ne saute une gate.

### Critères d'acceptation
- [ ] Un candidat ne peut être promu sans avoir passé toutes les gates applicables.
- [ ] Les seuils sont en config, pas en dur.
- [ ] Tests couvrant acceptation et rejet à chaque gate.

---

## L3-03 — Console de validation humaine (file d'attente + décisions)

**Type** : feature
**Priorité** : P2
**Dépend de** : L3-02

### Contexte
La validation humaine existe seulement figée à la main dans `agri_dict.json` (champ
`notes`), sans aucune file d'attente ni statut persisté. Le gate locuteur natif d'ADR-0014
est un prérequis bloquant non outillé.

### Objectif
Fournir à un valideur humain (locuteur natif dioula CI) une file d'attente des candidats
en attente et un moyen de décider (accepter / rejeter / corriger) de façon tracée.

### Périmètre
- Endpoints (ou interface minimale) listant les candidats `en_validation`.
- Actions accepter / rejeter / corriger, avec identité du valideur et horodatage.
- Décision persistée dans `corpus_candidates` (+ révision si correction).
- Alimenté aussi par les feedbacks `ambigu` (L1-03) et OOV fréquents (L1-06).

### Critères d'acceptation
- [ ] Un valideur voit la file et peut décider.
- [ ] Chaque décision est tracée (qui, quand, quoi).
- [ ] Un rejet n'atteint jamais la production.

---

## L3-04 — Promotion staging → prod + tests de non-régression

**Type** : feature
**Priorité** : P2
**Dépend de** : L2-06, L3-02

### Contexte
Aujourd'hui l'import = remplacement direct de la prod. Il n'existe pas de staging avec
tests avant activation, ni de garde-fou anti-régression (le principe existe pour l'ASR —
rollback si régression > 5 % WER, ADR-0004 — mais pas pour le corpus). `staging-deployment.md`
documente un staging non encore exploité pour le corpus.

### Objectif
Câbler l'étape finale du flux : `staging → tests → release versionnée → activation
contrôlée`, avec rollback si régression.

### Périmètre
- Promotion d'un candidat validé vers une version de staging (L2-06).
- Batterie de tests de non-régression (le chat répond toujours correctement aux intents
  connus) avant activation.
- Activation contrôlée (swap de version active) + rollback automatique si régression.

### Critères d'acceptation
- [ ] Aucun contenu n'atteint la prod sans passer par staging + tests.
- [ ] Une régression détectée déclenche un rollback.
- [ ] Le flux complet de la mission est démontrable de bout en bout.

---

## Note de séquencement

Le **P0 réel** est le triplet : **L0-01** (ADR) → **L2-01/L2-02/L2-03** (quarantaine +
arrêt de l'auto-injection) → **L1-01** (capture). Tant que l'auto-injection (L2-03) n'est
pas corrigée, le corpus de production continue de se modifier tout seul sans validation —
c'est la dette la plus urgente. La capture (L1) et la validation (L3) se construisent
ensuite sur ce socle assaini.
