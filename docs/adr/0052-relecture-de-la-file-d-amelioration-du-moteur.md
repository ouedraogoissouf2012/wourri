# ADR-0052 — Où la file d'amélioration du moteur est-elle relue ? (préalable au retrait du palliatif LQE)

**Statut** : proposé
**Date** : 2026-12-24
**Auteur(s)** : agent LQE (Claude Code), sur demande du tuteur
**Valideur** : Ouedraogo Issouf (chef de projet) — **décision TBD, non prise ici**

---

## Contexte

### Ce que l'ADR-0033 phase 3 prévoyait

L'[ADR-0033](0033-lqe-service-separe.md) sort l'atelier linguistique du moteur. Sa phase 3
tient en une ligne : « Retirer `/admin/baoule` et `/admin/lqe` de `wouri-api` ». L'issue #460
l'instruit et liste les fichiers à supprimer comme « 100 % palliatif — sûr », avec un seul
couplage signalé : `improvement_queue.py` et `lqe_paths.py` sont partagés avec
`app/routers/feedback.py`, code moteur non palliatif.

### Ce que le code fait réellement

Audit du 2026-12-24 sur `origin/APIPy` = `2fae037`. **Rien n'a été retiré.**

**Le préalable de l'issue est rempli** : le service séparé tourne en production. Les scripts
d'exploitation s'y adressent (`scripts/construire_messages_systeme.py:22`,
`scripts/publier_audios.py:24` : `LQE_URL=https://lqe-api.africandigitconsulting.com`) et
`wouri-lqe/app/services/productions_repo.py:4` dit explicitement « Remplace le store JSONL
(tasks.jsonl / corpus.jsonl) ». Les phases 1 et 2 sont faites.

**Mais le palliatif n'est pas que du palliatif.** La file `app/services/improvement_queue.py`
est au centre d'une chaîne vivante dont les deux bouts sont du code moteur :

| rôle | site | palliatif ? |
|---|---|---|
| écrit — 👎 d'un agriculteur | `app/routers/feedback.py:203-206` | **non** |
| écrit — escalade du chat (ADR-0039) | `app/services/chat/llm_guard.py:140-142` | **non** |
| **lit** — boucle de retour (ADR-0040) | `app/services/chat/pending_answers.py:70-74` | **non** |
| décide | `app/routers/admin_baoule.py:151` | oui |
| décide | `app/routers/lqe.py:35` | oui |
| décide | `app/routers/speaker.py:151` | oui |
| promeut (pose `production`) | `app/services/baoule_corpus.py:101` | oui, via `admin_baoule.py:114` |

`list_deliverables` ne rend que les tâches au statut `production`
(`improvement_queue.py:331` : `STATUTS_LIVRABLES = ("production",)`, filtré en `:361`). Or
**les quatre seuls sites qui peuvent poser ce statut sont tous dans les fichiers que #460
propose de supprimer.** Aucun n'est dans le code moteur.

**`wouri-lqe` ne peut pas prendre le relais tel quel** : il a sa propre store Postgres et ne
lit pas le fichier du moteur. Aucun pont n'existe dans le code, dans aucun des deux sens.

### Les deux blocages secondaires, pour mémoire

- `app/data/lqe_languages.py` ne peut pas être supprimé comme l'issue le demande :
  `BAOULE_CODE` est importé par `app/services/chat/handlers/baoule_handler.py:109-111`,
  chemin de **service au chat** (message système natif baoulé, ADR-0049).
- `app/services/baoule_provider.py` a été modifié par #659 / PR #672 (ajout par lot) :
  tout retrait doit être ordonné après, et `tests/unit/test_improvement_queue_lot.py`
  importe ce module.

### Pourquoi on décide maintenant

Parce que #460 est prête à exécuter sur le papier et que son exécution telle qu'écrite
**casserait une fonctionnalité vivante sans aucun signal** (voir ci-dessous). La décision
n'est pas « retirer ou non », elle est en amont.

---

## Le vrai problème

Ce n'est pas « retirer un palliatif ». C'est :

> **Une fois le fichier de file du moteur retiré, où les tâches d'amélioration sont-elles
> relues, par quoi, et qui pose le statut qui déclenche la boucle de retour ?**

Le couplage n'est donc pas celui que l'issue décrit. L'issue voit un **écrivain** non
palliatif (`feedback.py`) et en conclut qu'il suffit de garder ou de déplacer deux modules.
L'audit montre un **lecteur** non palliatif à l'autre bout — la boucle de retour de
l'ADR-0040 — et des **décideurs** uniquement palliatifs au milieu.

Retirer les décideurs sans rien mettre à leur place rend la file **écriture seule** :

1. les questions escaladées continuent d'être écrites ;
2. plus personne ne peut les faire passer en `production` ;
3. `list_deliverables` ne rend donc plus jamais rien ;
4. la boucle de retour **meurt en silence** — aucune exception, aucune ligne de journal,
   une CI verte. L'agriculteur à qui le bot a promis « reviens me voir : je te donnerai la
   réponse » (ADR-0040) n'est simplement plus jamais rappelé.

C'est la forme de régression que le projet refuse explicitement, et qu'aucun test existant
n'attrape : il n'y a pas de test qui exige qu'un chemin de décision existe.

---

## Questions posées avant la décision

1. Les providers et le locuteur baoulé utilisent-ils encore `/admin/baoule` du moteur, ou
   bien seulement l'atelier `lqe.` ?
2. Combien de tâches la file du moteur contient-elle en production, et combien attendent
   une décision ? (La même question est **déjà posée et sans réponse** dans #659 : la taille
   réelle du fichier n'est pas connue.)
3. La boucle de retour de l'ADR-0040 a-t-elle déjà remis au moins une réponse en
   production ? Si elle n'a jamais servi, l'arbitrage change de nature.
4. L'atelier `wouri-lqe` doit-il recevoir les questions escaladées des agriculteurs, ou
   reste-t-il réservé à la production linguistique assignée ?

Réponses obtenues : **aucune à ce jour.** Les questions 2 et 3 sont mesurables sur le
serveur ; les questions 1 et 4 relèvent du chef de projet. Cet ADR ne les suppose pas.

---

## Options étudiées

Les charges annoncées sont des **estimations déclarées**, pas des mesures : aucune des
quatre n'a été prototypée.

### Option A — Garder la file du moteur, abandonner la phase 3

- **Description** : on ne retire rien. `/admin/lqe` et `/speaker` restent le sas de décision
  des tâches écrites par le moteur ; `/admin/baoule` et le provider baoulé restent aussi,
  faute de pouvoir les retirer seuls (voir le couplage ci-dessous).
- **Avantages** : risque nul, charge nulle, la boucle de retour continue de fonctionner.
- **Inconvénients** : la dette d'ADR-0033 reste entière. Le hardcodage de langue que la
  phase 3 visait à éliminer (`BAOULE_CODE`, `if baoule`) reste dans
  `admin_baoule.py`, `provider_baoule.py` et `baoule_corpus.py`. Deux ateliers coexistent
  — celui du moteur et `lqe.` — avec deux stores et deux UI, ce qui est précisément ce
  qu'ADR-0033 voulait supprimer. Un opérateur peut décider dans l'un en croyant agir sur
  l'autre.
- **Coût de la dette** — mesuré, pas estimé : **856 lignes logiques** de Python sur 9 modules
  (`admin_baoule` 123, `provider_baoule` 69, `lqe` 26, `speaker` 136, `baoule_auth` 59,
  `baoule_corpus` 97, `baoule_provider` 262, `speaker_session` 66, `lqe_languages` 18),
  plus 3 gabarits Jinja et 4 fichiers statiques (495 lignes physiques), maintenus pour un
  usage **non mesuré** (question 1). S'y ajoute la confusion opérationnelle de deux
  ateliers. La dette grandit à chaque langue, puisque tout `if`-langue du moteur doit être
  recopié.
- **Compatibilité** : contredit `docs/constraints.md` (pas de hardcodage métier) et
  l'objectif « zéro `if`-langue » d'ADR-0034.

### Option B — Pont moteur → `wouri-lqe`

- **Description** : la file du moteur devient un simple **producteur** de l'atelier. À
  l'écriture d'une tâche (👎, escalade), le moteur la pousse vers `wouri-lqe` ; la décision
  et la promotion se font dans l'atelier, pour toutes les langues. Le moteur conserve la
  file locale comme **tampon** (l'atelier peut être injoignable) et doit savoir **relire**
  le statut décidé pour alimenter `list_deliverables`.
- **Interface à définir** — c'est le cœur du travail, pas un détail :
  - sens aller : une route d'ingestion côté `wouri-lqe` acceptant une tâche anonymisée
    (`user` = empreinte, jamais de PII — contrainte ADR-0031/0040 non négociable) ;
  - sens retour : soit l'atelier rappelle le moteur à la promotion, soit le moteur
    interroge l'atelier. **Le sens retour est le vrai arbitrage** : un rappel crée un flux
    entrant vers le moteur (surface d'exposition, ADR-0032), une interrogation périodique
    crée une latence et une charge.
  - `list_deliverables` : lit-il encore le fichier local (tenu à jour par le retour), ou
    interroge-t-il l'atelier à chaque message d'agriculteur ? La seconde met l'atelier sur
    le chemin critique de **chaque** réponse — à écarter sauf preuve de latence tenable.
- **Avantages** : un seul atelier, un seul store de décision, phase 3 réellement atteinte,
  `if`-langue supprimables.
- **Inconvénients** : c'est un nouveau couplage inter-services sur le chemin d'une promesse
  faite à l'agriculteur. Il faut un comportement défini quand l'atelier est injoignable, et
  une garantie qu'aucune PII ne traverse.
- **Coût estimé** : plusieurs jours, un ADR d'interface, une migration des tâches déjà en
  file, et des tests de panne (atelier injoignable, double remise).
- **Compatibilité** : conforme à ADR-0033 et ADR-0034 ; demande une relecture ARTCI du flux
  sortant (même si l'empreinte n'est pas une PII, le flux change de frontière).

### Option C — Déplacer la boucle de retour côté atelier

- **Description** : la boucle de retour (ADR-0040) cesse de vivre dans le moteur. L'atelier
  détient les questions escaladées et leur statut ; le moteur ne lit plus rien.
- **Avantages** : supprime la file du moteur, donc le couplage, donc la phase 3 est
  atteinte sans pont bidirectionnel.
- **Inconvénients** : **la boucle de retour est un mécanisme du chat, pas de l'atelier.**
  Elle s'exécute à chaque message entrant, recalcule l'empreinte **dans le sens direct**
  depuis l'identifiant que seul le moteur détient, et rejoue la question dans la cascade
  (`pending_answers.py`). La déplacer exigerait soit que l'atelier connaisse l'identifiant
  de l'agriculteur — **ce que le verrou d'ADR-0040 interdit par conception** — soit que le
  moteur interroge l'atelier à chaque message, ce qui est l'Option B avec son pire profil
  de latence.
- **Coût estimé** : le plus élevé des quatre, pour le bénéfice architectural le plus faible.
- **Compatibilité** : **entre en conflit frontal avec l'ADR-0040.** À documenter comme
  étudiée et écartée plutôt que comme une vraie candidate, sauf si le chef de projet voit
  un montage qui préserve le sens direct.

### Option D — Un sas de décision générique dans le moteur, sans `if`-langue

- **Description** : quatrième voie, non envisagée par #460. On retire **le baoulé seul** —
  `admin_baoule.py`, `provider_baoule.py`, `baoule_corpus.py`, `baoule_auth.py`, les
  gabarits et CSS baoulé — et on **garde** `/admin/lqe` et `/speaker` comme sas de décision
  **générique** de la file du moteur, débaouléisé. La langue devient un paramètre, pas un
  module.
- **Avantages** : la boucle de retour continue de fonctionner, sans pont ni nouveau
  couplage. L'objectif réel de la phase 3 — « plus aucun `if`-langue dans le métier » — est
  atteint pour l'essentiel : c'est dans les fichiers `baoule_*` que vivent `BAOULE_CODE` et
  les chemins par langue. Réversible par `git revert`.
- **Inconvénients** : deux UI de décision subsistent (le sas générique du moteur et
  l'atelier `lqe.`), pour deux populations de tâches différentes — les questions escaladées
  d'agriculteurs d'un côté, la production linguistique assignée de l'autre. À assumer
  explicitement, ou l'écart se refermera tout seul par confusion.
  La lettre d'ADR-0033 phase 3 n'est pas exécutée (elle nomme aussi `/admin/lqe`).
- **Coût estimé** : le plus faible des trois voies actives — une PR de suppression, plus le
  remplacement de `BAOULE_CODE` par un paramètre dans le sas conservé.
- **Compatibilité** : exécute l'**intention** d'ADR-0033 (sortir l'atelier linguistique) sans
  sa **lettre** (retirer aussi `/admin/lqe`). Demande donc un amendement explicite d'ADR-0033.

### Comparatif

| Critère | A — garder | B — pont | C — boucle côté atelier | D — sas générique |
|---|---|---|---|---|
| Risque de régression **silencieuse** | nul | moyen (panne de pont muette si mal conçue) | **élevé** (conflit ADR-0040) | faible |
| Charge (estimée, non mesurée) | nulle | plusieurs jours + ADR d'interface | la plus élevée | la plus faible des voies actives |
| Réversibilité | sans objet | faible (migration de données, contrat inter-services) | faible | **forte** (`git revert`) |
| Boucle de retour **vue par l'agriculteur** | inchangée | inchangée si le pont tient ; **muette** s'il casse | dépend d'un montage non trouvé | inchangée |
| `if`-langue restant dans le métier du moteur | **tout** | aucun | aucun | quasi aucun (sas paramétré) |
| Nombre d'UI de décision | 2 | 1 | 1 | 2 (assumées, périmètres distincts) |
| Phase 3 d'ADR-0033 | abandonnée | exécutée | exécutée | exécutée en intention, amendement requis |

---

## Décision

**Option retenue : TBD.**

Cet ADR est **proposé**, pas accepté. L'arbitrage appartient au chef de projet, pour trois
raisons qui ne sont pas techniques :

1. les questions 1 à 4 ci-dessus sont sans réponse, et deux d'entre elles (usage réel du
   palliatif, périmètre de l'atelier) sont des choix produit ;
2. l'Option B engage une interface inter-services et une relecture de frontière ARTCI ;
3. l'Option D demande d'**amender ADR-0033**, ce qu'un agent ne décide pas.

Ce que l'audit établit en revanche, et qui ne demande aucun arbitrage : **#460 ne peut pas
être exécutée telle qu'elle est écrite.** « 100 % palliatif — sûr » est faux pour
`app/data/lqe_languages.py` et incomplet pour les décideurs de la file.

---

## Conséquences

Tant que la décision n'est pas prise :

- **#460 reste ouverte et bloquée.** Rien n'a été retiré. L'audit est consigné en
  commentaire de l'issue.
- **Aucun verrou nouveau n'est posé** : les quatre options restent ouvertes.

À la décision, quelle qu'elle soit :

- **Migration** — les tâches déjà en file au moment du basculement doivent être traitées
  explicitement : décidées avant, migrées, ou déclarées perdues. Les laisser sans
  instruction, c'est perdre en silence des questions d'agriculteurs à qui une réponse a été
  promise. Leur nombre est la question 2, sans réponse.
- **Verrous (#656, #658, #659)** — la file est protégée par un verrou **de processus**, qui
  ne protège rien à N > 1 workers ; l'en-tête du module nomme déjà « sortir la file du
  fichier » comme préalable. Les options B et C le font ; l'option D ne le fait pas et
  hérite du verrou tel quel. Toute écriture depuis une coroutine doit rester hors de la
  boucle d'événements, et `tests/unit/test_improvement_queue_hors_boucle.py` est le registre
  qui l'impose — à mettre à jour dans tous les cas.
- **Rollback** — A : sans objet. D : `git revert`, le sas revient. B et C : un rollback
  exige de rapatrier les décisions prises dans l'atelier entre-temps, donc un script de
  retour — à écrire **avant** le basculement, pas après.
- **Test manquant, dans tous les cas** : aucun test n'exige aujourd'hui qu'un chemin de
  décision existe. C'est ce trou qui a rendu #460 exécutable sur le papier. Quelle que soit
  l'option retenue, un test structurel doit échouer si plus aucun site ne peut poser le
  statut `production`.

---

## Références

- Issue [#460](https://github.com/ouedraogoissouf2012/wourri/issues/460) — chore(moteur) :
  retirer le palliatif atelier baoulé/lqe, et le commentaire d'audit du 2026-12-24.
- [ADR-0033](0033-lqe-service-separe.md) — atelier LQE hors du moteur (phase 3).
- [ADR-0039](0039-politique-reponse-llm-et-escalade.md) — escalade préventive vers la file.
- [ADR-0040](0040-boucle-de-retour-agriculteur.md) — boucle de retour, verrou du sens direct.
- [ADR-0031](0031-moteur-amelioration-linguistique.md) — statuts Bronze → Production.
- [ADR-0034](0034-atelier-parite-linguistique.md) — « zéro `if`-langue ».
- Issues [#656](https://github.com/ouedraogoissouf2012/wourri/issues/656) et
  [#659](https://github.com/ouedraogoissouf2012/wourri/issues/659) — verrou et coût de la
  file ; la taille réelle de la file en production y est déjà demandée, sans réponse.
- Audit de l'état du code : `origin/APIPy` = `2fae037`, 2026-12-24. Tous les `fichier:ligne`
  de cet ADR ont été relus à cette révision.

## Historique

- 2026-12-24 — rédaction initiale, **décision TBD**. Numéro **provisoire** : la convention du
  dépôt veut qu'un ADR rédigé sur une branche prenne son numéro **au merge**
  ([README](README.md), « Convention de numérotation »).
