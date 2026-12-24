"""#465 — une production hérite l'intent et les cultures de son concept, par TOUS les chemins.

La table les porte (`001_init.sql`), le dépôt sait les écrire (`productions_repo.insert_bronze`)
et le catalogue les connaît (`catalog.Concept`). Pourtant une réponse de locuteur à une
assignation arrivait à `intent = ""` et `cultures = []` : `ingest_response` ne les passait
pas, alors que `ingest` (upload provider) le faisait 45 lignes plus haut. Un fichier
provider était étiqueté, une réponse de locuteur ne l'était pas.

Ce qui casse en silence ici : une production non étiquetée est invisible à tout ce qui
filtre par intent ou par culture. Rien ne lève, rien ne se journalise — la fiche existe,
elle est juste muette sur ce qu'elle concerne.

**Le test est paramétré sur les chemins d'entrée, pas écrit une fois pour l'un d'eux** :
c'est justement parce que l'exigence n'était posée que d'un seul côté que le trou est passé.
Un troisième chemin d'ingest devra s'inscrire ici, ou échouer.
"""
import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.services import workflow
from app.services.catalog import Concept
from app.services.ingest import ingest, ingest_response

# Le concept de référence, tel que le catalogue le rend : il PORTE l'intent et les cultures.
CONCEPT = Concept(
    id="mais_semis_001",
    text_fr="Comment semer le mais",
    intent="QUESTION_SAISON_PLANTATION",
    cultures=("CULTURE_MAIS",),
)


class _Catalogue:
    """`ConceptCatalog` minimal — le vrai pont est testé par test_pg_catalog.py."""

    def __init__(self, *concepts):
        self._c = list(concepts)

    def list_concepts(self):
        return list(self._c)

    def get_concept(self, cid):
        return next((c for c in self._c if c.id == cid), None)


def _par_upload_provider(language):
    """Chemin 1 : un fichier de provider. Les étiquettes viennent du fichier."""
    ingest(
        [{
            "text_local": "kaba sene",
            "text_fr": CONCEPT.text_fr,
            "concept_id": CONCEPT.id,
            "intent": CONCEPT.intent,
            "cultures": list(CONCEPT.cultures),
        }],
        language=language,
        actor="provider",
    )


def _par_reponse_du_locuteur(language):
    """Chemin 2 : la réponse d'un locuteur à une assignation. Les étiquettes ne peuvent
    venir que du CONCEPT : la table `assignments` n'en porte aucune (001_init.sql, et
    la migration 006 n'ajoute que `kind`)."""
    ingest_response(
        concept_id=CONCEPT.id,
        text_local="kaba sene",
        text_fr=CONCEPT.text_fr,
        audio_url="audio/abc.webm",
        language=language,
        actor="locuteur",
        catalog=_Catalogue(CONCEPT),
    )


CHEMINS = {
    "upload_provider": _par_upload_provider,
    "reponse_du_locuteur": _par_reponse_du_locuteur,
}


@pytest.mark.parametrize("nom", sorted(CHEMINS))
def test_une_production_est_etiquetee_quel_que_soit_le_chemin(seeded, nom):
    CHEMINS[nom]("dyu")

    row = workflow.list_tasks(language="dyu", status="bronze")[0]
    assert row["concept_id"] == CONCEPT.id
    assert row["intent"] == CONCEPT.intent, f"intent perdu par le chemin « {nom} »"
    assert row["cultures"] == list(CONCEPT.cultures), f"cultures perdues par « {nom} »"


def test_la_reponse_lit_les_etiquettes_du_concept_pas_du_client(seeded):
    """Le client n'envoie ni intent ni cultures — et ne doit pas pouvoir les imposer :
    l'étiquette d'une réponse est celle du concept assigné, pas celle du formulaire."""
    ingest_response(
        concept_id=CONCEPT.id,
        text_local="kaba sene",
        text_fr=CONCEPT.text_fr,
        audio_url="audio/abc.webm",
        language="dyu",
        actor="locuteur",
        catalog=_Catalogue(CONCEPT),
    )

    row = workflow.list_tasks(language="dyu", status="bronze")[0]
    assert row["intent"] == "QUESTION_SAISON_PLANTATION"
    assert row["cultures"] == ["CULTURE_MAIS"]


def test_un_concept_sans_cultures_ne_fabrique_pas_d_etiquette(seeded):
    """Un concept NLU n'a pas de cultures (`nlu_catalog.py` rend `cultures=()`) : la
    production doit rester vide là-dessus, jamais inventer une culture."""
    mot = Concept(id="TEMPS_METEO", text_fr="météo", intent="QUESTION_METEO", cultures=())

    ingest_response(
        concept_id=mot.id, text_local="tile", text_fr=mot.text_fr,
        audio_url="audio/m.webm", language="dyu", actor="locuteur",
        kind="mot_cle", catalog=_Catalogue(mot),
    )

    row = workflow.list_tasks(language="dyu", status="bronze")[0]
    assert row["intent"] == "QUESTION_METEO"
    assert row["cultures"] == []


def test_un_concept_inconnu_du_catalogue_n_etiquette_rien(seeded):
    """Un `concept_id` absent du catalogue ne doit ni lever ni inventer : la réponse
    entre, sans étiquette. C'est le comportement d'avant pour ce cas."""
    res = ingest_response(
        concept_id="concept_absent", text_local="x", text_fr="y",
        audio_url="audio/x.webm", language="dyu", actor="locuteur",
        catalog=_Catalogue(CONCEPT),
    )

    assert res["ok"] is True
    row = workflow.list_tasks(language="dyu", status="bronze")[0]
    assert row["intent"] == "" and row["cultures"] == []


def test_sans_catalogue_la_reponse_entre_quand_meme(seeded):
    """`catalog` est optionnel : un appelant qui ne le fournit pas (ou un pont
    indisponible) ne doit pas perdre la voix du locuteur — elle entre sans étiquette."""
    res = ingest_response(
        concept_id=CONCEPT.id, text_local="kaba sene", text_fr=CONCEPT.text_fr,
        audio_url="audio/abc.webm", language="dyu", actor="locuteur",
    )

    assert res["ok"] is True
    row = workflow.list_tasks(language="dyu", status="bronze")[0]
    assert row["intent"] == "" and row["cultures"] == []


# ---------------------------------------------------------------------------
# Par la VRAIE route, pas seulement par le service
# ---------------------------------------------------------------------------
#
# Les tests ci-dessus appellent `ingest_response` avec un catalogue en double : ils
# prouvent le service, PAS le cablage. Mesure faite : en retirant `catalog=par_kind(kind)`
# de `routers/ingest.py`, ils restaient tous verts — le defaut de production revenait en
# silence. Ce qui suit passe par HTTP et par le vrai pont (`corpus_entries`), donc le
# cablage est exige lui aussi.

_LOCUTEUR = [{"user": "loc", "password": "locpass12", "language": "dyu"}]


def _client_locuteur(monkeypatch, tmp_path):
    monkeypatch.setenv("LQE_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("LQE_SECRET", "unit-test-secret-16")
    monkeypatch.setenv("LQE_ACCOUNTS", json.dumps(_LOCUTEUR))
    from app.routers import ingest as ingest_router
    from app.routers import session as session_router
    app = FastAPI()
    app.include_router(session_router.router)
    app.include_router(ingest_router.router)
    client = TestClient(app)
    client.post("/auth/login", json={"user": "loc", "password": "locpass12"})
    return client


def test_la_route_herite_les_etiquettes_du_corpus(seeded, corpus, monkeypatch, tmp_path):
    """Bout en bout : le locuteur repond a une assignation, la production porte l'intent
    et les cultures que `public.corpus_entries` donne a ce concept."""
    client = _client_locuteur(monkeypatch, tmp_path)

    r = client.post(
        "/ingest/audio",
        data={"concept_id": "mais_conseil_001", "text_fr": "Plante ton mais",
              "text_local": "Aw ye kaba sene"},
        files={"audio": ("reponse.webm", b"RIFF-fake-audio", "audio/webm")},
    )

    assert r.status_code == 200, r.text
    row = workflow.list_tasks(language="dyu", status="bronze")[0]
    assert row["concept_id"] == "mais_conseil_001"
    # Les valeurs viennent de la fixture `corpus`, pas du formulaire : le client n'a
    # envoye ni intent ni cultures.
    assert row["intent"] == "CONSEIL_PRODUCTION"
    assert row["cultures"] == ["CULTURE_MAIS"]
