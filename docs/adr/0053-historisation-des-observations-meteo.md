# ADR-0053 — Faut-il stocker les observations météo, et où ?

**Statut** : proposé
**Date** : 2026-12-24
**Auteur(s)** : agent moteur (Claude Code), sur demande du tuteur
**Valideur** : Ouedraogo Issouf (chef de projet) — **décision TBD, non prise ici**
**Issue** : #521 (constat `C-03` du registre)

---

## Contexte

### Ce que l'issue demande

> « Historiser les observations reçues. Débloque immédiatement, sans donnée
> nouvelle : séquence sèche en cours, cumul glissant 10 et 30 jours, degrés-jours
> cumulés, jours consécutifs à humidité élevée. »

[`BESOINS_DONNEES_AGRONOMIQUES.md`](../BESOINS_DONNEES_AGRONOMIQUES.md) §5 en fait
son **verrou 2** (« le système ne se souvient de rien ») et §6 le classe **rang 2**
des huit besoins, avec la difficulté « faible — interne ».

### Ce que le code fait réellement — [CODE], `fadbdae`

**Rien n'est persisté.** `app/services/weather.py:25-27` : deux dictionnaires de
module, `_weather_cache` et `_forecast_cache`, durée de vie 900 s. Aucune
instruction d'écriture en base dans le module.

**Aucune table d'observations n'existe dans le moteur.** Les six migrations
d'`alembic/versions/` portent le corpus (0001-0003, 0006), les métriques
d'administration (0004) et les concepts NLU (0005). Aucune ne concerne la météo.

**Deux mécanismes nécessaires existent déjà**, ce qui pèse sur le coût de toute
option de stockage :

| Brique | Site | Ce qu'elle prouve |
|---|---|---|
| Table de série temporelle sans PII | `alembic/versions/0004_create_admin_request_metrics.py` (`observed_at TIMESTAMPTZ`) | le précédent de schéma existe |
| Écriture **sans bloquer la réponse** | `app/services/admin_metrics.py:177-196` — file bornée + fil de travail, drapeau `admin_metrics_enabled`, file pleine → abandon + un seul avertissement | le patron d'écriture non bloquante existe, il n'est pas à inventer |
| Ordonnanceurs au démarrage | `app/main.py:162-163` (nettoyage audio) et `:207-210` (purge de rétention) | un collecteur périodique aurait où se brancher |

### Ce que le fournisseur offre déjà — [SOURCÉ], doc Open-Meteo lue le 2026-12-24

C'est le fait qui déplace la question, et il manque à l'issue :

| Capacité | Ce que dit la documentation |
|---|---|
| `past_days` sur `/v1/forecast` | « Integer (0-92) », défaut 0 — **le même endpoint que Wourri appelle déjà** |
| `past_hours` | « Integer (>0) », aucune borne supérieure documentée |
| `/v1/archive` | données « dating back to 1940 » (ERA5) |
| Fraîcheur de l'archive | ERA5 : « Daily with 5 days delay » ; ECMWF IFS 9 km (depuis 2017) : « Every 6 hours with no delay » |
| Limites de l'usage gratuit | 600 appels/min, 5 000/h, **10 000/jour**, 300 000/mois (« not enforced » à ce jour) ; « The free API is for non-commercial use … and carries no uptime guarantee » |
| Nature des données | l'archive repose sur des **réanalyses** (ERA5, ERA5-Land, CERRA, IFS) ; la prévision combine « weather model output from multiple national weather services » (`best_match` : DWD ICON, NOAA GFS, ECMWF IFS) |

Autrement dit : **les quatre grandeurs cumulées que l'issue veut débloquer sont
calculables aujourd'hui, sans une ligne de stockage**, en ajoutant un paramètre à
une requête que le service émet déjà.

### Ce que la plateforme produit modélise déjà — [CODE]

`convex/schema/weather.ts:7-19` définit `weatherObservations` : `zoneId`,
`issuedAt`, `validFrom`, `validUntil`, `variables`, `confidence`, `dataOrigin`
(`live` | `staging_fixture`), index `by_zoneId_and_validFrom`. Son commentaire :
« §19 / KNO-02 — structured SODEXAM weather. Queried by the getWeather tool, NOT
put through RAG. »

Un magasin d'observations météo est donc **déjà spécifié** — ailleurs, pour une
autre source (SODEXAM), dans la plateforme de l'ADR-0030. Décider d'en créer un
second dans le moteur sans le dire serait créer deux vérités.

### Ce que #538 vient de changer — [CODE]

La météo a quitté le chemin bloquant de la réponse : `ChatService.process` ne
charge plus qu'au premier lecteur réel (`app/services/chat/weather_access.py`).
Le docstring de ce module porte déjà la note destinée à cet ADR :

> « si une observation doit être persistée à chaque requête, elle ne doit PAS
> redevenir un appel bloquant sur le chemin de réponse — c'est précisément ce que
> cette issue retire. »

Conséquence moins évidente et **décisive pour les options de stockage** : depuis
#538, un certain nombre de requêtes n'appellent plus la météo du tout. La matière
que l'on pourrait historiser « au passage » s'est donc **raréfiée**.

---

## Le vrai problème

Ce n'est pas « où met-on la table ». C'est :

> **Une série constituée par la demande est trouée. Une grandeur cumulée calculée
> sur une série trouée n'est pas approximative : elle est fausse, et silencieusement.**

`get_weather(city)` n'est appelé que lorsqu'un agriculteur pose une question qui
résout vers cette ville, et au plus une fois par quart d'heure. Historiser « ce
qui est déjà reçu » produit donc :

- des observations **uniquement pour les villes interrogées** — sur 59 villes du
  référentiel, celles dont personne ne parle n'ont aucune série ;
- des **trous de durée arbitraire** : une nuit sans question, un week-end, une
  panne du serveur WhatsApp, et la série s'interrompt sans marque ;
- un **démarrage à zéro** : aucun degré-jour cumulé, aucune séquence sèche
  exploitable avant des semaines, et jamais pour la campagne en cours.

Or les quatre grandeurs visées sont précisément celles qui supposent une série
**complète** :

| Grandeur | Ce qu'un trou produit |
|---|---|
| Séquence sèche en cours | un jour de pluie manquant → une séquence sèche inventée |
| Cumul glissant 10 / 30 jours | un cumul sous-estimé, d'autant plus faux que la pluie est rare |
| Degrés-jours depuis le semis | un stade phénologique faux, donc une interprétation fausse de toute la météo |
| Jours consécutifs à humidité élevée | le risque d'aflatoxine sous-évalué au séchage |

Et ce sont des grandeurs **servies à un agriculteur pour décider**. La règle de
validation de `BESOINS_DONNEES_AGRONOMIQUES.md` (« les seuils ne doivent pas être
inventés ») vaut tout autant pour l'entrée que pour le seuil : une grandeur
cumulée calculée sur une série incomplète est une valeur inventée.

Deux remarques de périmètre, pour que la décision ne porte pas plus que son objet :

- une partie des besoins du document n'est **pas** de l'historique : « absence de
  séquence sèche dans les 20-30 jours **à venir** » (stade 0) est une prévision,
  qu'aucun stockage ne fournit ;
- le moteur consomme aujourd'hui une **prévision** (`précipitation attendue sur la
  fenêtre à venir`, ADR-0038) et non une observation. Historiser des observations
  n'alimente aucun message existant : cela ouvre une capacité nouvelle, et c'est un
  chantier de conseil agronomique, pas un correctif.

---

## Questions posées avant la décision

| Question | Pourquoi elle commande le choix |
|---|---|
| Veut-on une trace de **ce que WOURI a dit**, ou de **ce qu'il a fait** ? | Une réanalyse répond à « quel temps a-t-il fait » ; seul un stockage local répond à « sur quelle donnée WOURI a-t-il fondé son conseil du 10 ». |
| L'horizon de 92 jours suffit-il ? | Il couvre un cycle de riz ou de maïs (≈ 90-120 j) **tout juste**, et pas une culture pérenne (cacao, manioc) ni une comparaison inter-campagnes. |
| La bascule SODEXAM reste-t-elle à l'ordre du jour ? | ADR-0038 §2 : « pas d'accord à ce jour ». Si elle advient, un historique Open-Meteo accumulé reste exploitable ; un historique interrogé à la demande disparaît avec le fournisseur. |
| L'usage gratuit d'Open-Meteo est-il tenable ? | Sa documentation le réserve au **non-commercial** et ne garantit aucune disponibilité. Toute option sans stockage y adosse une fonction de conseil. |
| Qui est le propriétaire du magasin d'observations : le moteur ou la plateforme produit ? | `weatherObservations` existe déjà côté Convex. Deux magasins = deux vérités à réconcilier. |

---

## Options étudiées

### Option A — `past_days` sur la requête existante, aucun stockage

Ajouter `past_days=N` à l'appel que `get_weather()` émet déjà, et calculer les
grandeurs cumulées à la volée.

| Pour | Contre |
|---|---|
| **Série complète et sans trou**, indépendante de qui a posé une question | Horizon borné à **92 jours** |
| **Aucun schéma, aucune migration, aucune rétention** à décider | Charge utile en hausse sur chaque appel concerné |
| Débloque les 4 grandeurs **immédiatement**, y compris pour la campagne en cours | Aucune trace de ce que WOURI a servi |
| Un seul contrat d'API, celui déjà documenté | Dépendance totale au fournisseur (gratuit, non commercial, sans garantie) |
| Réversible : un paramètre | Recalcul à chaque requête (atténuable par le cache existant) |

### Option B — API d'archive `/v1/archive`

Interroger le second endpoint du fournisseur pour la profondeur longue.

| Pour | Contre |
|---|---|
| Profondeur **1940 → aujourd'hui** : pérennes et inter-campagnes couverts | **Retard de 5 jours** (ERA5) → il faut combiner avec `past_days` pour couvrir le trou récent |
| Qualité de réanalyse, observations assimilées | **Deuxième contrat d'API** à documenter et à tester |
| Aucun stockage | La réanalyse **n'est pas** ce que WOURI a servi : deux sources pour une même grandeur |
| | Une requête longue compte comme **plusieurs appels** au quota |

### Option C — Historiser dans la base du moteur

Une table d'observations en PostgreSQL, sur le modèle d'`admin_request_metrics`.
Deux variantes, qui ne se valent pas :

**C1 — à la demande** : écrire l'observation quand une requête la reçoit, via le
patron de file bornée d'`admin_metrics`.

**C2 — collecteur périodique** : un ordonnanceur relève les 59 villes à cadence
fixe, indépendamment des questions posées.

| | C1 — à la demande | C2 — collecteur |
|---|---|---|
| Complétude de la série | **trouée** — voir « Le vrai problème » | complète par construction |
| Coût en appels | nul (l'appel a lieu de toute façon) | 59/jour à cadence quotidienne, soit **0,6 %** du quota gratuit (10 000/j) |
| Volume | faible et irrégulier | 59 lignes/jour ≈ **21 500/an** ; à l'heure, ≈ 516 000/an |
| Risque pour #538 | écriture sur le chemin de réponse — à neutraliser par la file bornée | **aucun** : hors chemin de réponse |
| Trace de ce qui a été servi | oui, mais partielle | non (relevé ≠ ce qui a été dit) |
| Nouveau à décider | schéma, migration, rétention, propriété | idem + cadence + supervision du collecteur |

Communs aux deux : indépendance du fournisseur une fois la série constituée,
profondeur illimitée, agrégats calculables en SQL — et **démarrage à zéro** : rien
n'est servi avant des semaines.

### Option D — Historiser côté plateforme produit (Convex)

Alimenter `weatherObservations`, déjà modélisée (ADR-0030).

| Pour | Contre |
|---|---|
| **Un seul magasin d'observations** dans le produit, pas deux | Le moteur n'écrit aujourd'hui **rien** dans Convex ; le pont est à construire |
| Schéma déjà pensé (zone, validité, `dataOrigin`) | L'intégration Convex est suspendue à un tiers (#407) : calendrier non maîtrisé |
| `dataOrigin` distingue déjà le réel du fixture | Le moteur dépendrait d'un service externe pour une grandeur qu'il sert |
| | Le schéma est pensé pour SODEXAM par zone, pas pour Open-Meteo par ville |

### Option E — Ne rien stocker et refermer #521

Constater que les quatre grandeurs sont atteignables par l'option A et que le
verrou 2 du document des besoins n'est plus un verrou.

| Pour | Contre |
|---|---|
| Honnête : la prémisse de l'issue (« il faut une base ») est datée | Ne répond pas à « trace de ce qui a été servi » |
| Zéro dette de schéma, zéro rétention | Laisse la dépendance au fournisseur entière |

---

## Comparatif

| Critère | A — `past_days` | B — archive | C1 — demande | C2 — collecteur | D — Convex | E — rien |
|---|:---:|:---:|:---:|:---:|:---:|:---:|
| Série complète, sans trou | **oui** | oui | **non** | oui | oui | — |
| Disponible pour la campagne en cours | **oui** | oui | non | non | non | oui |
| Profondeur au-delà de 92 jours | non | **oui** | oui | oui | oui | non |
| Trace de ce que WOURI a servi | non | non | **partielle** | non | non | non |
| Indépendance du fournisseur | non | non | **oui** | **oui** | oui | non |
| Nouveau schéma à décider | **non** | **non** | oui | oui | non (existe) | **non** |
| Risque de réintroduire un appel bloquant (#538) | aucun | aucun | **à neutraliser** | aucun | à neutraliser | aucun |
| Dépend d'un tiers | fournisseur | fournisseur | non | non | **#407** | fournisseur |
| Effort | **très faible** | faible | moyen | moyen | élevé | nul |

---

## Décision

**TBD — à prendre par le chef de projet.** Cet ADR ne tranche pas.

### Ce que l'auteur recommande, et pourquoi

**A maintenant, C2 plus tard si un besoin produit l'exige — et C1 écartée.**

1. **A débloque les quatre grandeurs de l'issue tout de suite**, sur la campagne en
   cours, sans schéma ni rétention, et se révoque par la suppression d'un
   paramètre. C'est le plus grand effet pour le plus petit engagement.
2. **C1 doit être écartée explicitement**, car c'est la piste que l'issue décrit :
   elle produit une série trouée, et des grandeurs cumulées fausses servies comme
   vraies. Si l'on stocke, c'est C2.
3. **C2 ne se justifie que par un besoin que A ne couvre pas** : profondeur au-delà
   de 92 jours (cultures pérennes, inter-campagnes) ou indépendance du fournisseur.
   Ce besoin n'est pas établi aujourd'hui ; il le sera peut-être.
4. **D est prématurée** tant que #407 n'est pas levée, mais elle doit rester
   ouverte : le jour où le moteur écrira dans Convex, deux magasins d'observations
   seraient une dette, pas une redondance.

### Ce que la recommandation ne règle pas

- **Le verrou 1 reste entier.** Sans date de semis, aucun degré-jour n'a de point
  de départ : le rang 1 du document des besoins commande le rang 2. Débloquer
  l'historique sans connaître le stade ne produit aucun conseil nouveau.
- **Les seuils agronomiques restent non sourcés** (ADR-0038 §5) : savoir qu'il
  s'est écoulé 12 jours secs ne dit pas ce qu'il faut en faire. Le sourçage
  CNRA/ANADER conditionne l'exploitation, quelle que soit l'option.
- **L'usage gratuit d'Open-Meteo est réservé au non-commercial** par sa propre
  documentation. A et B y adossent une fonction de conseil ; c'est une question de
  licence, pas d'architecture, et elle dépasse cet ADR.

---

## Conséquences

### Si A est retenue

- `get_weather()` gagne un paramètre ; [`CONTRAT_API_OPEN_METEO.md`](../CONTRAT_API_OPEN_METEO.md)
  §1.2 devra être mis à jour (il énumère aujourd'hui les variables émises).
- Le cache de 15 min absorbe le surcoût : une seule requête sert l'instant, la
  fenêtre à venir et la fenêtre écoulée.
- Les fonctions d'agrégat sont **pures** et testables sans réseau, comme
  `aggregate_forecast_window` l'est déjà (`weather.py:91-175`).
- `weather.py` est à **224 lignes logiques** sur 300 (ADR-0051) : l'agrégation
  cumulée ira dans un module dédié, pas là.

### Si C2 est retenue

- Migration `0007` + politique de rétention à décider (les observations ne sont pas
  des journaux : hors périmètre de l'ADR-0025, comme les files de travail corpus).
- Un collecteur de plus à superviser : son silence doit être détectable, sans quoi
  la série se tarit sans bruit — même famille de défaut que #660.
- Aucune ligne servie avant des semaines : prévoir ce que le moteur répond
  pendant la constitution de la série.

### Si D est retenue

- Dépend de #407. Le moteur devient consommateur d'un magasin externe pour une
  grandeur qu'il sert : la dégradation gracieuse devient obligatoire.

### Dans tous les cas

- **#538 n'est pas réversible par inadvertance** : aucune option ne doit replacer
  un appel réseau ou une écriture bloquante sur le chemin de réponse. Le patron
  d'`admin_metrics` (file bornée, abandon sous charge) est la référence.
- L'issue #521 affirme « sans donnée nouvelle » : c'est exact pour C, et plus
  qu'exact pour A, qui obtient **plus** de données pour le même appel.

---

## Références

- Issue #521 — constat `C-03` du [registre](../REGISTRE_CONSTATS_2026-09.md)
- [`BESOINS_DONNEES_AGRONOMIQUES.md`](../BESOINS_DONNEES_AGRONOMIQUES.md) §5 (verrou 2), §6 (priorisation)
- [`CONTRAT_API_OPEN_METEO.md`](../CONTRAT_API_OPEN_METEO.md) — contrat d'acquisition actuel
- [ADR-0038](0038-grandeur-meteo-alimentant-le-conseil.md) — la grandeur servie est une prévision ; seuils non sourcés (§5)
- [ADR-0030](0030-plateforme-api-produit-convex.md) et `convex/schema/weather.ts` — magasin d'observations déjà spécifié
- [ADR-0017](0017-dashboard-observabilite-sans-pii.md) et `app/services/admin_metrics.py` — précédent de table de série temporelle et d'écriture non bloquante
- [ADR-0051](0051-plafond-300-lignes-verifie-en-ci.md) — plafond de 300 lignes logiques
- PR #670 (issue #538) — la météo a quitté le chemin bloquant
- Documentation Open-Meteo, lue le 2026-12-24 : `/en/docs` (`past_days` 0-92), `/en/docs/historical-weather-api` (archive, retards), `/en/pricing` (limites, usage non commercial)

---

## Historique

| Date | Évolution |
|---|---|
| 2026-12-24 | Rédaction initiale. Statut **proposé**, décision **TBD**. Six options étudiées ; l'auteur recommande A, écarte C1 et garde C2/D ouvertes. |
