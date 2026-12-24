"""Reconstruction du NLU baoulé depuis l'atelier (scripts/reconstruire_nlu_baoule.py, #642).

La recette n'existait que dans un corps de PR, et le téléchargement se faisait par un
`curl` tapé à la main : trois pièges, tous silencieux. Ce que ces tests tiennent, c'est
que les trois ont disparu AVEC le fichier intermédiaire —

- un corps d'erreur ne peut plus être enregistré puis relu comme « aucune entrée » :
  un code HTTP arrête la reconstruction, avec le corps du serveur cité ;
- il n'y a plus de fichier à périmer : les validations vont au build EN MÉMOIRE ;
- `language=bci` est nommé à chaque appel, et la réponse est vérifiée : un export d'une
  autre langue (le joker « * » d'un compte admin, #637) arrête tout.

Aucun appel réseau : l'ouvreur de session et le build sont des doubles.
"""
from __future__ import annotations

import io
import json
import urllib.error

import pytest

from scripts import baoule_nlu_build as build
from scripts import reconstruire_nlu_baoule as rec

MOTS = {"language": "bci", "kind": "mot_cle", "count": 2, "entries": [
    {"status": "admin_accepted", "text_local": "kakao", "meta": {"concept_nlu": "CULTURE_CACAO"}},
    {"status": "bronze", "text_local": "lua", "meta": {"concept_nlu": "ACTION_PLANTER"}},
]}
PAIRES = {"language": "bci", "kind": "paire_qr", "count": 1, "entries": [
    {"status": "admin_accepted", "text_local": "?", "meta": {"external_id": "paire_qr:paire:q:a"}},
]}


class OpenerFactice:
    """Double de l'ouvreur rendu par `connexion()` : il note les URL demandées."""

    def __init__(self, par_kind):
        self.par_kind = par_kind
        self.urls = []

    def open(self, url, timeout=None):  # noqa: A003 — même nom que urllib
        self.urls.append(url)
        kind = next((k for k in rec.KINDS if f"kind={k}" in url), None)
        reponse = self.par_kind[kind]
        if isinstance(reponse, Exception):
            raise reponse
        return io.BytesIO(json.dumps(reponse).encode("utf-8"))


def erreur_http(code, corps=""):
    return urllib.error.HTTPError(
        "http://atelier/tasks/validations", code, "refus", {},
        io.BytesIO(corps.encode("utf-8")),
    )


@pytest.fixture
def compte_de_langue(monkeypatch):
    monkeypatch.setenv("LQE_USER_BCI", "esse")
    monkeypatch.setenv("LQE_PASSWORD_BCI", "x" * 12)


def brancher(monkeypatch, opener):
    """Branche l'ouvreur et capture ce que le build reçoit, sans rien construire."""
    recu = {}
    monkeypatch.setattr(rec, "connexion", lambda *a, **k: opener)
    monkeypatch.setattr(rec.build, "main", lambda argv=None, **kw: recu.update(argv=argv, **kw))
    return recu


# ------------------------------------------------------------------ ce qui est demandé


def test_les_deux_validations_sont_demandees_avec_la_langue_nommee(monkeypatch, compte_de_langue):
    """`language` nommé à chaque appel : sans lui, la session admin porte le joker « * »
    et la route répond 200 avec zéro entrée, en silence (#637)."""
    opener = OpenerFactice({"mot_cle": MOTS, "paire_qr": PAIRES})
    brancher(monkeypatch, opener)

    assert rec.main(["dictee.zip", "--atelier", "http://atelier"]) == 0

    assert len(opener.urls) == 2
    for kind, url in zip(rec.KINDS, opener.urls):
        assert f"kind={kind}" in url
        assert "language=bci" in url


def test_les_validations_vont_au_build_en_memoire(monkeypatch, compte_de_langue, tmp_path):
    """Le piège nº 2 — un export périmé d'un run précédent, construit en silence —
    n'est attrapable par aucune garde lisant un fichier. Il disparaît avec le fichier."""
    recu = brancher(monkeypatch, OpenerFactice({"mot_cle": MOTS, "paire_qr": PAIRES}))
    monkeypatch.chdir(tmp_path)

    rec.main(["dictee.zip", "--atelier", "http://atelier", "--out", str(tmp_path / "out")])

    assert recu["validations"] == {"mot_cle": MOTS, "paire_qr": PAIRES}
    assert recu["argv"] == ["dictee.zip", "--out", str(tmp_path / "out")]
    # aucun fichier intermédiaire écrit en chemin
    assert list(tmp_path.iterdir()) == []


def test_le_build_lit_exactement_les_deux_clefs_que_le_script_envoie():
    """Contrat entre les deux scripts : si les noms cessaient de s'accorder, le build
    tournerait en silence sans l'une de ses deux sources obligatoires."""
    for manquante in rec.KINDS:
        envoyees = {k: dict(entries=[]) for k in rec.KINDS if k != manquante}
        with pytest.raises(KeyError, match=manquante):
            build.main(["export-inexistant.zip"], validations=envoyees)


# ------------------------------------------------------------------ ce qui arrête tout


def test_un_code_http_arrete_la_reconstruction_et_cite_le_serveur(monkeypatch, compte_de_langue):
    """Piège nº 1 : `curl -s` sans `-f` sortait en 0 et écrivait le corps de l'erreur
    dans le fichier ; `accepted()` en tirait `[]` et le build tournait à zéro entrée."""
    corps = '{"detail":{"kind":"inconnus","attendus":["mot_cle","paire_qr"]}}'
    recu = brancher(monkeypatch, OpenerFactice(
        {"mot_cle": MOTS, "paire_qr": erreur_http(400, corps)}))

    with pytest.raises(rec.EchecReconstruction) as exc:
        rec.main(["dictee.zip", "--atelier", "http://atelier"])

    assert "400" in str(exc.value)
    assert "attendus" in str(exc.value)  # le corps du serveur, cité tel quel
    assert recu == {}  # rien n'a été construit


def test_une_langue_autre_que_demandee_arrete_la_reconstruction(monkeypatch, compte_de_langue):
    """Le cas #637 : la route répond 200 en servant le joker « * » de l'admin. Construire
    là-dessus écrirait un corpus amputé sans aucun message."""
    joker = dict(MOTS, language="*")
    recu = brancher(monkeypatch, OpenerFactice({"mot_cle": joker, "paire_qr": PAIRES}))

    with pytest.raises(rec.EchecReconstruction, match='language = "\\*"'):
        rec.main(["dictee.zip", "--atelier", "http://atelier"])

    assert recu == {}


def test_une_reponse_sans_liste_entries_arrete_la_reconstruction(monkeypatch, compte_de_langue):
    sans = {"language": "bci", "kind": "mot_cle", "detail": "language_required"}
    recu = brancher(monkeypatch, OpenerFactice({"mot_cle": sans, "paire_qr": PAIRES}))

    with pytest.raises(rec.EchecReconstruction, match="entries"):
        rec.main(["dictee.zip", "--atelier", "http://atelier"])

    assert recu == {}


def test_zero_entree_arrete_avant_tout_build(monkeypatch, compte_de_langue):
    """Le dégât du piège nº 1 : un build à zéro entrée écrit un corpus amputé sans un mot."""
    vide = dict(MOTS, count=0, entries=[])
    recu = brancher(monkeypatch, OpenerFactice({"mot_cle": vide, "paire_qr": PAIRES}))

    with pytest.raises(rec.EchecReconstruction, match="aucune entrée"):
        rec.main(["dictee.zip", "--atelier", "http://atelier"])

    assert recu == {}


def test_atelier_injoignable_dit_pourquoi(monkeypatch, compte_de_langue):
    recu = brancher(monkeypatch, OpenerFactice(
        {"mot_cle": urllib.error.URLError("connexion refusée"), "paire_qr": PAIRES}))

    with pytest.raises(rec.EchecReconstruction, match="injoignable"):
        rec.main(["dictee.zip", "--atelier", "http://atelier"])

    assert recu == {}


# ------------------------------------------------------------------ configuration


def test_identifiants_du_compte_de_langue_exiges(monkeypatch):
    monkeypatch.delenv("LQE_USER_BCI", raising=False)
    monkeypatch.delenv("LQE_PASSWORD_BCI", raising=False)

    with pytest.raises(rec.EchecReconstruction, match="identifiants"):
        rec.main(["dictee.zip", "--atelier", "http://atelier"])


def test_url_de_l_atelier_exigee(monkeypatch, compte_de_langue):
    monkeypatch.delenv("LQE_URL", raising=False)

    with pytest.raises(rec.EchecReconstruction, match="URL de l'atelier"):
        rec.main(["dictee.zip"])


def test_l_echec_de_connexion_remonte_sous_le_meme_type(monkeypatch, compte_de_langue):
    """`connexion()` lève EchecConstruction ; le point d'entrée n'attrape qu'un type."""
    from scripts.construire_messages_systeme import EchecConstruction

    def refuse(*a, **k):
        raise EchecConstruction("connexion à l'atelier refusée (401)")

    monkeypatch.setattr(rec, "connexion", refuse)
    assert issubclass(rec.EchecReconstruction, EchecConstruction)
    with pytest.raises(EchecConstruction, match="401"):
        rec.main(["dictee.zip", "--atelier", "http://atelier"])
