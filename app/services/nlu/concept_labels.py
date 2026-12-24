"""Labels français des concepts — source unique (#531 pour les cultures, #679 pour les animaux).

`CULTURE_LABELS` et `ANIMAL_LABELS` vivaient en DEUX copies chacune,
`app/services/nlu/sentence_builder.py` et `app/services/chat/nlu_preprocessor.py`, et les
deux familles avaient déjà divergé :

- cultures : `CULTURE_SORGHO`, concept absent de `dictionnaires/nlu_concepts.json` — label
  inatteignable d'un côté, rien de l'autre (#531) ;
- animaux : `ANIMAL_POISSON` valait « poissons (pisciculture) » dans `sentence_builder` et
  « poissons » dans `nlu_preprocessor`. Le référentiel tranche : son libellé est
  « poissons », et « pisciculture » est un **mot-clé** — un mot que l'agriculteur peut
  prononcer, pas un nom à servir. La parenthèse faisait dire au moteur « un élevage de
  poissons (pisciculture) » (#679).

Dans les deux cas, aucun garde-fou n'empêchait la dérive suivante, et
`docs/constraints.md` §1.2 interdit par ailleurs le codage en dur de données métier.

Les tables sont désormais DÉRIVÉES du référentiel des concepts, qui portait déjà le libellé.

**Règle de dérivation** : le label court est la PREMIÈRE désignation de `label_fr`, avant
un « / » (synonymes : « mil / sorgho / fonio ») ou une parenthèse (« agrumes (citron,
lime, orange) »). `label_fr` nomme le concept pour un humain, avec ses synonymes ; les
deux appelants, eux, construisent une phrase française — « champ de maïs », « [Paysan
cultive: mil] » — où une liste de synonymes n'a pas sa place. Les 23 labels ainsi obtenus
sont EXACTEMENT ceux qui étaient codés en dur, ce que fige
`tests/unit/test_culture_labels_source_unique.py` en les épinglant un par un. Les 6 libellés
d'animaux du référentiel ne portent ni synonyme ni parenthèse : la règle y est sans effet,
et c'est bien « poissons » qu'elle rend.
"""
from __future__ import annotations

import json
import logging
from pathlib import Path
from types import MappingProxyType
from typing import Mapping

logger = logging.getLogger(__name__)

_CONCEPTS_PATH = Path(__file__).resolve().parents[3] / "dictionnaires" / "nlu_concepts.json"


def label_court(label_fr: str) -> str:
    """La première désignation d'un `label_fr`, sans ses synonymes ni sa parenthèse."""
    return (label_fr or "").split(" / ")[0].split(" (")[0].strip()


def _concepts(chemin: Path) -> dict:
    """Le référentiel des concepts, ou `{}` s'il est illisible.

    Ne lève pas : le fichier manquant est une faute de déploiement, pas une raison
    d'empêcher l'API de démarrer (`app/main.py` tolère déjà son absence). Les tables sont
    alors vides — la phrase française ne nomme plus ni la culture ni l'animal, et l'erreur
    est au journal.
    """
    try:
        return json.loads(chemin.read_text(encoding="utf-8")).get("concepts") or {}
    except (OSError, json.JSONDecodeError) as exc:
        logger.error("[NLU] labels de concept indisponibles (%s) : %s", chemin, exc)
        return {}


def _labels(concepts: dict, prefixe: str) -> dict[str, str]:
    """{concept: label court} pour les concepts dont le nom commence par `prefixe`."""
    return {
        nom: label_court(donnees.get("label_fr") or nom)
        for nom, donnees in concepts.items()
        if nom.startswith(prefixe) and isinstance(donnees, dict)
    }


# Le référentiel est lu UNE fois, les deux tables en sont dérivées.
_CONCEPTS = _concepts(_CONCEPTS_PATH)

# En lecture seule : chaque table est partagée par deux chemins du moteur, une écriture de
# l'un changerait l'autre à distance et sans trace.
CULTURE_LABELS: Mapping[str, str] = MappingProxyType(_labels(_CONCEPTS, "CULTURE_"))
ANIMAL_LABELS: Mapping[str, str] = MappingProxyType(_labels(_CONCEPTS, "ANIMAL_"))
