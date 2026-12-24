"""Labels français des concepts de culture — source unique (#531).

`CULTURE_LABELS` vivait en DEUX copies, `app/services/nlu/sentence_builder.py` (24 entrées)
et `app/services/chat/nlu_preprocessor.py` (23), qui avaient déjà divergé : la seule
différence était `CULTURE_SORGHO`, un concept absent de `dictionnaires/nlu_concepts.json`
— label inatteignable d'un côté, rien de l'autre, et aucun garde-fou pour empêcher la
prochaine dérive. `docs/constraints.md` §1.2 interdit par ailleurs le codage en dur de
données métier.

La table est désormais DÉRIVÉE du référentiel des concepts, qui portait déjà le libellé.

**Règle de dérivation** : le label court est la PREMIÈRE désignation de `label_fr`, avant
un « / » (synonymes : « mil / sorgho / fonio ») ou une parenthèse (« agrumes (citron,
lime, orange) »). `label_fr` nomme le concept pour un humain, avec ses synonymes ; les
deux appelants, eux, construisent une phrase française — « champ de maïs », « [Paysan
cultive: mil] » — où une liste de synonymes n'a pas sa place. Les 23 labels ainsi obtenus
sont EXACTEMENT ceux qui étaient codés en dur, ce que fige
`tests/unit/test_culture_labels_source_unique.py` en les épinglant un par un.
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


def _charger(chemin: Path) -> dict[str, str]:
    """{concept: label court} pour les CULTURE_*.

    Ne lève pas : le fichier manquant est une faute de déploiement, pas une raison
    d'empêcher l'API de démarrer (`app/main.py` tolère déjà son absence). La table est
    alors vide — la phrase française ne nomme plus la culture, et l'erreur est au journal.
    """
    try:
        data = json.loads(chemin.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        logger.error("[NLU] labels de culture indisponibles (%s) : %s", chemin, exc)
        return {}
    return {
        nom: label_court(donnees.get("label_fr") or nom)
        for nom, donnees in (data.get("concepts") or {}).items()
        if nom.startswith("CULTURE_") and isinstance(donnees, dict)
    }


# Lecture en lecture seule : la table est partagée par deux chemins du moteur, une
# écriture de l'un changerait l'autre à distance et sans trace.
CULTURE_LABELS: Mapping[str, str] = MappingProxyType(_charger(_CONCEPTS_PATH))
