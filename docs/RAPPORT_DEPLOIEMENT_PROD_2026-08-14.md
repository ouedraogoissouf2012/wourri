# Rapport de déploiement production — Wourri

**Projet** : Wourri — bot WhatsApp agricole bambara/dioula (Côte d'Ivoire / Mali)
**Date du déploiement** : 2026-08-14
**Environnement** : Production (premier déploiement effectif)
**Cible** : VPS Contabo `vmi3499821` — `serveur.africandigitconsulting.com`
**Plateforme d'orchestration** : Dokploy v0.29.14 (Docker Swarm + Traefik)
**Décision d'architecture** : [ADR-0024](adr/0024-deploiement-wourri-dokploy.md)
**Statut** : ✅ **Opérationnel** — déploiement **finalisé** et validé de bout en bout
**Dernière mise à jour** : 2026-08-14 (torch-CPU déployé, taille d'image mesurée, alerting vérifié)

---

## 1. Résumé exécutif

Le bot agricole Wourri a été déployé et mis en service en production sur un VPS
Contabo administré par la plateforme **Dokploy**. Les trois composants applicatifs
(base vectorielle PostgreSQL/pgvector, API FastAPI + modèles ML, passerelle
WhatsApp Baileys) sont **en ligne, sains, et communiquent entre eux**.

Le parcours utilisateur complet a été **validé avec preuve** : un message vocal
dioula est transcrit (ASR), la question est comprise (NLU), une réponse est
produite — depuis le **corpus dioula validé** lorsqu'elle y figure, sinon via le
LLM DeepSeek + traduction NLLB — puis vocalisée en **audio dioula** (TTS
mms-tts-dyu) et renvoyée sur WhatsApp.

Le déploiement a nécessité la résolution de **six incidents** (détaillés §6),
dont un défaut de packaging bloquant la recherche corpus, corrigé et rendu
durable par une Pull Request. Quatre correctifs ont été livrés et mergés
(§7). Une stratégie de sauvegarde quotidienne a été mise en place.

---

## 2. Contexte et décision d'architecture

Le runbook historique du projet ([docs/deployment.md](deployment.md)) décrivait
un déploiement sur **VM Scaleway vierge** avec un montage manuel
`docker compose` + nginx + certbot + systemd.

La **cible réelle** est différente : un VPS Contabo hébergeant déjà une
plateforme **Dokploy** (PaaS auto-hébergée), avec **Traefik** en reverse proxy,
**Docker Swarm** comme orchestrateur, et **Portainer**. Reproduire à la main le
montage du runbook serait entré en conflit avec cette infrastructure existante.

**Décision retenue** (ADR-0024, Option A), validée par le porteur du projet :

| Axe | Choix |
|---|---|
| Plateforme | Déploiement **via Dokploy** (natif à l'infra existante) |
| Modélisation | **3 services Dokploy natifs** (pas de restructuration du repo) |
| Exposition | **Interne uniquement** (Baileys est sortant ; QR via tunnel SSH) |
| Images | **Build sur le serveur** depuis Git (aucune dépendance CI/registry) |

---

## 3. Serveur cible

| Ressource | Valeur |
|---|---|
| Modèle | VPS Contabo `vmi3499821` |
| Accès | `serveur.africandigitconsulting.com` (IPv4 `169.58.156.206` + IPv6 `2a02:c207:…`) |
| OS | Ubuntu 24.04.4 LTS (kernel 6.8) |
| CPU | 8 vCPU AMD EPYC |
| RAM | 23 Go (+ 4 Go swap) |
| Disque | 290 Go |
| Docker | 29.7.2 + Compose v5.4 |
| Utilisateur de déploiement | `marcel` (membre du groupe `docker`) |

**Infrastructure préexistante (préservée)** : Dokploy, Traefik (ports 80/443 +
SSL Let's Encrypt), Portainer, Docker Swarm (`dokploy-network`).

---

## 4. Architecture déployée

Projet Dokploy `wourri` — 3 services sur le réseau overlay `dokploy-network` :

```
                 WhatsApp (Meta)
                       ▲  │  (WebSocket sortant, Baileys)
                       │  ▼
        ┌──────────────────────────────┐
        │  whatsapp-server (Node/Baileys)│  interne :3001
        │  service: wourri-whatsappserver │
        └───────────────┬────────────────┘
                         │ HTTP  X-API-Key
                         ▼
        ┌──────────────────────────────┐
        │  wouri-api (FastAPI + ML)      │  interne :8000
        │  service: wourri-wouriapi      │  uvicorn 2 workers
        │  ASR · NLU · IVR · DeepSeek·TTS │
        └───────────────┬────────────────┘
                         │ postgresql+psycopg
                         ▼
        ┌──────────────────────────────┐
        │  PostgreSQL 16 + pgvector      │  interne :5432
        │  service: wourri-postgres-rne1bw│  extension `vector` 0.8.6
        └────────────────────────────────┘
```

| Service | Image / Build | Rôle | Réseau |
|---|---|---|---|
| `wourri-postgres-rne1bw` | `pgvector/pgvector:pg16` | BDD + corpus vectoriel IVR | interne |
| `wourri-wouriapi-4phcqw` | build branche `APIPy` / `Dockerfile.prod` | API métier + modèles ML | interne :8000 |
| `wourri-whatsappserver-wtpodc` | build branche `whatsappServeur` / `Dockerfile.prod` | Passerelle WhatsApp | interne :3001 |

**Volumes persistants** : `wourri_hf_cache` (modèles ML), `wourri_audio_output`,
`wourri_api_logs`, `wourri_wa_auth` (**session WhatsApp — critique**),
`wourri_wa_audio_cache`, `wourri_wa_data`, `wourri_wa_logs`, et le volume de
données PostgreSQL.

---

## 5. Déroulé du déploiement

### Phase 0 — Accès distant sécurisé
- Génération d'une **clé de déploiement dédiée sans passphrase**
  (`~/.ssh/wourri_deploy_ed25519`), autorisée sur le compte `marcel`. La clé
  personnelle (protégée par passphrase) est inutilisable en automatisation.
- Ajout de `marcel` au groupe `docker` (pilotage des conteneurs sans `sudo`).

### Phase 1 — Base de données
- Création du service PostgreSQL Dokploy avec l'image **`pgvector/pgvector:pg16`**,
  base `wourri_prod`, utilisateur `wourri`, mot de passe fort généré.
- Activation de l'extension vectorielle : `CREATE EXTENSION IF NOT EXISTS vector;`
  (vérifiée : `vector` **0.8.6**).

### Phase 2 — API `wouri-api`
- Application Dokploy depuis Git (branche `APIPy`), **Build Type Dockerfile**
  (`Dockerfile.prod`), build multi-étages avec préchargement des modèles ML
  (mms-tts-bam, mms-tts-dyu, NLLB-200, embedding multilingue).
- Variables d'environnement : `POSTGRES_URL`, `ENV=production`, `API_SECRET_KEY`,
  `DEEPSEEK_API_KEY`, `DEEPSEEK_BASE_URL`, `PII_SALT`, `LOG_LEVEL`, caches HF.
- Volumes persistants montés (`hf_cache`, `audio_output`, `logs`).
- **Migrations Alembic** appliquées (schéma `0004`) : `corpus_entries`,
  `corpus_phrases_attestees`, `corpus_metadata`, `corpus_divergences`,
  `admin_request_metrics`.
- **Import du corpus IVR** : **197 entrées** + 157 phrases attestées + embeddings
  (dim 384).

### Phase 3 — Serveur WhatsApp `whatsapp-server`
- Application Dokploy depuis Git (branche `whatsappServeur`), Build Type
  Dockerfile, env (`WOURI_API_URL` pointant le service API interne,
  `WOURI_API_KEY` identique à `API_SECRET_KEY`), volumes persistants.

### Phase 4 — Liaison WhatsApp
- Scan du QR code (affiché dans les logs du conteneur) → **compte lié**, statut
  `/health` = `ok`, `connected: true`.

### Phase 5 — Vérifications
- Voir §10.

---

## 6. Incidents rencontrés et résolutions

| # | Incident | Cause racine | Résolution |
|---|---|---|---|
| 1 | Build API en échec (« No start command ») | Build Type resté sur **Nixpacks** au lieu de Dockerfile | Basculer le Build Type sur **Dockerfile** |
| 2 | Migrations Alembic : « permission denied » | `run_migrations.sh` sans bit exécutable dans l'image | Invoquer via `bash /app/scripts/run_migrations.sh` |
| 3 | Chat `/api/chat/` → **HTTP 500** | `DEEPSEEK_API_KEY` absente de l'environnement | Ajout des variables DeepSeek + `PII_SALT`, redeploy |
| 4 | **Réponses dioula hors corpus** (tout tombait sur DeepSeek/NLLB) | Le modèle d'embedding local (`modeles_manuels/…`) exigé par `corpus_service.py` **n'était pas dans l'image** → recherche corpus en échec silencieux | Fix immédiat (matérialisation du modèle) + fix durable **PR #374** (build du modèle dans l'image) |
| 5 | Voix française TTS en échec (500) | Le TTS FR utilise **Piper**, absent du conteneur (le paquet et le modèle n'étaient pas embarqués ; `edge-tts` en dépendance était morte) | **PR #376** : embarquer Piper + modèle `fr_FR-tom-medium`, retirer `edge-tts` |
| 6 | Image `wouri-api` de **~19-20 Go** | `torch` non-pinné tirait toute la pile CUDA nvidia (~11 Go), inutile sur CPU | **PR #377** : installer `torch` CPU-only (mesuré : 754 Mo) |

> Note de méthode : l'incident #5 avait d'abord été mal diagnostiqué (hypothèse
> « edge-tts obsolète »). La lecture du code réel (`tts_french.py`) et de l'audit
> interne `docs/AUDIT_DIOULA_2026-08.md` a corrigé le diagnostic vers Piper.

---

## 7. Correctifs livrés (Pull Requests)

Toutes ciblent la branche `APIPy`, CI verte, mergées.

| PR | Titre | Effet |
|---|---|---|
| **#374** | `fix(docker)` : modèle d'embedding corpus dans l'image | Rend la **recherche corpus** fonctionnelle et **durable** (dioula validé) |
| **#375** | `docs(adr)` : ADR-0024 déploiement Dokploy | Grave la décision d'architecture |
| **#376** | `fix(tts)` : Piper FR dans l'image + retrait `edge-tts` | Active la **voix française** |
| **#377** | `perf(docker)` : torch CPU-only | Pile CUDA nvidia retirée. Image **~20 Go → 14 Go** (mesuré ; reste = modèles ML préchargés) |

---

## 8. Sécurité et secrets

- **Accès SSH** : clé de déploiement dédiée, sans passphrase, révocable
  indépendamment. La passphrase de l'admin n'a jamais été partagée.
- **Secrets applicatifs** générés à la volée (`API_SECRET_KEY` / `WOURI_API_KEY`
  partagée, `POSTGRES_PASSWORD`) et **à conserver dans un gestionnaire de mots
  de passe** (irrécupérables autrement). `DEEPSEEK_API_KEY` et `PII_SALT`
  proviennent de la configuration existante.
- **Exposition minimale** : aucun port applicatif public ; surface d'attaque
  réduite (Baileys est sortant, l'API est interne).
- **Souveraineté / conformité** : le VPS est en UE (Contabo). Les données
  (numéros WhatsApp, questions agricoles) résident hors Côte d'Ivoire — point à
  tracer pour la conformité **ARTCI** (non bloquant pour un premier déploiement).

---

## 9. Sauvegardes et durabilité

- **Sauvegarde quotidienne** (cron `marcel`, 02h15 UTC) via
  `~/wourri-backup.sh` : dump PostgreSQL gzippé + archive du volume
  **`wourri_wa_auth`** (session WhatsApp) + volume `wourri_wa_data`. Rétention
  30 jours. **Testée** (dump vérifié).
- Le mot de passe PostgreSQL est lu depuis l'environnement du conteneur (jamais
  écrit en clair dans le script).
- **À faire (recommandé)** : copie **hors-serveur** des backups (S3/Object
  Storage) et **test de restauration** documenté.

---

## 10. Vérifications end-to-end (avec preuves)

| Vérification | Résultat |
|---|---|
| `/health` des 3 services | `ok` / healthy |
| TTS dioula (`/api/tts/dioula`) | HTTP 200 → `dyu_*.ogg` (voix `mms-tts-dyu`) |
| Extension pgvector | `vector` 0.8.6 |
| Corpus IVR | 197 entrées, recherche `source=ivr_exact` (dioula validé du corpus) |
| Cascade hors corpus (DeepSeek) | Réponse agricole FR + traduction dioula + audio |
| WhatsApp | Connecté, onboarding fonctionnel |
| Parcours réel | Vocal dioula → réponse audio dioula ✅ |
| Image finale wouri-api | `torch 2.13.0+cpu`, **~14 Go**, `healthy` |
| Voix française (Piper) | binaire `piper` + modèle `fr_FR-tom-medium` présents |

Exemple de réponse servie **depuis le corpus** (après correctif #374) :

> `source: ivr_exact` — « Ni sanji tɛ, malo sɛnɛ ka ɲi ji bɛ yɔrɔ. Aw ye malo
> sɛnɛ bas-fond la… » (vocabulaire validé : `malo`, impératif pluriel `Aw ye`,
> ordre SOV).

---

## 11. État final et dette résiduelle

**En service — déploiement finalisé** :
- 3 services live et **sains** (`healthy`).
- Corpus dioula **durable** (modèle d'embedding baké dans l'image, vérifié).
- **Piper (voix FR)** actif (binaire `piper` + modèle `fr_FR-tom-medium` présents).
- **torch CPU** déployé (`torch 2.13.0+cpu`) → pile CUDA nvidia retirée,
  **image ~20 Go → 14 Go**.
- Sauvegardes quotidiennes actives (cron testé).

> **Note de mesure (honnêteté)** : la taille finale de l'image est **14 Go**, et
> non les ~5 Go initialement estimés. La pile CUDA a bien été retirée (torch CPU
> = 754 Mo), mais le poids restant vient des **modèles ML préchargés** dans
> l'image (NLLB-200 ~2,5 Go, embeddings, TTS mms). Un slimming supplémentaire
> est possible (lazy-load de NLLB) mais constitue un chantier distinct.

**Dette résiduelle tracée** :
- **Robustesse cascade** : si DeepSeek est indisponible, l'API renvoie une 500
  au lieu d'un message d'indisponibilité gracieux (le serveur WhatsApp masque
  déjà cet échec côté utilisateur via un audio d'excuse). *Reporté (choix
  projet).*
- **`/health` `tts_french` codé en dur** (audit interne C8) — non traité ici.
- **Backups hors-site** (S3/Object Storage) + test de restauration.
- **Alerting** : **vérifié = aucun** au 2026-08-14 (notifications Dokploy : 0 ;
  aucun cron de ping ; aucune variable `HEALTHCHECKS_*`). Le healthcheck Docker
  redémarre bien un conteneur unhealthy, mais **n'alerte personne**. *Plan
  retenu* : notifications **email Dokploy** (SMTP Gmail, à configurer —
  couvre échecs de build, seuils serveur, backups). *Complément recommandé*
  pour la disponibilité runtime : moniteur externe (healthchecks.io / Uptime
  Kuma) car Dokploy n'émet pas d'événement « service devenu unhealthy ».
- **Secrets** (`API_SECRET_KEY`/`WOURI_API_KEY`, `POSTGRES_PASSWORD`) à
  **archiver hors-serveur** dans un gestionnaire de mots de passe — irrécupérables
  sinon.

---

## 12. Runbook opérationnel (commandes clés)

> Accès : `ssh -i ~/.ssh/wourri_deploy_ed25519 marcel@serveur.africandigitconsulting.com`
> (`marcel` est dans le groupe `docker`).

```bash
# État des services
docker service ls | grep wourri
docker ps --format '{{.Names}} | {{.Status}}' | grep wourri

# Logs applicatifs
docker logs -f $(docker ps -q -f name=wourri-wouriapi)
docker logs -f $(docker ps -q -f name=wourri-whatsappserver)

# Santé
docker exec $(docker ps -q -f name=wourri-wouriapi) curl -s localhost:8000/health
docker exec $(docker ps -q -f name=wourri-whatsappserver) curl -s localhost:3001/health

# Migrations (après changement de schéma)
docker exec $(docker ps -q -f name=wourri-wouriapi) bash /app/scripts/run_migrations.sh

# Réimport du corpus IVR (après modification du JSON)
docker exec $(docker ps -q -f name=wourri-wouriapi) python /app/scripts/import_corpus_ivr.py

# Re-scan du QR WhatsApp (si session perdue)
docker logs -f $(docker ps -q -f name=wourri-whatsappserver)   # scanner le QR ASCII

# Sauvegarde manuelle
~/wourri-backup.sh && ls -lh ~/wourri-backups/

# Redéploiement : via l'interface Dokploy (bouton Deploy de l'application),
# ou automatiquement au merge sur APIPy / whatsappServeur si l'auto-deploy est actif.
```

---

## 13. Références

- [ADR-0024](adr/0024-deploiement-wourri-dokploy.md) — décision d'architecture du déploiement
- [docs/deployment.md](deployment.md) — runbook Scaleway historique (partiellement réutilisé)
- [docs/AUDIT_DIOULA_2026-08.md](AUDIT_DIOULA_2026-08.md) — audit qualité (TTS FR, /health)
- Pull Requests : **#374** (corpus), **#375** (ADR), **#376** (Piper), **#377** (torch)
- ADR-0011 — stratégie de préchargement des modèles ML

---

*Rapport rédigé le 2026-08-14 à l'issue du premier déploiement production de
Wourri, puis mis à jour le même jour après finalisation (torch-CPU déployé,
taille d'image mesurée à 14 Go, alerting vérifié comme non configuré).*
