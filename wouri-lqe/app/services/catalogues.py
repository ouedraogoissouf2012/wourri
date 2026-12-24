"""Registre des catalogues de concepts — SOURCE UNIQUE (ADR-0047).

Deux catalogues alimentent le MEME mecanisme : le corpus (phrases a traduire) et les
concepts NLU (mots a donner). Chacun est une implementation de `ConceptCatalog`, et
chacun correspond a un `kind` attendu du locuteur.

Le registre vivait dans `routers/assignments.py`, qui en avait besoin pour ASSIGNER.
`routers/ingest.py` en a besoin pour la reponse du locuteur (retrouver le concept et en
heriter l'intent et les cultures, #465) : il lui faut le lien dans l'autre sens,
`kind -> catalogue`. Deux copies du meme tableau divergeraient — on le centralise ici.

En ajouter un troisieme = une entree dans `CATALOGUES`, aucun ecran ni `if`-langue a
toucher.
"""
from __future__ import annotations

from app.services.catalog import ConceptCatalog
from app.services.nlu_catalog import NluConceptCatalog
from app.services.pg_catalog import PgCorpusCatalog

# nom du catalogue (API, ecran admin) -> (implementation, `kind` attendu du locuteur)
CATALOGUES: dict[str, tuple[type, str]] = {
    "corpus": (PgCorpusCatalog, "contenu"),
    "nlu": (NluConceptCatalog, "mot_cle"),
}


def par_nom(nom: str) -> tuple[ConceptCatalog, str] | None:
    """(catalogue, kind) pour un nom de catalogue ; None si le nom est inconnu."""
    choix = CATALOGUES.get((nom or "corpus").strip().lower())
    if choix is None:
        return None
    classe, kind = choix
    return classe(), kind


def par_kind(kind: str) -> ConceptCatalog | None:
    """Le catalogue qui sert ce `kind`, ou None s'il n'en a pas.

    Les `kind` de validation (ADR-0045) n'ont pas de catalogue : ce ne sont pas des
    concepts a produire, et l'appelant doit pouvoir s'en passer sans erreur."""
    attendu = (kind or "").strip()
    for classe, k in CATALOGUES.values():
        if k == attendu:
            return classe()
    return None
