"""#463 — le pont vers le corpus du moteur ne peut pas écrire, et doit le RESTER.

Le critère d'acceptation de P1 demandait « le pont est strictement lecture seule (**test** :
aucune écriture possible vers le corpus moteur) ». Le pont l'était — `pg_catalog.py` ne
contient que des `SELECT` — mais aucun test ne le verrouillait : la propriété reposait sur
une relecture de code. Rien n'empêchait un futur `UPDATE corpus_entries` d'entrer là avec
une CI verte.

Une propriété non testée est vraie aujourd'hui, pas tenue.

Trois couches, dans cet ordre d'importance :

1. **structurelle** — aucun verbe d'écriture SQL dans le code d'un pont, où qu'il soit
   placé. C'est la couche qui tient contre l'écriture que personne n'a imaginée : elle ne
   cherche pas un appel précis, elle refuse le vocabulaire ;
2. **comportementale** — le pont réel, exercé contre un vrai `corpus_entries`, laisse la
   table rigoureusement intacte ;
3. **la découverte elle-même** — un sélecteur structurel qui ne trouve plus rien laisse
   tout passer en silence. Celle-ci échoue si elle perd les ponts de vue.

Les ponts sont **découverts**, jamais listés : un troisième pont est couvert d'office.
"""
from __future__ import annotations

import ast
import hashlib
from pathlib import Path

import pytest

from app.db import get_conn
from app.services.pg_catalog import PgCorpusCatalog

SERVICES = Path(__file__).resolve().parents[1] / "app" / "services"

# Les verbes qui écrivent. `SELECT` n'y est pas, `WITH` non plus (une CTE de lecture est
# légitime) — mais un `INSERT` dans une CTE serait attrapé par son propre verbe.
VERBES_ECRITURE = (
    "INSERT", "UPDATE", "DELETE", "DROP", "TRUNCATE", "ALTER",
    "CREATE", "GRANT", "REVOKE", "MERGE", "COPY", "REPLACE", "UPSERT",
)

# Un pont est reconnu à son CONTRAT (`ConceptCatalog`), pas à son nom : une classe qui
# expose `list_concepts` et `get_concept` est un pont, quel que soit le fichier.
_METHODES_DU_CONTRAT = {"list_concepts", "get_concept"}


def _docstrings(arbre: ast.AST) -> set[int]:
    """Les `lineno` des docstrings : elles parlent d'écriture sans en faire."""
    out: set[int] = set()
    for noeud in ast.walk(arbre):
        if isinstance(noeud, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            corps = getattr(noeud, "body", None)
            if corps and isinstance(corps[0], ast.Expr) and isinstance(corps[0].value, ast.Constant) \
                    and isinstance(corps[0].value.value, str):
                out.add(corps[0].value.lineno)
    return out


def _est_un_pont(arbre: ast.Module) -> bool:
    for noeud in arbre.body:
        if isinstance(noeud, ast.ClassDef):
            methodes = {n.name for n in noeud.body if isinstance(n, ast.FunctionDef)}
            if _METHODES_DU_CONTRAT <= methodes:
                return True
    return False


def ponts() -> list[tuple[str, ast.Module, set[int]]]:
    """(nom du fichier, AST, lignes de docstrings) pour chaque pont trouvé."""
    out = []
    for fichier in sorted(SERVICES.glob("*.py")):
        arbre = ast.parse(fichier.read_text(encoding="utf-8"))
        if _est_un_pont(arbre):
            out.append((fichier.name, arbre, _docstrings(arbre)))
    return out


# ------------------------------------------------------------------ 3. la découverte


def test_la_decouverte_trouve_bien_les_ponts():
    """Garde-fou du garde-fou : un sélecteur qui ne trouve rien ne refuse rien. Si les
    méthodes du contrat sont renommées, ce test tombe au lieu de laisser passer."""
    noms = {nom for nom, _, _ in ponts()}

    assert "pg_catalog.py" in noms, "le pont vers le corpus du moteur n'est plus reconnu"
    assert "nlu_catalog.py" in noms, "le pont vers les concepts NLU n'est plus reconnu"


# ------------------------------------------------------------------ 1. structurelle


@pytest.mark.parametrize("nom", [n for n, _, _ in ponts()])
def test_aucun_verbe_d_ecriture_dans_un_pont(nom):
    """Refuse le VOCABULAIRE de l'écriture, pas un appel précis : c'est ce qui tient
    contre l'`UPDATE` que personne n'a encore écrit, où qu'il soit placé — constante,
    f-string, fonction d'aide."""
    _, arbre, lignes_doc = next((a, b, c) for a, b, c in ponts() if a == nom)

    fautes = []
    for noeud in ast.walk(arbre):
        if not (isinstance(noeud, ast.Constant) and isinstance(noeud.value, str)):
            continue
        if noeud.lineno in lignes_doc:
            continue
        mots = set(noeud.value.upper().replace("(", " ").replace(")", " ").split())
        for verbe in VERBES_ECRITURE:
            if verbe in mots:
                fautes.append(f"ligne {noeud.lineno} : « {verbe} » dans {noeud.value[:70]!r}")

    assert not fautes, (
        f"{nom} est un pont LECTURE SEULE vers une table du moteur : il ne doit contenir "
        "aucun verbe d'écriture SQL.\n" + "\n".join(fautes)
    )


# ------------------------------------------------------------------ 2. comportementale


def _empreinte_du_corpus() -> tuple[int, str]:
    """(nombre de lignes, empreinte du contenu) de `public.corpus_entries`."""
    with get_conn() as conn:
        lignes = conn.execute(
            "SELECT id, intent, cultures, reponse_bambara, reponse_fr"
            " FROM public.corpus_entries ORDER BY id"
        ).fetchall()
    brut = "|".join(repr(ligne) for ligne in lignes)
    return len(lignes), hashlib.sha256(brut.encode("utf-8")).hexdigest()


def test_le_pont_laisse_le_corpus_du_moteur_intact(corpus):
    """Le pont réel, exercé pour de bon : aucune ligne ajoutée, retirée ni modifiée."""
    avant = _empreinte_du_corpus()
    pont = PgCorpusCatalog()

    concepts = pont.list_concepts()
    pont.get_concept("mais_conseil_001")
    pont.get_concept("concept_absent")

    assert concepts, "le pont n'a rien lu — le test ne prouverait rien"
    assert _empreinte_du_corpus() == avant, "le pont a modifié le corpus du moteur"


def test_le_pont_ne_cree_rien_quand_le_concept_est_absent(corpus):
    """Le cas qui crée des lignes par accident ailleurs : un `get` sur un identifiant
    inconnu ne doit rien insérer (pas de « upsert au passage »)."""
    avant = _empreinte_du_corpus()

    assert PgCorpusCatalog().get_concept("jamais_vu_001") is None

    assert _empreinte_du_corpus() == avant
