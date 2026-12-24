"""Wourri — Construit le NLU baoulé et le corpus de réponses baoulé (ADR-0045).

Produit les deux fichiers lus par l'API :
- `dictionnaires/nlu_concepts_bci.json` : mots-clés baoulé par concept (les intents
  restent ceux de nlu_concepts.json, jamais recopiés) ;
- `dictionnaires/corpus_ivr_bci.json` : paires question → réponse de la dictée, natives,
  étiquetées (intention, cultures), avec le fichier audio de la réponse.

Deux modes :
- validé (par défaut) : uniquement ce que le locuteur a ACCEPTÉ dans l'atelier
  (`/tasks/validations`, texte éventuellement corrigé) ; une paire reliée par le sens
  n'entre au corpus que si elle a été acceptée ;
- `--provisoire` : les candidats de l'amorçage, pour développer et tester avant la
  validation. Le fichier porte `"statut": "provisoire"` : à ne jamais déployer.

Mesure : les questions de la dictée, bruitées artificiellement au taux d'erreur de
l'ASR, doivent retrouver leur propre réponse. Mesure optimiste (les questions ont servi
à l'amorçage) : le vrai test reste des questions vocales nouvelles.

Usage :
    python scripts/baoule_nlu_build.py <export.zip> --provisoire
    python scripts/baoule_nlu_build.py <export.zip> --mots-cles mots.json --paires paires.json

En mode validé, préférer `scripts/reconstruire_nlu_baoule.py <export.zip>` (#642) : il
télécharge lui-même les deux validations et construit sans fichier intermédiaire, donc
sans export périmé possible. Les deux options ci-dessus restent pour un fichier déjà en main.
"""
from __future__ import annotations

import argparse
import json
import random
import sys
from collections import Counter
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import baoule_nlu_bootstrap as boot  # noqa: E402
from scripts.validations_atelier import ValidationsInvalides, charger_validations  # noqa: E402

DICTIONNAIRES = ROOT / "dictionnaires"
LANGUE = "bci"  # langue de ce build : les validations lues doivent être les siennes
ACCEPTE = "admin_accepted"


def accepted(entries) -> list[dict]:
    """Éléments acceptés par le locuteur (réponse de /tasks/validations ou liste)."""
    if isinstance(entries, dict):
        entries = entries.get("entries", [])
    return [e for e in entries if e.get("status") == ACCEPTE]


def exclus_par_relecture(relecture) -> set[str]:
    """Identifiants externes des mots acceptés qui n'entrent PAS dans leur concept : tout mot
    relu dont la décision n'est pas « garde » (`dictionnaires/relecture_mots_cles_bci.json`)."""
    return {m["external_id"] for m in (relecture or {}).get("mots", []) if m.get("decision") != "garde"}


def keywords_from_validations(mots_cles, relecture=None) -> dict[str, list[str]]:
    """{concept: [mot baoulé normalisé]} depuis les mots-clés acceptés (texte corrigé compris),
    sauf ceux que la relecture écarte de leur concept (traduction du locuteur hors concept)."""
    exclus = exclus_par_relecture(relecture)
    out: dict[str, list[str]] = {}
    for e in accepted(mots_cles):
        if (e.get("meta") or {}).get("external_id") in exclus:
            continue
        concept = (e.get("meta") or {}).get("concept_nlu")
        mot = boot.prepare_bci(e.get("text_local"))
        if concept and mot and mot not in out.setdefault(concept, []):
            out[concept].append(mot)
    return out


def accepted_pairs(paires) -> dict[str, dict]:
    """{`paire:<q>:<a>`: textes tels que le locuteur les a acceptés} (external_id
    `paire_qr:paire:q:a`) : question et réponse, corrigées dans l'atelier le cas échéant."""
    out = {}
    for e in accepted(paires):
        meta = e.get("meta") or {}
        out[_identifiant_paire(meta)] = {
            "question_bci": e.get("text_local") or "", "question_fr": e.get("text_fr") or "",
            "reponse_bci": meta.get("reponse_bci") or "", "reponse_fr": meta.get("reponse_fr") or "",
        }
    return out


def _identifiant_paire(meta: dict) -> str:
    """`paire:<q>:<a>`, lu dans l'external_id `paire_qr:paire:q:a` de l'atelier."""
    ext = meta.get("external_id") or ""
    return ext.split(":", 1)[1] if ext.startswith("paire_qr:") else ext


def voix_des_paires(paires) -> dict[str, dict]:
    """{`paire:<q>:<a>`: voix redite dans la fiche} des paires acceptées (ADR-0045,
    révision du 2026-11-24). L'atelier range `meta.voix = {champ, texte, audio}`, le texte
    étant la réponse lue en base au moment de l'envoi ; seule une voix de la réponse
    (`champ` = reponse_bci) et portant un audio est retenue."""
    out = {}
    for e in accepted(paires):
        meta = e.get("meta") or {}
        voix = meta.get("voix")
        if isinstance(voix, dict) and voix.get("champ") == "reponse_bci" and voix.get("audio"):
            out[_identifiant_paire(meta)] = voix
    return out


def _voix_juste(voix: dict | None, reponse: str) -> str | None:
    """L'audio de la voix de la fiche, si elle dit ENCORE la réponse acceptée ; sinon None.
    Une voix devenue fausse (réponse recorrigée après l'enregistrement) s'ignore d'elle-même."""
    if voix and (voix.get("texte") or "").strip() == (reponse or "").strip():
        return voix["audio"]
    return None


def accepted_pair_ids(paires) -> set[str]:
    """Identifiants `paire:<q>:<a>` des paires acceptées."""
    return set(accepted_pairs(paires))


def nlu_file(keywords: dict[str, list[str]], labels_fr: dict, statut: str) -> dict:
    return {
        "version": f"bci-{date.today().isoformat()}",
        "statut": statut,
        "description": "NLU baoulé (ADR-0045) : mots-clés par concept ; intents = nlu_concepts.json",
        "concepts": {c: {"label_fr": labels_fr.get(c, c), "keywords": kws} for c, kws in sorted(keywords.items())},
    }


def _index_reponse(pid: str) -> int | None:
    """Indice de la réponse d'origine, lu dans l'identifiant `paire:<q>:<a>`."""
    parts = pid.split(":")
    return int(parts[2]) if len(parts) == 3 and parts[2].isdigit() else None


def separer_reenregistrements(rows, textes) -> tuple[list[dict], dict[str, str]]:
    """Sépare les lignes de la dictée des réenregistrements de réponses corrigées.

    Une réponse corrigée dans l'atelier est réenregistrée en dictée : la ligne porte mot
    pour mot le texte corrigé. Ce n'est pas une réponse de plus à apparier — la compter
    comme telle donne plus de réponses que de questions dans la filière et l'appariement
    s'arrête (`boot.align`, « alignement impossible »). C'est la voix à servir.

    La réponse d'origine porte parfois déjà le texte accepté (le locuteur n'a corrigé que
    la question) : son indice est inscrit dans l'identifiant de paire, ce qui la distingue
    d'un réenregistrement.

    Retourne (lignes de la dictée, dans l'ordre ; {réponse corrigée: fichier audio}).
    """
    corrigees, origines = {}, set()
    for pid, t in textes.items():
        reponse = (t.get("reponse_bci") or "").strip()
        if reponse:
            corrigees[reponse] = pid
        i = _index_reponse(pid)
        if i is not None:
            origines.add(i)
    dictee, voix = [], {}
    for i, row in enumerate(rows):
        texte = (row.get("transcription") or "").strip()
        if not boot.is_question(row) and i not in origines and texte in corrigees:
            voix[texte] = row["file_name"]
            continue
        dictee.append(row)
    return dictee, voix


def corpus_entries(rows, labels, pairs, keep_alignement, textes=None,
                   reenregistrements=None, voix_fiches=None) -> list[dict]:
    """Une entrée par paire gardée : position toujours, alignement si `keep_alignement(id)`.

    `textes` ({id: textes acceptés}, voir `accepted_pairs`) : la question et la réponse
    corrigées par le locuteur remplacent celles de la dictée.

    La voix servie, dans cet ordre (ADR-0045, révision du 2026-11-24) :
      1. la voix redite dans la fiche (`voix_fiches`, voir `voix_des_paires`), si elle dit
         encore la réponse acceptée — corrigée ou non ;
      2. si la réponse a changé : le réenregistrement par la dictée (`reenregistrements`,
         voir `separer_reenregistrements`), sinon la réponse part en texte seul avec
         `audio_a_reenregistrer`, pour la liste à rendre au locuteur ;
      3. sinon, l'enregistrement de la dictée."""
    out = []
    for p in pairs:
        if p["a"] is None:
            continue
        pid = f"paire:{p['q']}:{p['a']}"
        if p["method"] == "alignement" and not keep_alignement(pid):
            continue
        q, a, lab = rows[p["q"]], rows[p["a"]], labels[p["q"]]
        cultures = lab["cultures_filiere"] or [c for c in lab["concepts"] if c.startswith("CULTURE_")]
        entry = {
            "id": f"bci-q{p['q']}", "filiere": p["filiere"],
            "question_bci": q["transcription"], "question_fr": q["text_fr"],
            "reponse_bci": a["transcription"], "reponse_fr": a["text_fr"],
            "intent": lab["intent"], "cultures": cultures,
            "audio_reponse": a["file_name"], "appariement": p["method"],
        }
        corrige = (textes or {}).get(pid)
        if corrige:
            entry.update({k: v.strip() for k, v in corrige.items() if v and v.strip()})
        redite = _voix_juste((voix_fiches or {}).get(pid), entry["reponse_bci"])
        if redite:
            entry["audio_reponse"] = redite
        elif corrige:
            if entry["reponse_bci"] != a["transcription"].strip():
                refait = (reenregistrements or {}).get(entry["reponse_bci"])
                if refait:
                    entry["audio_reponse"] = refait
                else:
                    entry["audio_reponse"], entry["audio_a_reenregistrer"] = None, True
        out.append(entry)
    return out


def bruiter(text: str, taux: float, rng: random.Random, alphabet: str) -> str:
    """Erreurs de caractères au hasard (substitution, suppression, insertion) au taux donné."""
    out = []
    for ch in text:
        if ch.isalpha() and rng.random() < taux:
            op = rng.choice(("sub", "del", "ins"))
            if op == "sub":
                out.append(rng.choice(alphabet))
            elif op == "ins":
                out.extend((ch, rng.choice(alphabet)))
            continue
        out.append(ch)
    return "".join(out)


def mesurer(corpus, nlu, taux: float, seed=0) -> dict:
    """Part des questions du corpus (bruitées) qui retrouvent leur propre réponse."""
    from app.services import baoule_ivr

    rng = random.Random(seed)
    alphabet = "".join(sorted({c for e in corpus for c in e["question_bci"].lower() if c.isalpha()}))
    bonne = mauvaise = aucune = 0
    for e in corpus:
        texte = bruiter(e["question_bci"], taux, rng, alphabet) if taux else e["question_bci"]
        res = nlu.process(boot.prepare_bci(texte))
        t = baoule_ivr.chercher(texte, res.intent, res.concepts, corpus=corpus)
        if t is None:
            aucune += 1
        elif t.entry["id"] == e["id"]:
            bonne += 1
        else:
            mauvaise += 1
    return {"taux": taux, "n": len(corpus), "bonne": bonne, "mauvaise": mauvaise, "aucune": aucune}


def main(argv=None, *, validations: dict | None = None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("export", help="ZIP de l'écran Dictée ou metadata.csv")
    ap.add_argument("--provisoire", action="store_true", help="candidats de l'amorçage (jamais déployé)")
    ap.add_argument("--demo", action="store_true",
                    help="démo terrain (décision du valideur 2026-10-22) : mots-clés de l'amorçage, "
                         "seulement les paires reliées par position ; remplacé par la version validée. "
                         "Sur un export qui contient des réenregistrements de réponses corrigées, "
                         "passer aussi --paires : sans eux ils comptent comme des réponses et "
                         "l'appariement s'arrête")
    ap.add_argument("--mots-cles", help="JSON de /tasks/validations?kind=mot_cle (atelier)")
    ap.add_argument("--paires", help="JSON de /tasks/validations?kind=paire_qr (atelier)")
    ap.add_argument("--relecture", default=str(DICTIONNAIRES / "relecture_mots_cles_bci.json"),
                    help="relecture des mots acceptés hors concept (ADR-0045, révision du 2026-10-26)")
    ap.add_argument("--out", default=str(DICTIONNAIRES), help="dossier de sortie")
    ap.add_argument("--taux-bruit", type=float, default=0.19, help="CER simulé (fiche 0006 : 18,7 %)")
    args = ap.parse_args(argv)
    # `validations` : les objets déjà servis par l'atelier, remis EN MÉMOIRE par
    # scripts/reconstruire_nlu_baoule.py (#642). Sans fichier intermédiaire, il n'y a
    # plus d'export périmé possible — le seul piège qu'aucune garde lisant un fichier
    # ne peut attraper. Sinon : les fichiers nommés sur la ligne de commande.
    if validations is None and not (args.provisoire or args.demo) and not (args.mots_cles and args.paires):
        ap.error("--mots-cles et --paires requis (ou --provisoire / --demo)")
    if validations is not None:
        paires, mots_cles = validations["paire_qr"], validations["mot_cle"]
    else:
        # Contrôlées AVANT tout calcul (#637) : un fichier inutilisable arrête le build, avec
        # un message, au lieu d'être lu comme « aucune entrée ».
        paires = charger_validations(args.paires, kind="paire_qr", langue=LANGUE) if args.paires else None
        mots_cles = charger_validations(args.mots_cles, kind="mot_cle", langue=LANGUE) if args.mots_cles else None

    from app.services.nlu.nlu_service import NLUService, build_bci_config

    load = lambda p: json.loads(Path(p).read_text(encoding="utf-8"))  # noqa: E731
    rows = boot.read_export(args.export)
    base = json.loads(boot.CONCEPTS_FR.read_text(encoding="utf-8"))
    labels_fr = {c: v.get("label_fr", c) for c, v in base["concepts"].items()}

    # Les réponses corrigées ont été réenregistrées en dictée : ces lignes sont la voix à
    # servir, pas des réponses à apparier — sinon la filière déborde et l'appariement cale.
    textes = accepted_pairs(paires) if paires is not None else None
    # Voix redites dans la fiche par le locuteur (ADR-0045, révision du 2026-11-24).
    voix_fiches = voix_des_paires(paires) if paires is not None else {}
    reenregistrements = {}
    if textes is not None:
        rows, reenregistrements = separer_reenregistrements(rows, textes)
        print("Réenregistrements de réponses corrigées, mis de côté avant l'appariement : "
              f"{len(reenregistrements)}")

    labels = boot.label_rows(rows, NLUService(str(boot.CONCEPTS_FR), min_confidence=0.0))
    pairs = boot.pair_qa(rows, boot._st_similarity())

    if args.provisoire or args.demo:
        q_idx = [i for i, r in enumerate(rows) if boot.is_question(r)]
        cands = boot.keyword_candidates([rows[i]["transcription"] for i in q_idx],
                                        [labels[i]["concepts"] for i in q_idx])
        keywords = {c: [g for g, *_ in v] for c, v in cands.items()}
        if args.demo:
            # Démo terrain : les réponses servies restent 100 % natives ; on écarte les
            # paires reliées par le sens (non vérifiées), seule source de réponse à côté.
            statut, keep = "demo", (lambda pid: False)
        else:
            statut, keep = "provisoire", (lambda pid: True)
    else:
        relecture = load(args.relecture)
        keywords = keywords_from_validations(mots_cles, relecture)
        par = Counter(m.get("decision") for m in relecture.get("mots", []))
        print(f"Relecture ({relecture['date']}) : {len(exclus_par_relecture(relecture))} mot(s) accepté(s) "
              f"écarté(s) de leur concept : {par['hors_concept']} hors concept, "
              f"{par['a_confirmer']} en attente de confirmation du locuteur")
        statut, keep = "valide", (lambda pid: pid in textes)

    nlu_json = nlu_file(keywords, labels_fr, statut)
    valide = statut == "valide"
    corpus = corpus_entries(rows, labels, pairs, keep, textes if valide else None,
                            reenregistrements, voix_fiches if valide else None)
    out = Path(args.out)
    (out / "nlu_concepts_bci.json").write_text(json.dumps(nlu_json, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    (out / "corpus_ivr_bci.json").write_text(json.dumps(
        {"version": nlu_json["version"], "statut": statut, "entries": corpus}, ensure_ascii=False, indent=1) + "\n",
        encoding="utf-8")

    nlu = NLUService(config=build_bci_config(nlu_json, base), min_confidence=0.0)
    print(f"Statut : {statut} | concepts : {len(keywords)} | mots-clés : {sum(map(len, keywords.values()))} "
          f"| entrées du corpus : {len(corpus)}")
    audios_fiches = {v["audio"] for v in voix_fiches.values()} if valide else set()
    servies = [e["id"] for e in corpus if e.get("audio_reponse") in audios_fiches]
    print(f"Réponses servies avec la voix redite dans la fiche : {len(servies)}")
    a_refaire = [e["id"] for e in corpus if e.get("audio_a_reenregistrer")]
    # Toujours affiché, même à 0 : c'est le chiffre qui prouve qu'une voix est servie.
    print(f"Réponses corrigées, envoyées en texte (à redire dans la fiche) : {len(a_refaire)}"
          + (" — " + ", ".join(a_refaire) if a_refaire else ""))
    for taux in (0.0, args.taux_bruit):
        m = mesurer(corpus, nlu, taux)
        print(f"Questions bruitées à {taux:.0%} : bonne réponse {m['bonne']}/{m['n']}, "
              f"mauvaise {m['mauvaise']}, aucune (repli honnête) {m['aucune']}")


if __name__ == "__main__":
    try:
        main()
    except ValidationsInvalides as exc:
        print(f"ÉCHEC : {exc}", file=sys.stderr)
        sys.exit(2)
