# Fonctionnement de la météo dans Wourri

> **Objet** : décrire, preuve à l'appui, comment la donnée météo entre dans Wourri,
> ce qu'elle devient à chaque étape, et ce qui parvient réellement à l'agriculteur.
>
> **Périmètre** : la chaîne météo uniquement — de l'appel Open-Meteo à la note vocale
> dioula. Hors périmètre : ASR, NLU, corpus IVR, TTS (traités ailleurs).
>
> **Établi le** : 2026-09-10 · `wouri-api @ fix/docker-copy-static` (03796ea)
> **Statut** : document vivant — voir [§13 Journal des trouvailles](#13-journal-des-trouvailles)

---

## Convention de preuve

Chaque affirmation porte son niveau. Ils ne sont pas décoratifs : ils disent
sur quoi on peut s'appuyer sans revérifier.

| Marque | Signification | Ce qui l'établit |
|---|---|---|
| **[PROUVÉ]** | Exécuté ou mesuré | Sortie de commande, appel HTTP, exécution du code réel |
| **[LU]** | Établi par lecture du code | Référence `fichier:ligne` vérifiée |
| **[OBSERVÉ]** | Déduction cohérente, non exécutée | À confirmer avant d'engager un correctif |

---

## 1. Vue d'ensemble

```
"je suis a Bouake"
   |
[0] detect_city() --------> "Bouake" --> IVORIAN_CITIES -> lat/lon/region
   |
[1] Open-Meteo HTTPS -----> JSON brut
   |
[2] cache RAM 15 min
   |
[3] NORMALISATION --------> dict pivot, 9 cles
   |
   +-[4a]-> WeatherData (Pydantic)     -> REST /api/weather/{city}   [jamais appele]
   +-[4b]-> str (bloc 5 lignes)        -> prompt IA publique
   +-[4c]-> classify_meteo -> (bam,fr) -> {{METEO_CONTEXTUEL}} / {{METEO_FR}}
   +-[4d]-> classify_meteo -> (bam,fr) -> reponse meteo directe
                    |
              [5] + cultures de saison (zone x mois)
                    |
              [6] TTS dioula -> WAV 16k -> OGG Opus 64k
                    |
              [7] WhatsApp - note vocale (ptt:true)
```

**Fichiers concernés** :

| Fichier | Rôle |
|---|---|
| `app/services/weather.py` | Appels Open-Meteo, cache, normalisation, conseils FR |
| `app/services/weather_conditions.py` | Table de décision + templates dioula validés |
| `app/services/chat/meteo_injector.py` | Construction des messages bilingues, injection dans le corpus |
| `app/services/chat/meteo_responder.py` | Réponse directe aux questions météo pures |
| `app/services/chat/city_detector.py` | Détection de la ville dans le message |
| `app/data/cities.py` | 59 villes CI avec coordonnées |
| `app/data/zones_agricoles.py` | Région → zone agricole |
| `app/data/calendrier_agricole.py` | Cultures actives par mois |

---

## 2. [0] Résolution de la ville

La météo n'existe pas sans coordonnées. Deux entrées possibles :

1. **Détection dans le message** — `city_detector.py`. Parcourt les 59 clés
   d'`IVORIAN_CITIES` **triées par longueur décroissante**, avec `\b...\b`.
   Le tri évite que « Bouna » gagne sur « Bouaké » ; le word-boundary évite que
   « **man**ioc » matche la ville « Man ».
2. **Préférence utilisateur** — envoyée dans `ChatRequest.city` (choisie à
   l'onboarding). Défaut `"Abidjan"`.

Puis `get_city()` (`app/data/cities.py`) : match exact, puis insensible à la casse.
**Aucune normalisation d'accents** — voir [M-01](#m-01).

Sortie : `{"name": str, "lat": float, "lon": float, "region": str}`.

---

## 3. [1] L'appel réseau

Fournisseur unique : **Open-Meteo**, gratuit, **sans clé API**,
`https://api.open-meteo.com/v1/forecast`.

Deux fonctions attaquent la même URL avec des paramètres différents.

| | `get_weather()`<br>`weather.py:91` | `get_weather_forecast_tomorrow()`<br>`weather.py:153` |
|---|---|---|
| Bloc | `current=` | `daily=` + `forecast_days=2` |
| Champs | `temperature_2m`, `relative_humidity_2m`, `precipitation`, `weather_code`, `wind_speed_10m` | `temperature_2m_max`, `temperature_2m_min`, `precipitation_sum`, `precipitation_probability_max`, `weather_code` |
| Index lu | — | **`[1]`** (index 0 = aujourd'hui) |
| Timezone | `Africa/Abidjan` | `Africa/Abidjan` |
| Timeout | 5 s | 5 s |
| Garde | — | `if len(times) < 2: return None` |

---

## 4. [2] Le cache

Deux dictionnaires module-level séparés — `weather.py:25-27` :

```python
_weather_cache  = {}   # { "bouake": {"data": {...}, "timestamp": 1737...} }
_forecast_cache = {}
CACHE_DURATION  = 15 * 60
```

Clé = nom de ville **en minuscules**. Séparés volontairement pour qu'une prévision
n'invalide pas la météo actuelle. Le HIT / MISS / EXPIRÉ est loggé avec l'âge en secondes.

Ce cache est en **RAM du processus**. Avec `--workers 2` (`Dockerfile.prod:211`),
chaque worker a le sien : jusqu'à 2× les appels Open-Meteo, et perte totale au
redéploiement.

---

## 5. [3] Le format pivot

C'est le format central. Tout ce qui suit en dérive.

```python
{
  "city":                str,    # nom canonique du dict
  "region":              str,
  "temperature":         float,  # °C
  "humidity":            int,    # %
  "precipitation":       float,  # mm  — quantité, PAS probabilité
  "wind_speed":          float,  # km/h
  "weather_code":        int,    # code WMO
  "weather_description": str,    # WEATHER_CODES[code] ou "Inconnu"
  "advice":              str,    # conseils FR cumulables
}
```

`WEATHER_CODES` (`weather.py:69`) mappe **18 codes** :
`0, 1, 2, 3, 45, 48, 51, 53, 55, 61, 63, 65, 80, 81, 82, 95, 96, 99`.
Les codes neige et verglas sont absents — sans objet en Côte d'Ivoire.

Le format de la **prévision** est différent (7 clés) :

```python
{"city", "region", "date",              # ISO "2026-09-11"
 "temperature_max", "temperature_min",  # °C
 "precipitation_probability",           # %   <- distinct
 "precipitation_mm",                    # mm  <- distinct
 "weather_code", "weather_description"}
```

Les deux formats **ne sont pas interchangeables** : l'un a `temperature`,
l'autre `temperature_max` / `min`.

> **La météo n'est jamais persistée.** Aucune table, aucun JSONL, aucun log métier.
> Elle n'existe qu'en RAM, dans les deux caches de 15 minutes.

---

## 6. Ce que Wourri fait de chaque champ reçu

C'est la question centrale, et la réponse est plus étroite qu'attendu.

### 6.1 Météo actuelle — 5 champs numériques reçus

| Champ reçu | Lu par `classify_meteo` ? | Atteint l'audio dioula ? | Où il finit réellement |
|---|:---:|:---:|---|
| `temperature_2m` | **oui** (`temp > 33`) | oui, sous forme qualitative | condition + prompt IA |
| `precipitation` | **oui** (`> 5`, `> 0`) | oui, sous forme qualitative | condition + prompt IA |
| `weather_code` | **oui** (`>= 95`, `>= 61`, `>= 51`, `== 3`) | oui, sous forme qualitative | condition + prompt IA + description FR |
| `relative_humidity_2m` | **non** | **non** | prompt IA uniquement (`deepseek.py:52`) |
| `wind_speed_10m` | **non** | **non** | prompt IA uniquement (`deepseek.py:54`) |

`classify_meteo(temperature, precipitation, weather_code)` ne prend que **3 paramètres**
(`weather_conditions.py:87`). Humidité et vent ne sont lus nulle part ailleurs dans
`app/` que dans le bloc de prompt et la réponse REST — voir [M-10](#m-10).

### 6.2 Prévision J+1 — répartition BAM / FR

`meteo_injector.py:110-133` :

| Champ | Va dans le dioula | Va dans le français |
|---|:---:|---|
| `weather_code` | **oui** (via la condition) | oui |
| `precipitation_mm` | **oui** (via la condition) | non |
| `temperature_max` | **oui** (via la condition) | oui — `22–27°C` |
| `temperature_min` | **non** | oui — `22–27°C` |
| `precipitation_probability` | **non** | oui — `probabilité de pluie 83%` |

Le `bam` sort de `condition.bam_template.format(city=city_name)` — rien d'autre
n'y entre. Voir [M-11](#m-11).

### 6.3 La réduction d'information, chiffrée

```
5 champs numériques récupérés
   -> 3 lus par la table de décision
      -> 1 phrase parmi 6, + le nom de la ville
```

**Ce que l'agriculteur entend en dioula ne contient aucun nombre.**
Pas de température, pas de millimètres, pas de probabilité. Uniquement une phrase
qualitative figée parmi six, avec le nom de sa ville interpolé.

C'est un choix cohérent avec ADR-0014 (le dioula ne peut pas être généré, seulement
récité depuis des chaînes validées) — mais il faut en mesurer la conséquence :
la précision de la donnée météo n'est pas le facteur limitant du service.
**Le facteur limitant est le nombre de phrases dioula validées : six.**

---

## 7. [4] Les quatre branches de consommation

`ChatService.process()` appelle `get_weather(city)` à l'**étape 3** — après la
détection de ville et le NLU, avant le dispatch (`chat_service.py:94-96`).
Pour toutes les langues, à chaque requête, même quand la météo ne sert pas
(voir [M-12](#m-12)).

### [4a] REST — `/api/weather/{city}`

Le dict pivot est validé par `WeatherData` (Pydantic) et renvoyé tel quel, avec
`advice` produit par `generate_farming_advice()` (`weather.py:221`) — logique
**cumulable**, français seul :

```
pluie   : >10mm | >2mm | >0mm | sinon      (1ère qui matche)
+ temp  : >35°C | >30°C | <20°C            (1ère qui matche)
+ orage : code >= 95                        (ajouté si vrai)
-> jointes par un espace
```

Cette branche n'atteint jamais l'agriculteur — voir [M-03](#m-03).

### [4b] Vers l'IA publique

`deepseek.py:46-56` formate 5 champs en bloc texte injecté dans le prompt système :

```
Données météo actuelles pour Bouake:
- Température: 29.0°C
- Humidité: 66%
- Précipitations: 0.1 mm
- Vent: 5.7 km/h
- Conditions: Bruine légère
```

`advice`, `region` et `weather_code` ne sont **pas** transmis. Si `weather_data is None`,
le bloc est la chaîne vide — le prompt reste valide.

### [4c] Injection dans une réponse du corpus

`inject_meteo()` (`meteo_injector.py:134`), appelée depuis `try_ivr_exact`.
**Court-circuit d'abord** : si ni `{{METEO_CONTEXTUEL}}` ni `{{METEO_FR}}` ne sont
présents, retour immédiat sans aucun calcul.

Seules **4 entrées du corpus sur 197** portent ces tags — voir [M-05](#m-05).

Filet de sécurité en aval : `re.sub(r"\{\{[^}]+\}\}", "", ...)` efface tout tag
résiduel avant l'envoi.

### [4d] Réponse météo directe

`meteo_responder.py`, **niveau 2.5** de la cascade dioula — après l'IVR, avant le LLM.

Déclenchement : `intent == "QUESTION_METEO_AGRICOLE"`, dont la config NLU exige au
moins un de `TEMPS_SAISON_PLUIE`, `TEMPS_SAISON_SECHE`, `TEMPS_METEO`.

Aiguillage temporel : concept **`TEMPS_DEMAIN`** (mots-clés `sini` / `demain`)
→ prévision J+1 ; sinon → météo actuelle.

Si la donnée manque → retourne `None` et la cascade retombe sur le LLM.

---

## 8. [5] La table de décision — `classify_meteo`

Le point où les chiffres deviennent une phrase.
`weather_conditions.py:47` — **cascade exclusive**, la première condition vraie
gagne, l'ordre est significatif.

| # | Clé | Prédicat `(temp, precip, code)` | Dioula (template) |
|---|---|---|---|
| 1 | `orage` | `code >= 95` | `{city} kɔnɔ sanfɛla bɛ na. Aw ka aw ka dòn ni aw ka fɛnw bɛɛ lakana joona!` |
| 2 | `grosse_pluie` | `code >= 61` **ou** `precip > 5` | `{city} kɔnɔ sanji bɛ na. … Foro labɛnni waati ye sisan ye!` |
| 3 | `pluie_legere` | `code >= 51` **ou** `precip > 0` | `{city} kɔnɔ sanji fɛrɛn bɛ na. Sɛnɛ daminɛ waati ɲuman ye sisan ye.` |
| 4 | `couvert` | `code == 3` | `{city} kɔnɔ sankolo bɛ fara. Sanji bɛ se ka na.` |
| 5 | `chaleur` | `temp > 33` | `{city} kɔnɔ tile ka jugu, sanji tɛ. …` |
| 6 | `degage` | `True` (défaut) | `{city} kɔnɔ tile bɛ ɲɛ, sanji tɛ sisan. …` |

Structure : `@dataclass(frozen=True) MeteoCondition(key, predicate, bam_template, fr_template)`.

> **Le dioula n'est jamais généré.** Ce sont des chaînes figées validées par un
> locuteur natif (process ADR-0014). Seul `{city}` est interpolé via `.format()`.
> Toute modification d'une chaîne `bam_template` exige une re-validation native.

Pour la **prévision**, `build_meteo_prevision()` réutilise exactement les mêmes
templates, alimentés par `temperature_max` et `precipitation_mm` — jamais la
probabilité. Robustesse : coalescence explicite des `null` Open-Meteo avant `round()`.

---

## 9. [5 bis] L'enrichissement — cultures de saison

Uniquement dans la branche [4c].

```
ville -> IVORIAN_CITIES[city]["region"] -> REGION_TO_ZONE -> 1 des 4 zones
         (Lagunes, Savanes, Montagnes...)   (~34 régions)    SUD_FORET / CENTRE /
                                                             NORD_SAVANE / OUEST_MONTAGNES
zone -> cultures typiques
     -> filtrées par CALENDRIER : mois ∈ plantation ou entretien
     -> max 3 ; "récolte" et "repos" volontairement exclues
        (on n'annonce pas ça dans une salutation)
```

Rendu bilingue, avec accord de liste géré (1 / 2 / 3+) :

> `… Sisan ye kaba ani malo sɛnɛ waati ye aw ka zone kɔnɔ.`
> `… En ce moment, les cultures de saison dans votre zone sont : maïs et riz.`

Défaut si la région est inconnue : `ZONE_CENTRE`.

---

## 10. [6-7] Rendu et livraison

Le texte dioula passe dans `synthesize_dioula_text()` : découpage prosodique,
`speaking_rate` 1,15, WAV PCM 16 kHz mono, puis **OGG Opus 64 kbit/s VBR**
normalisé EBU R128.

Livré en note vocale WhatsApp : `mimetype: "audio/ogg; codecs=opus"`, `ptt: true`.

Le texte français part en `ChatResult.response` — affiché tel quel en mode `both`.

---

## 11. Dégradation en cas d'échec

| Panne | Conséquence |
|---|---|
| Open-Meteo timeout / erreur | `None` — log `[MÉTÉO] Erreur API` |
| Ville inconnue | `None` — **sans aucun log** |
| `None` vers l'IA publique | Bloc météo vide, le prompt reste valide |
| `None` en injection corpus | Message générique : `Aw ka aw ka foro kɔlɔsi ka waati ɲuman sɔrɔ.` |
| `None` en réponse directe | Retourne `None` → cascade vers le LLM |
| Prévision `len(times) < 2` | `None` → cascade vers le LLM |
| `get_cultures_du_mois` lève | `except Exception` → météo remplacée par chaîne vide |

**Aucun de ces chemins ne remonte d'erreur à l'agriculteur.** Dégradation
silencieuse partout.

---

## 12. Vérification en direct

Mesure réelle du 2026-09-10, Bouaké.

### 12.1 Les deux appels retournent — [PROUVÉ]

```
GET /v1/forecast  (current=...)  ->  HTTP 200  en 1,79 s
GET /v1/forecast  (daily=...)    ->  HTTP 200  en 0,63 s
```

Réponse brute réelle :

```json
{"latitude":7.6977153,"longitude":-5.0553284,"generationtime_ms":0.119,
 "utc_offset_seconds":0,"timezone":"Africa/Abidjan","timezone_abbreviation":"GMT",
 "elevation":363.0,
 "current_units":{"temperature_2m":"°C","precipitation":"mm","weather_code":"wmo code"},
 "current":{"time":"2026-09-10T13:15","interval":900,
            "temperature_2m":29.0,"relative_humidity_2m":66,
            "precipitation":0.10,"weather_code":51,"wind_speed_10m":5.7}}
```

Trois éléments que le code n'exploite pas :

- `current_units` / `daily_units` — l'API déclare ses unités ; Wourri les suppose.
- **Coordonnées recalées** : on envoie `7.6833/-5.0331`, l'API répond
  `7.6977/-5.0553` (~2,5 km, alignement sur la grille du modèle). Et `elevation: 363.0`.
- `interval: 900` — la fenêtre de la mesure courante. Point central de [M-07](#m-07).

### 12.2 La chaîne exécutée sur ces données — [PROUVÉ]

```
dict pivot     -> {"temperature":29.0, "humidity":66, "precipitation":0.1,
                   "weather_code":51, "weather_description":"Bruine légère", ...}
classify_meteo -> pluie_legere
BAM  -> Bouake kɔnɔ sanji fɛrɛn bɛ na. Sɛnɛ daminɛ waati ɲuman ye sisan ye.
FR   -> Légère pluie sur Bouake. C'est un bon moment pour commencer les semis.

prévision J+1
FR   -> Demain — Légère pluie sur Bouake. C'est un bon moment pour commencer
        les semis. Prévision : 22–27°C, probabilité de pluie 83%.
```

La chaîne fonctionne de bout en bout.

---

## 13. Constats

Classés par gravité opérationnelle.

### M-01
**La résolution de ville casse sur les accents** — [PROUVÉ] · **critique**

`IVORIAN_CITIES` est incohérent : certaines clés sont accentuées (`Séguéla`,
`Odienné`, `Soubré`, `Bouaflé`), d'autres non (`Bouake`, `Korhogo`).
Et `get_city()` ne normalise pas les diacritiques.

```
get_city('Bouake')  -> Bouake        get_city('Bouaké')  -> None
get_city('Séguéla') -> Séguéla       get_city('Seguela') -> None

detect_city('je suis a Bouake')      -> Bouake
detect_city('je suis a Bouaké')      -> None   # orthographe correcte, échec
detect_city('je cultive a Seguela')  -> None   # sans accent, échec
```

Un utilisateur écrivant correctement **Bouaké** — 2ᵉ ville du pays — n'obtient
aucune météo.

**Plus grave** : le routeur démo déclare `city: str = "Bouaké"` **avec accent**
(`app/routers/demo.py`) et le répète en fallback `body.city.strip() or "Bouaké"`.
Toute requête démo sans ville explicite part donc avec une ville introuvable →
`weather_data = None`. C'est la surface exposée à la Console (ADR-0032).

**Piste** : `strip_tones()` (`app/services/nlu/concept_extractor.py`) fait déjà
exactement cette normalisation pour le bambara. Le mécanisme existe, il n'est pas
appliqué aux villes.

### M-06
**Le chat lit la mesure instantanée au lieu du cumul journalier** — [PROUVÉ] · **critique**

Dans la même réponse API, les deux blocs se contredisent — et ce n'est pas une
anomalie, c'est leur nature :

| Source | Valeurs | Ce que Wourri en tire |
|---|---|---|
| `current` (13:15) — **seul lu par le chat** | code 51, precip 0,10 mm | `pluie_legere` → « bon moment pour commencer les semis » |
| `daily[0]` — journée entière | code **95**, precip **12,60 mm**, proba **94 %** | `orage` → « Mettez à l'abri vos grains et affaires immédiatement ! » |

Messages **opposés**, même journée, même réponse API. Un agriculteur qui interroge
Wourri pendant une accalmie s'entend conseiller de semer, alors que 12,6 mm et un
orage sont annoncés.

**La donnée nécessaire est déjà récupérée puis jetée** :
`get_weather_forecast_tomorrow` appelle `forecast_days=2` et ne lit que l'index
`[1]` (`weather.py:184`). L'index 0 — aujourd'hui — est dans la réponse et n'est
jamais utilisé.

### M-10
**Humidité et vent n'atteignent jamais la voie dioula** — [PROUVÉ] · **important**

`classify_meteo(temperature, precipitation, weather_code)` ne prend que 3 paramètres
(`weather_conditions.py:87`). Recherche sur tout `app/` : `humidity` et `wind_speed`
ne sont lus que dans `deepseek.py:52` et `:54` (bloc de prompt) et dans la réponse
REST `WeatherData`.

Conséquence : **2 des 5 champs récupérés n'influencent en rien le message dioula.**

L'humidité relative est pourtant un signal agronomique de premier plan en zone
forestière — pression mildiou, séchage post-récolte, conservation des grains.
À 66 % comme à 95 %, l'agriculteur entend exactement la même phrase.

### M-11
**Le message dioula ne contient aucun nombre** — [PROUVÉ] · **important**

Sur la prévision J+1, `temperature_min` et `precipitation_probability` alimentent
**uniquement le texte français** (`meteo_injector.py:126-131`). Le `bam` sort de
`condition.bam_template.format(city=city_name)` — aucune valeur numérique n'y entre.

L'agriculteur qui écoute en dioula — le mode par défaut, celui des utilisateurs
peu alphabétisés — n'entend jamais « 83 % de probabilité » ni « 22 à 27 degrés ».
Il entend une phrase qualitative parmi six.

Ce n'est pas un bug : c'est la conséquence directe d'ADR-0014. Mais cela signifie
que **le facteur limitant du service météo n'est pas la précision de la donnée,
c'est le nombre de phrases dioula validées.** Enrichir la source météo sans
enrichir le corpus de phrases n'améliorerait rien pour l'auditeur dioula.

### M-07
**Les mêmes seuils sont appliqués à deux grandeurs non comparables** — [PROUVÉ] · **important**

`classify_meteo` est appelée avec les **mêmes seuils** (`> 5 mm`, `> 0 mm`) depuis
deux endroits :

- `build_meteo_bambara` → `weather_data["precipitation"]` = valeur **courante**,
  fenêtre courte (`interval: 900`) ;
- `build_meteo_prevision` → `forecast["precipitation_mm"]` = `precipitation_sum`
  = **cumul journalier**.

5 mm sur un quart d'heure est une averse violente ; 5 mm sur une journée est une
pluie modérée. Le seuil ne peut pas être juste pour les deux.

Borne exacte mesurée :

```
precip = 4.9  ->  pluie_legere
precip = 5.0  ->  pluie_legere     # "> 5" strict
precip = 5.1  ->  grosse_pluie
```

La prévision du 2026-09-11 était à **exactement 5,00 mm** → classée `pluie_legere`.
À 0,01 mm près, le message bascule.

### M-02
**Le brouillard est annoncé comme un ciel dégagé** — [LU] · **moyen**

Les codes WMO **45** et **48** (brouillard, brouillard givrant) sont mappés dans
`WEATHER_CODES`, mais aucun prédicat de `classify_meteo` ne les capture :
ni `>= 95`, ni `>= 61`, ni `>= 51`, ni `== 3`, ni `temp > 33` → ils tombent sur
`degage`.

L'agriculteur entend `tile bɛ ɲɛ` (« le soleil est clair ») un matin de brouillard.
Le brouillard matinal est fréquent en zone forestière et pertinent agronomiquement.

### M-05
**Couverture météo du corpus : 4 entrées sur 197** — [PROUVÉ] · **moyen**

Seules `salutation_matin_001`, `salutation_midi_001`, `salutation_soir_001` et
`salutation_nuit_001` portent les tags `{{METEO_CONTEXTUEL}}` / `{{METEO_FR}}`.

Aucun conseil agricole n'a accès à la météo réelle — y compris les 26 entrées
`DIAGNOSTIC_PROBLEME` et les 20 de `QUESTION_IRRIGATION`, où la pluie est
pourtant déterminante.

### M-04
**Écart sémantique FR / dioula sur la prévision** — [LU] · **moyen**

La docstring de `build_meteo_prevision` le dit franchement : les templates dioula
sont au **présent** (`sanji bɛ na` = « la pluie vient »). L'audio dioula décrit donc
demain **sans le marqueur `sini`**, alors que le français dit explicitement
« Demain — ».

Dette tracée #355 T5/T6, en attente d'un locuteur natif. C'est la bonne décision au
regard d'ADR-0014, mais l'écart est actif en production.

### M-03
**`advice` est calculé et jeté** — [PROUVÉ] · **moyen**

Produit à `weather.py:135`, il n'est relu dans aucun autre fichier de `app/`.
Il ne sort que par `/api/weather/{city}`, que le serveur WhatsApp n'appelle jamais
— vérifié par recherche : zéro occurrence de « weather » ou « meteo » dans
`whatsapp-server/lib/` et `app-baileys.js`.

Cette route n'est même pas instrumentée : `_MONITORED_PREFIXES` couvre `/api/chat`,
`/api/asr`, `/api/stt`, `/api/tts` — pas `/api/weather`.

### M-12
**La météo est appelée à chaque requête chat** — [LU] · **faible**

`chat_service.py:94-96` appelle `get_weather(city)` pour 100 % des requêtes,
y compris en anglais ou pour « comment stocker mon maïs ». Le cache 15 min absorbe
l'essentiel, mais le premier appel de chaque fenêtre coûte jusqu'à 5 s de latence
sur le chemin critique, pour une donnée souvent inutilisée.

### M-08
**Zone morte de température entre 20 et 30 °C** — [PROUVÉ] · **latent**

```
18 °C -> "... Température fraîche. Bonnes conditions pour les cultures maraîchères."
20 °C -> (aucun conseil température)
25 °C -> (aucun)
29 °C -> (aucun)
30 °C -> (aucun)
31 °C -> "... Température chaude. Protégez les jeunes plants..."
36 °C -> "... Chaleur intense. Travaillez tôt le matin..."
```

`TEMP_ADVICE_FR` teste `>35`, `>30`, `<20` — l'intervalle [20, 30] ne déclenche rien.
C'est la plage la plus fréquente en Côte d'Ivoire.

Impact limité aujourd'hui puisque `advice` n'atteint jamais l'agriculteur (M-03),
mais le trou est là si cette branche est rebranchée.

### M-09
**Couverture de tests météo : 23 tests** — [PROUVÉ] · **point positif**

- `tests/unit/test_meteo_injector.py` — les 6 conditions une par une, les 3 cas
  d'accord de liste, les 4 combinaisons de tags, l'exception calendrier, et 7 tests
  dédiés à la prévision dont
  `test_build_prevision_precip_mm_pilote_grosse_pluie_pas_la_proba` et
  `test_build_prevision_tolere_valeurs_null_openmeteo`.
- `tests/unit/test_meteo_responder.py` — 7 tests : aiguillage `TEMPS_DEMAIN`,
  indisponibilité, synthèse audio.

C'est solide — et c'est ce qui rend M-06 et M-07 d'autant plus notables : les tests
valident fidèlement une logique dont **l'entrée** est mal choisie. Aucun test ne
demande si `current.precipitation` est la bonne grandeur à donner à `classify_meteo`.

---

## 14. Tableau récapitulatif

| ID | Constat | Preuve | Gravité |
|---|---|---|---|
| [M-01](#m-01) | Résolution de ville cassée sur les accents ; défaut démo introuvable | PROUVÉ | critique |
| [M-06](#m-06) | Le chat lit `current` au lieu du cumul journalier | PROUVÉ | critique |
| [M-10](#m-10) | Humidité et vent n'atteignent jamais la voie dioula | PROUVÉ | important |
| [M-11](#m-11) | Le message dioula ne contient aucun nombre | PROUVÉ | important |
| [M-07](#m-07) | Mêmes seuils mm appliqués à deux fenêtres temporelles | PROUVÉ | important |
| [M-02](#m-02) | Brouillard (codes 45/48) classé `degage` | LU | moyen |
| [M-05](#m-05) | 4 entrées corpus sur 197 exposées à la météo | PROUVÉ | moyen |
| [M-04](#m-04) | Prévision dioula au présent, sans `sini` | LU | moyen |
| [M-03](#m-03) | `advice` calculé et jamais lu | PROUVÉ | moyen |
| [M-12](#m-12) | Météo appelée à chaque requête chat | LU | faible |
| [M-08](#m-08) | Zone morte de conseil entre 20 et 30 °C | PROUVÉ | latent |
| [M-09](#m-09) | Couverture de tests météo : 23 tests | PROUVÉ | positif |

---

## 15. Journal des trouvailles

| Date | Ajout | Statut |
|---|---|---|
| 2026-09-10 | Création — chaîne complète, M-01 à M-09 | établi |
| 2026-09-10 | M-10, M-11, M-12 — analyse de l'usage réel des champs reçus (§6) | établi |

> **Règle** : toute nouvelle trouvaille est ajoutée avec son niveau de preuve et
> une ligne dans ce journal. Un constat marqué [OBSERVÉ] doit être promu en
> [PROUVÉ] ou retiré avant d'engager un correctif.

---

## Références

- [ADR-0014](adr/0014-promotion-corpus-v3-dioula-ci.md) — validation native du dioula
- [ADR-0028](adr/0028-refonte-qualite-ivr-seuils-semantiques.md) — seuils IVR
- [ADR-0032](adr/0032-exposition-etroite-moteur-demo.md) — exposition démo
- Issue #355 — prévision météo « demain » en dioula
- Issue #356 — source de vérité unique pour les textes et seuils météo
