"""Ingest générique — status toujours bronze, langue du compte, backend Postgres."""
from __future__ import annotations

import csv
import io
import json
import logging
import unicodedata
from typing import Any

from app.data.language_registry import is_known
from app.services import productions_repo as repo
from app.services.fingerprint import fingerprint

logger = logging.getLogger(__name__)

HEADER_ALIASES = {
    "text_local": {"text_local", "local", "source", "original", "texte", "phrase"},
    "text_fr": {"text_fr", "fr", "francais", "french", "traduction", "cible"},
    "id": {"id", "identifiant", "ref"},
    "concept_id": {"concept_id", "concept", "id_concept"},
    "intent": {"intent", "intention"},
    "cultures": {"cultures", "culture"},
    "region": {"region"},
    "notes": {"notes", "note"},
    "audio_url": {"audio_url", "audio", "audio_ref"},
}


def _fold(s: str) -> str:
    t = unicodedata.normalize("NFD", str(s or ""))
    t = "".join(c for c in t if unicodedata.category(c) != "Mn")
    return t.strip().lower().replace(" ", "_").replace("-", "_")


def _norm_header(h: str) -> str | None:
    key = _fold(h)
    for canon, aliases in HEADER_ALIASES.items():
        if key == canon or key in {_fold(a) for a in aliases}:
            return canon
    return None


def _rows_from_table(headers: list[str], rows: list[list[Any]]) -> list[dict]:
    mapped = [_norm_header(h) for h in headers]
    if "text_local" not in mapped and "text_fr" not in mapped and len(headers) >= 2 and not any(mapped):
        mapped = ["text_local", "text_fr"] + [None] * max(0, len(headers) - 2)
    out = []
    for row in rows:
        item: dict[str, Any] = {}
        for i, canon in enumerate(mapped):
            if not canon or i >= len(row) or row[i] is None:
                continue
            s = str(row[i]).strip()
            if not s:
                continue
            if canon == "cultures":
                item[canon] = [c.strip() for c in s.replace(";", ",").split(",") if c.strip()]
            else:
                item[canon] = s
        if item.get("text_local") or item.get("text_fr"):
            out.append(item)
    return out


def _decode(data: bytes) -> str:
    for enc in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def parse_upload(filename: str, data: bytes) -> list[dict]:
    name = (filename or "").lower()
    if name.endswith(".json") or data.lstrip()[:1] in (b"[", b"{"):
        payload = json.loads(_decode(data))
        if isinstance(payload, dict) and isinstance(payload.get("entries"), list):
            return [x for x in payload["entries"] if isinstance(x, dict)]
        if isinstance(payload, list):
            return [x for x in payload if isinstance(x, dict)]
        if isinstance(payload, dict):
            return [payload]
        return []
    if name.endswith(".xlsx") or name.endswith(".xlsm") or data[:2] == b"PK":
        from openpyxl import load_workbook
        wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        ws = wb.active
        it = ws.iter_rows(values_only=True)
        headers = [str(c) if c is not None else "" for c in next(it)]
        body = [list(r) for r in it]
        return _rows_from_table(headers, body)
    text = _decode(data)
    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
        if text.count(";") >= text.count(","):
            dialect = type("S", (csv.excel,), {"delimiter": ";"})()
    rows = list(csv.reader(io.StringIO(text), dialect))
    if not rows:
        return []
    return _rows_from_table(rows[0], rows[1:])


def is_validation_kind(kind) -> bool:
    """Vrai pour un element de validation (ADR-0045) : ni contenu, ni type inconnu."""
    return kind in repo.KINDS and kind != repo.CONTENU


def external_id(raw: dict, kind: str) -> str | None:
    """Identifiant externe d'une entree importee, tel que garde dans `meta.external_id`."""
    ext = str(raw.get("id") or raw.get("external_id") or "").strip() or None
    if ext and kind != repo.CONTENU:
        ext = f"{kind}:{ext}"  # un mot-cle ne se confond jamais avec un contenu de meme id
    return ext


def ingest(entries: list[dict], *, language: str, actor: str) -> dict:
    if not is_known(language):
        return {"ok": False, "accepted": 0, "duplicates_skipped": 0, "errors": ["langue inconnue"]}
    accepted = 0
    skipped = 0
    errors = []
    for i, raw in enumerate(entries):
        local = str(raw.get("text_local") or "").strip()
        fr = str(raw.get("text_fr") or "").strip()
        if not local or not fr:
            errors.append(f"[{i}] text_local et text_fr requis")
            continue
        kind = str(raw.get("kind") or repo.CONTENU).strip()
        if kind not in repo.KINDS:
            errors.append(f"[{i}] type inconnu : {kind}")
            continue
        ext = external_id(raw, kind)
        fp =fingerprint(language=language, text_local=local, text_fr=fr, external_id=ext)
        concept_id = str(raw.get("concept_id") or "").strip() or None
        meta = {
            "region": str(raw.get("region") or "CI"),
            "notes": str(raw.get("notes") or ""),
            "source": "provider_upload",
            "external_id": ext,
            "actor": actor,
        }
        # Contexte de validation (ADR-0045) : concept NLU d'un mot-cle, reponse proposee
        # pour une paire. Affiche dans l'ecran « A accepter », jamais servi.
        for key in ("concept_nlu", "reponse_bci", "reponse_fr"):
            if is_validation_kind(kind) and raw.get(key):
                meta[key] = str(raw[key]).strip()[:2000]
        try:
            res = repo.insert_bronze(
                language=language,
                text_local=local[:2000],
                text_fr=fr[:2000],
                intent=str(raw.get("intent") or ""),
                cultures=raw.get("cultures") if isinstance(raw.get("cultures"), list) else [],
                audio_url=raw.get("audio_url") or raw.get("audio_ref"),
                fingerprint=fp,
                concept_id=concept_id,
                created_by=actor,
                meta=meta,
                kind=kind,
            )
        except Exception as exc:  # une ligne fautive n'annule pas le lot (tolerance par ligne)
            logger.warning("ingest ligne %s: %s", i, exc)
            errors.append(f"[{i}] insert")
            continue
        if res["inserted"]:
            accepted += 1
        else:
            skipped += 1
    return {
        "ok": accepted > 0 or skipped > 0,
        "accepted": accepted,
        "duplicates_skipped": skipped,
        "errors": errors,
        "language": language,
    }


def ingest_response(*, concept_id, text_local, text_fr, audio_url, language, actor,
                    kind: str = repo.CONTENU, catalog=None) -> dict:
    """Ingest d'UNE réponse à une assignation : audio requis (audio_url déjà stocké),
    texte local OPTIONNEL (le baoulé s'écrit peu). Le pivot `text_fr` vient de
    l'assignation. Dédup par concept (external_id = concept_id).

    `kind` suit l'assignation (ADR-0047) : `contenu` pour une phrase du corpus,
    `mot_cle` pour un mot donné sur un concept NLU. Sans cela, un mot arriverait
    comme contenu et ne rejoindrait jamais son concept.

    `catalog` (`ConceptCatalog`) sert à hériter l'**intent** et les **cultures** du
    concept assigné (#465) : la table `assignments` n'en porte aucune, le concept est la
    seule source. Optionnel : sans lui, la réponse entre **sans étiquette** plutôt que
    d'être perdue — la voix du locuteur vaut mieux qu'un refus."""
    if not is_known(language):
        return {"ok": False, "reason": "unknown_language"}
    fr = str(text_fr or "").strip()
    cid = str(concept_id or "").strip() or None
    if not fr or not cid:
        return {"ok": False, "reason": "concept_et_pivot_requis"}
    local = str(text_local or "").strip()
    fp = fingerprint(language=language, text_local=local, text_fr=fr, external_id=cid)
    concept = catalog.get_concept(cid) if catalog is not None else None
    res = repo.insert_bronze(
        language=language,
        text_local=local[:2000],
        text_fr=fr[:2000],
        # Étiquettes du CONCEPT, jamais du client : c'est le corpus qui dit de quoi une
        # fiche parle, pas le formulaire du locuteur.
        intent=concept.intent if concept else "",
        cultures=list(concept.cultures) if concept else [],
        fingerprint=fp,
        concept_id=cid,
        audio_url=audio_url,
        created_by=actor,
        kind=kind if kind in repo.KINDS else repo.CONTENU,
        meta={"source": "speaker_audio", "actor": actor},
    )
    return {
        "ok": res["inserted"],
        "id": res["id"],
        "duplicate": not res["inserted"],
        "language": language,
    }
