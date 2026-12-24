"""#659 : un envoi de fichier ne relit plus la file une fois par ligne.

Avec `skip_if_duplicate=True`, chaque `enqueue_improvement_task` passait par
`existing_fingerprints` → `list_all_tasks`, qui lit et décode TOUT le fichier pour une
seule ligne à ajouter. Un envoi de 500 lignes faisait 500 relectures complètes d'une file
qui grossit à chaque ajout : le coût croissait comme le produit (lignes × taille de la
file), et l'envoi prenait et relâchait le verrou 500 fois de suite — les décisions de
l'atelier s'intercalaient, mais chacune attendait la ligne en cours.

Ces tests mesurent la STRUCTURE, pas le temps : combien de lectures complètes et combien
de prises de premier niveau du verrou pour un envoi. Une mesure de durée serait vraie sur
un poste et fausse sur un autre ; celle-ci dit pourquoi.
"""
from __future__ import annotations

import json

import pytest

from app.data.lqe_languages import BAOULE_CODE
from app.services import baoule_provider as bp
from app.services import improvement_queue as q


@pytest.fixture
def chemin(tmp_path):
    return tmp_path / "tasks.jsonl"


def entrees(n, depart=0):
    """`n` entrées au format du provider baoulé. Aucun baoulé inventé : des repères
    numérotés, comme les tests existants du provider (« local A » / « fr A »)."""
    return [{"text_local": f"local {i}", "text_fr": f"fr {i}", "intent": "CONSEIL_PRODUCTION"}
            for i in range(depart, depart + n)]


def lignes(chemin):
    return [json.loads(l) for l in chemin.read_text(encoding="utf-8").splitlines() if l.strip()]


class Compteurs:
    """Lectures complètes de la file, et prises de PREMIER NIVEAU du verrou.

    Les prises imbriquées (`existing_fingerprints` relit sous le verrou déjà pris) ne
    comptent pas : ce qu'on mesure, c'est le nombre de fois où l'envoi rend la main et
    la reprend — ce que l'atelier subit."""

    def __init__(self, vrai):
        self.vrai = vrai
        self.lectures = 0
        self.prises = 0
        self.profondeur = 0

    # --- verrou
    def __enter__(self):
        if self.profondeur == 0:
            self.prises += 1
        self.profondeur += 1
        return self.vrai.__enter__()

    def __exit__(self, *args):
        self.profondeur -= 1
        return self.vrai.__exit__(*args)


@pytest.fixture
def compteurs(monkeypatch):
    c = Compteurs(q._VERROU)
    monkeypatch.setattr(q, "_VERROU", c)
    vraie_lecture = q.list_all_tasks

    def espion(**kw):
        c.lectures += 1
        return vraie_lecture(**kw)

    monkeypatch.setattr(q, "list_all_tasks", espion)
    return c


# ------------------------------------------------------------------ le coût


def test_un_envoi_ne_relit_la_file_qu_une_fois(chemin, compteurs):
    """Une seule relecture pour tout l'envoi. Avant : 50 lignes envoyées, 50 relectures
    complètes de la file — c'est le défaut que ce test ferme."""
    q.enqueue_improvement_tasks(
        [{"intent": e["intent"], "source": "provider_upload", "cultures": [],
          "excerpt": e["text_local"], "user_anon": "p",
          "extra": {"text_fr": e["text_fr"], "text_local": e["text_local"]}}
         for e in entrees(50)],
        language=BAOULE_CODE, path=chemin, skip_if_duplicate=True,
    )

    assert compteurs.lectures == 1
    assert compteurs.prises == 1
    assert len(lignes(chemin)) == 50


def test_l_envoi_du_provider_baoule_passe_par_le_lot(chemin, compteurs):
    """Le chemin réel : les quatre routes d'envoi de l'atelier baoulé y aboutissent
    (admin_baoule.py:126 et :142, provider_baoule.py:82 et :90)."""
    out = bp.ingest_baoule_json(entrees(50), path=chemin)

    assert out["accepted"] == 50
    assert compteurs.lectures == 1, "la file est relue une fois par LIGNE au lieu d'une fois par ENVOI"
    assert compteurs.prises == 1, "le verrou est pris une fois par LIGNE au lieu d'une fois par ENVOI"


def test_le_cout_ne_depend_plus_de_la_taille_de_la_file(chemin, compteurs):
    """Le nombre de lectures ne doit dépendre NI du nombre de lignes envoyées, NI de
    ce qu'il y a déjà dans la file."""
    bp.ingest_baoule_json(entrees(200), path=chemin)
    compteurs.lectures = compteurs.prises = 0

    bp.ingest_baoule_json(entrees(200, depart=200), path=chemin)

    assert compteurs.lectures == 1
    assert compteurs.prises == 1
    assert len(lignes(chemin)) == 400


# ------------------------------------------------------------------ même comportement


def test_un_doublon_de_la_file_est_toujours_ecarte(chemin):
    bp.ingest_baoule_json(entrees(3), path=chemin)

    out = bp.ingest_baoule_json(entrees(5), path=chemin)  # 3 déjà là, 2 nouvelles

    assert out["accepted"] == 2
    assert out["duplicates_skipped"] == 3
    assert len(lignes(chemin)) == 5


def test_un_doublon_A_L_INTERIEUR_du_meme_envoi_est_toujours_ecarte(chemin):
    """Avant, chaque ajout relisait le fichier et voyait la ligne qui venait d'être
    écrite. Avec une seule lecture, l'empreinte doit être retenue au fil de l'envoi,
    sinon un fichier contenant deux fois la même ligne en ferait entrer deux."""
    doublons = entrees(2) + entrees(2)

    out = bp.ingest_baoule_json(doublons, path=chemin)

    assert out["accepted"] == 2
    assert out["duplicates_skipped"] == 2
    assert [l["text_local"] for l in lignes(chemin)] == ["local 0", "local 1"]


def test_sans_dedoublonnage_tout_entre_dans_l_ordre(chemin, compteurs):
    resultats = q.enqueue_improvement_tasks(
        [{"intent": "I", "source": "s", "cultures": [], "excerpt": f"q{i}", "user_anon": "u"}
         for i in range(5)],
        path=chemin,
    )

    assert [r["ok"] for r in resultats] == [True] * 5
    assert [l["excerpt"] for l in lignes(chemin)] == [f"q{i}" for i in range(5)]
    assert compteurs.lectures == 0  # rien à relire quand on ne dédoublonne pas
    assert compteurs.prises == 1


def test_une_ligne_porteuse_de_pii_est_refusee_sans_bloquer_les_autres(chemin):
    taches = [
        {"intent": "I", "source": "s", "cultures": [], "excerpt": "sain", "user_anon": "u"},
        {"intent": "I", "source": "s", "cultures": [], "excerpt": "x", "user_anon": "u",
         "extra": {"user_id": "225xxxxxxxx"}},
        {"intent": "I", "source": "s", "cultures": [], "excerpt": "sain 2", "user_anon": "u"},
    ]

    resultats = q.enqueue_improvement_tasks(taches, path=chemin)

    assert [r.get("reason") for r in resultats] == [None, "pii", None]
    assert [l["excerpt"] for l in lignes(chemin)] == ["sain", "sain 2"]


def test_un_envoi_vide_n_ecrit_rien_et_ne_leve_pas(chemin):
    assert q.enqueue_improvement_tasks([], path=chemin) == []
    assert not chemin.exists()


def test_un_echec_d_ecriture_ne_leve_jamais(tmp_path):
    """Contrat du module : `enqueue` ne lève jamais, et un envoi vers un chemin
    impossible le respecte comme un ajout simple."""
    bloqueur = tmp_path / "pas-un-dossier"
    bloqueur.write_text("x", encoding="utf-8")

    resultats = q.enqueue_improvement_tasks(
        [{"intent": "I", "source": "s", "cultures": [], "excerpt": "q", "user_anon": "u"}],
        path=bloqueur / "tasks.jsonl",
    )

    assert [r["ok"] for r in resultats] == [False]
    assert resultats[0]["reason"] == "io"


def test_les_taches_du_lot_sont_identiques_a_celles_d_un_ajout_simple(chemin, tmp_path):
    """Les deux chemins doivent écrire la MÊME chose : sinon l'atelier et le chat
    liraient deux formes de tâche selon la porte d'entrée."""
    solo = q.enqueue_improvement_task(
        intent="I", source="s", cultures=["CULTURE_MAIS"], excerpt="malo",
        user_anon="u", path=chemin, extra={"text_fr": "riz"},
    )["task"]
    lot = q.enqueue_improvement_tasks(
        [{"intent": "I", "source": "s", "cultures": ["CULTURE_MAIS"], "excerpt": "malo",
          "user_anon": "u", "extra": {"text_fr": "riz"}}],
        path=tmp_path / "autre.jsonl",
    )[0]["task"]

    volatils = {"id", "ts"}
    assert {k: v for k, v in solo.items() if k not in volatils} == \
           {k: v for k, v in lot.items() if k not in volatils}
    assert solo["fingerprint"] == lot["fingerprint"]
