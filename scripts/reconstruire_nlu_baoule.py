"""Wourri — Reconstruit le NLU baoulé depuis les validations de l'atelier (#642, ADR-0045).

La recette n'existait que dans le corps de la PR #636 : elle disparaissait au merge.
Ce script EST la recette. Il télécharge lui-même les deux entrées obligatoires du build
en mode validé — `kind=mot_cle` et `kind=paire_qr`, en nommant `language=bci` — et
construit depuis ce qu'il vient de recevoir, **sans fichier intermédiaire**.

Les trois pièges du téléchargement à la main disparaissent avec le fichier :
- un corps d'erreur enregistré dans `paires_bci.json` et relu comme « aucune entrée »
  (`curl -s` sans `-f` sort en 0) : ici un code HTTP arrête le script, avec le message
  du serveur cité tel quel ;
- un export d'un run précédent, resté intact parce que le `curl` a échoué, et construit
  en silence sur des données périmées : il n'y a plus de fichier à périmer ;
- un `FileNotFoundError` bruyant mais muet sur la cause : il n'y a plus de fichier.

Le ZIP de la dictée reste un argument : le build le lit comme un fichier
(`baoule_nlu_bootstrap.read_export`) et il s'obtient avec le compte **admin**, pas avec
le compte de langue qui sert les validations.

Usage :
    export LQE_URL=https://lqe-api.africandigitconsulting.com
    export LQE_USER=...      LQE_PASSWORD=...        # compte admin : export de la dictée
    export LQE_USER_BCI=...  LQE_PASSWORD_BCI=...    # compte de langue bci : les validations

    # 1. l'export de la dictée (compte admin), une seule fois
    curl -sf -c admin.txt -H 'Content-Type: application/json' \\
      -d "$(printf '{"user":"%s","password":"%s"}' "$LQE_USER" "$LQE_PASSWORD")" \\
      "$LQE_URL/auth/login" >/dev/null
    curl -sf -b admin.txt -o dictee_bci.zip "$LQE_URL/dictation/export?language=bci"
    rm -f admin.txt

    # 2. la reconstruction : télécharge les validations et construit, en une commande
    python scripts/reconstruire_nlu_baoule.py dictee_bci.zip

Relever les deux lignes affichées par le build : **K** (« servies avec la voix redite
dans la fiche ») et **N** (« envoyées en texte »). Puis publier les voix
(`scripts/publier_audios.py bci`) AVANT de merger le corpus régénéré, et relire la PR
entrée par entrée contre la version servie.

Code retour : 0 conforme, 2 échec attendu (configuration, réseau, données).
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.parse
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import baoule_nlu_build as build  # noqa: E402
from scripts.construire_messages_systeme import EchecConstruction, connexion  # noqa: E402

LANGUE = "bci"
# Les deux entrées obligatoires du build en mode validé (ADR-0045).
KINDS = ("mot_cle", "paire_qr")


class EchecReconstruction(EchecConstruction):
    """Erreur attendue — message lisible. Hérite d'EchecConstruction, que lève
    `connexion()` : un seul `except` couvre la connexion et la suite."""


def _corps(exc: urllib.error.HTTPError) -> str:
    """Le corps de l'erreur, cité tel quel : c'est le serveur qui connaît la cause
    (le refus de `/tasks/validations` transporte l'orthographe attendue, #640)."""
    try:
        texte = exc.read().decode("utf-8", errors="replace").strip()
    except OSError:
        return ""
    return f" — {texte[:300]}" if texte else ""


def validations_servies(opener, base_url: str, *, kind: str, langue: str = LANGUE) -> dict:
    """L'objet servi par `GET /tasks/validations?kind=&language=`, contrôlé.

    `language` est nommé explicitement : la session d'un compte admin porte le joker
    « * », que le dépôt ne traite pas — sans ce paramètre la route répondait 200 avec
    zéro entrée, en silence, et le build reconstruisait un corpus amputé (#637).
    """
    url = (f"{base_url.rstrip('/')}/tasks/validations"
           f"?kind={urllib.parse.quote(kind)}&language={urllib.parse.quote(langue)}")
    try:
        data = json.loads(opener.open(url, timeout=120).read())
    except urllib.error.HTTPError as exc:
        detail = {401: "session non ouverte (cookie Secure : viser https)",
                  403: "le compte n'a pas le rôle attendu",
                  400: "kind ou langue refusés par l'atelier"}
        raise EchecReconstruction(
            f"lecture des validations {kind}/{langue} impossible ({exc.code})"
            + (f" — {detail[exc.code]}" if exc.code in detail else "") + _corps(exc)
        ) from exc
    except OSError as exc:
        raise EchecReconstruction(f"atelier injoignable : {exc}") from exc
    except json.JSONDecodeError as exc:
        raise EchecReconstruction(
            f"réponse de l'atelier illisible pour {kind}/{langue} : {exc.msg}"
        ) from exc

    # L'atelier renomme ce qu'il a servi. Un écart signifie qu'on a reçu autre chose que
    # ce qui a été demandé : jamais construire là-dessus.
    for champ, attendu in (("language", langue), ("kind", kind)):
        if data.get(champ) != attendu:
            raise EchecReconstruction(
                f"l'atelier a servi {champ} = {json.dumps(data.get(champ))} au lieu de "
                f"{json.dumps(attendu)} — reconstruction arrêtée"
            )
    if not isinstance(data.get("entries"), list):
        raise EchecReconstruction(
            f"réponse sans liste « entries » pour {kind}/{langue} : {json.dumps(data)[:300]}"
        )
    return data


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("export", help="ZIP de l'écran Dictée (GET /dictation/export?language=bci, compte admin)")
    ap.add_argument("--atelier", default=os.environ.get("LQE_URL", ""),
                    help="URL de l'API atelier (défaut : $LQE_URL)")
    ap.add_argument("--langue", default=LANGUE, help="code ISO de la langue des validations")
    ap.add_argument("--out", default=None, help="dossier de sortie (défaut : dictionnaires/)")
    args = ap.parse_args(argv)

    if not args.atelier:
        raise EchecReconstruction("URL de l'atelier manquante : --atelier ou $LQE_URL")
    utilisateur = os.environ.get("LQE_USER_BCI", "")
    mot_de_passe = os.environ.get("LQE_PASSWORD_BCI", "")
    if not (utilisateur and mot_de_passe):
        raise EchecReconstruction(
            "identifiants manquants : $LQE_USER_BCI et $LQE_PASSWORD_BCI (compte de LANGUE, "
            "pas le compte admin — voir #637)"
        )

    opener = connexion(args.atelier, utilisateur, mot_de_passe)
    validations = {
        kind: validations_servies(opener, args.atelier, kind=kind, langue=args.langue)
        for kind in KINDS
    }
    for kind, data in validations.items():
        print(f"  {kind:<10} {len(data['entries'])} entrée(s) servie(s) par l'atelier")
        if not data["entries"]:
            # C'est le dégât du piège nº 1 : un build à zéro entrée écrit un corpus
            # amputé sans un mot. On s'arrête avant d'écrire quoi que ce soit.
            raise EchecReconstruction(
                f"aucune entrée servie pour kind={kind}, language={args.langue} : rien à "
                "reconstruire — vérifier le compte de langue et le travail du locuteur"
            )

    build.main([args.export] + (["--out", args.out] if args.out else []),
               validations=validations)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except EchecConstruction as exc:
        print(f"ÉCHEC : {exc}", file=sys.stderr)
        sys.exit(2)
