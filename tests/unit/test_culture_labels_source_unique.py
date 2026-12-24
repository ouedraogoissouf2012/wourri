"""#531 et #679 : une seule source pour les labels français des concepts.

`CULTURE_LABELS` vivait en DEUX copies — `app/services/nlu/sentence_builder.py` (24 entrées)
et `app/services/chat/nlu_preprocessor.py` (23) — qui avaient déjà divergé. La divergence
portait exactement sur `CULTURE_SORGHO`, un concept qui n'existe pas dans
`dictionnaires/nlu_concepts.json` : son label était donc inatteignable, et les deux tables
pouvaient dériver encore sans que rien ne le signale. `docs/constraints.md` §1.2 interdit
par ailleurs le codage en dur de données métier.

Ce qui casse en silence ici : deux tables qui s'écartent (le même concept nommé
différemment selon le chemin), un label pour un concept que le NLU n'émet jamais, et —
dans l'autre sens — un concept du référentiel sans label, qui ferait tomber la phrase
française à un trou.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.data.calendrier_agricole import (
    CALENDRIER,
    NOMS_CULTURES_BAMBARA,
    NOMS_CULTURES_FR,
)
from app.services.chat import nlu_preprocessor
from app.services.nlu import sentence_builder
from app.services.nlu.concept_labels import ANIMAL_LABELS, CULTURE_LABELS

RACINE = Path(__file__).resolve().parents[2]
CONCEPTS = json.loads((RACINE / "dictionnaires" / "nlu_concepts.json").read_text(encoding="utf-8"))

# Les 23 labels servis AVANT cette correction, hors `CULTURE_SORGHO`. Épinglés à la main :
# si la règle de dérivation change un seul libellé, c'est une phrase française servie à un
# agriculteur qui change — ce test doit le dire, pas s'adapter.
LABELS_ATTENDUS = {
    "CULTURE_RIZ": "riz",
    "CULTURE_MAIS": "maïs",
    "CULTURE_MIL": "mil",
    "CULTURE_ARACHIDE": "arachide",
    "CULTURE_IGNAME": "igname",
    "CULTURE_MANIOC": "manioc",
    "CULTURE_HARICOT": "haricot",
    "CULTURE_COTON": "coton",
    "CULTURE_SESAME": "sésame",
    "CULTURE_BANANE": "banane",
    "CULTURE_TOMATE": "tomate",
    "CULTURE_OIGNON": "oignon",
    "CULTURE_PATATE": "patate douce",
    "CULTURE_GOMBO": "gombo",
    "CULTURE_CACAO": "cacao",
    "CULTURE_CAFE": "café",
    "CULTURE_ANANAS": "ananas",
    "CULTURE_MANGUE": "mangue",
    "CULTURE_AGRUMES": "agrumes",
    "CULTURE_NERE": "néré",
    "CULTURE_ANACARDE": "anacarde",
    "CULTURE_PALMIER_HUILE": "palmier à huile",
    "CULTURE_HEVEA": "hévéa",
}

# Les 6 libellés d'animaux du référentiel. Épinglés à la main pour la même raison.
ANIMAUX_ATTENDUS = {
    "ANIMAL_POULET": "poulets",
    "ANIMAL_BOVIN": "bovins",
    "ANIMAL_OVIN": "moutons",
    "ANIMAL_CAPRIN": "chèvres",
    "ANIMAL_PORC": "porcs",
    "ANIMAL_POISSON": "poissons",
}


# ------------------------------------------------------------------ source unique


def test_les_deux_appelants_lisent_LA_MEME_table():
    """Le même objet, pas deux tables égales : une égalité se perd au premier ajout
    fait d'un seul côté, ce qui est exactement ce qui s'est produit."""
    assert sentence_builder.CULTURE_LABELS is CULTURE_LABELS
    assert nlu_preprocessor.CULTURE_LABELS is CULTURE_LABELS


def test_la_table_est_derivee_du_referentiel_sans_rien_coder_en_dur():
    """Un concept CULTURE_* du référentiel = une entrée, exactement. Dans un sens, un
    label pour un concept jamais émis est du code mort ; dans l'autre, un concept sans
    label laisse un trou dans la phrase envoyée à DeepSeek."""
    du_referentiel = {c for c in CONCEPTS["concepts"] if c.startswith("CULTURE_")}

    assert set(CULTURE_LABELS) == du_referentiel


def test_les_labels_servis_sont_inchanges():
    assert CULTURE_LABELS == LABELS_ATTENDUS


def test_un_label_long_est_reduit_a_sa_premiere_designation():
    """`label_fr` nomme le concept pour un humain, avec ses synonymes. Une phrase
    française n'en veut qu'un : « champ de mil », pas « champ de mil / sorgho / fonio »."""
    assert CONCEPTS["concepts"]["CULTURE_MIL"]["label_fr"] == "mil / sorgho / fonio"
    assert CULTURE_LABELS["CULTURE_MIL"] == "mil"
    assert CONCEPTS["concepts"]["CULTURE_AGRUMES"]["label_fr"] == "agrumes (citron, lime, orange)"
    assert CULTURE_LABELS["CULTURE_AGRUMES"] == "agrumes"


def test_la_table_ne_peut_pas_etre_modifiee_par_un_appelant():
    """Une table de référence partagée par deux chemins : une écriture de l'un
    changerait l'autre, à distance et sans trace."""
    with pytest.raises(TypeError):
        CULTURE_LABELS["CULTURE_RIZ"] = "autre chose"  # type: ignore[index]


# ------------------------------------------------------------------ le sorgho


def test_le_sorgho_est_classe_sous_CULTURE_MIL_pas_dans_un_concept_a_lui():
    """Statué, et déjà statué avant cette PR : le sorgho est groupé avec le mil et le
    fonio — choix intentionnel du projet (note du corpus, et commentaire de
    tests/unit/test_chat_service.py:203-207). `keninge` est validé (An ka Taa)."""
    mil = CONCEPTS["concepts"]["CULTURE_MIL"]

    assert "CULTURE_SORGHO" not in CONCEPTS["concepts"]
    assert "keninge" in mil["keywords"]
    assert "sorgho" in mil["keywords"]
    assert "keninge=sorgho validé" in mil["note"]


def test_plus_aucune_trace_du_concept_fantome_CULTURE_SORGHO():
    """Son label, son calendrier et ses deux noms étaient inatteignables : le NLU
    n'émet jamais ce concept, et aucune zone agricole ne le liste."""
    assert "CULTURE_SORGHO" not in CULTURE_LABELS
    assert "CULTURE_SORGHO" not in CALENDRIER
    assert "CULTURE_SORGHO" not in NOMS_CULTURES_BAMBARA
    assert "CULTURE_SORGHO" not in NOMS_CULTURES_FR


def test_le_calendrier_du_mil_porte_bien_le_cycle_qui_etait_duplique():
    """Rien n'est perdu : le calendrier `CULTURE_SORGHO` supprimé était identique,
    valeur pour valeur, à celui de `CULTURE_MIL` — qui est le concept réellement émis."""
    assert CALENDRIER["CULTURE_MIL"] == {
        "plantation": [6, 7],
        "entretien": [7, 8, 9],
        "recolte": [10, 11],
        "repos": [12, 1, 2, 3, 4, 5],
    }


def test_le_nom_dioula_du_sorgho_reste_dans_le_referentiel():
    """`keninge` n'est pas supprimé du projet : il reste un mot-clé VALIDÉ de
    CULTURE_MIL. Aucun contenu linguistique n'est perdu par cette PR."""
    assert "keninge" in CONCEPTS["concepts"]["CULTURE_MIL"]["keywords"]


# ------------------------------------------------------------------ les animaux (#679)
#
# Même duplication que les cultures, dans les deux mêmes fichiers, et déjà divergente :
# `sentence_builder` disait « poissons (pisciculture) » là où `nlu_preprocessor` disait
# « poissons ». Ce n'était PAS une question de contenu à trancher : le référentiel répond.


def test_les_deux_appelants_lisent_LA_MEME_table_d_animaux():
    assert sentence_builder.ANIMAL_LABELS is ANIMAL_LABELS
    assert nlu_preprocessor.ANIMAL_LABELS is ANIMAL_LABELS


def test_la_table_des_animaux_est_derivee_du_referentiel():
    du_referentiel = {c for c in CONCEPTS["concepts"] if c.startswith("ANIMAL_")}

    assert set(ANIMAL_LABELS) == du_referentiel
    assert ANIMAL_LABELS == ANIMAUX_ATTENDUS


def test_la_pisciculture_est_un_MOT_CLE_pas_un_libelle():
    """Le point qui tranche #679, et il était déjà écrit dans le référentiel : le libellé
    d'`ANIMAL_POISSON` est « poissons », et « pisciculture » est l'un des mots que
    l'agriculteur peut prononcer. Mettre le mot-clé entre parenthèses DANS le libellé
    faisait dire au moteur « un élevage de poissons (pisciculture) »."""
    poisson = CONCEPTS["concepts"]["ANIMAL_POISSON"]

    assert poisson["label_fr"] == "poissons"
    assert "pisciculture" in poisson["keywords"]


def test_la_table_des_animaux_ne_peut_pas_etre_modifiee_par_un_appelant():
    with pytest.raises(TypeError):
        ANIMAL_LABELS["ANIMAL_BOVIN"] = "autre chose"  # type: ignore[index]


def test_la_phrase_francaise_ne_parle_plus_de_pisciculture():
    constructeur = sentence_builder.SentenceBuilder()

    phrase = constructeur.build("CONSEIL_PRODUCTION", {"ANIMAL_POISSON": 1.0}, {})

    assert "poissons" in phrase
    assert "pisciculture" not in phrase


def test_le_contexte_deepseek_nomme_toujours_l_animal():
    enrichi = nlu_preprocessor.enrich_for_deepseek("Que faire ?", {"ANIMAL_BOVIN": 1.0})

    assert enrichi.startswith("[Paysan cultive: bovins] ")


# ------------------------------------------------------------------ les appelants


def test_la_phrase_francaise_nomme_toujours_la_culture():
    constructeur = sentence_builder.SentenceBuilder()

    phrase = constructeur.build("CONSEIL_PRODUCTION", {"CULTURE_MAIS": 1.0}, {})

    assert "maïs" in phrase


def test_le_contexte_deepseek_nomme_toujours_la_culture():
    enrichi = nlu_preprocessor.enrich_for_deepseek("Quand planter ?", {"CULTURE_MIL": 1.0})

    assert enrichi.startswith("[Paysan cultive: mil] ")
