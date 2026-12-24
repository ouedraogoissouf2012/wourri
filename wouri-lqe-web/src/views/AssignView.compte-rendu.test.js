// Le compte-rendu de l'assignation par lot survit a TOUS les chemins (#499, #503).
//
// Fichier separe de AssignView.test.js a dessein : ce dernier est exempte du plafond
// ADR-0051 a 332 lignes logiques exactement, et le cliquet de la CI refuse qu'une
// exemption s'allonge. Meme decoupage que DictationView.caracterisation.test.js.
//
// Ce qui casse en silence ici : `assign()` pose le compte-rendu et `loadMissing()` le
// remet a "". Pose AVANT le rechargement, il etait efface avant tout rendu de Vue
// (le defaut d'origine). Pose APRES mais hors d'un `finally`, il disparait des que le
// rechargement sort par une exception — meme symptome, deplace dans la branche
// d'echec : l'operateur voit une erreur, rien ne lui dit que son lot est parti, et il
// le relance.

import { beforeEach, describe, expect, it, vi } from "vitest";
import { flushPromises, mount } from "@vue/test-utils";
import AssignView from "./AssignView.vue";

const { apiMock, push, pagineKo } = vi.hoisted(() => ({
  apiMock: vi.fn(), push: vi.fn(), pagineKo: { actif: false },
}));
vi.mock("../api.js", () => ({ api: apiMock }));
vi.mock("vue-router", () => ({ useRouter: () => ({ push }) }));
// `loadMissing()` attrape les echecs de SON appel API : rien de ce qui passe par
// `api()` ne le fait lever. Son seul code hors `try` est `pagination.reinitialiser()`
// (AssignView.vue:84) — c'est donc par la qu'on le fait lever, pour verifier que le
// compte-rendu tient meme quand le rechargement sort par une exception.
vi.mock("../composables/usePagination.js", async (origine) => {
  const vrai = await origine();
  return {
    ...vrai,
    usePagination: (...args) => {
      const p = vrai.usePagination(...args);
      return {
        ...p,
        reinitialiser: () => {
          if (pagineKo.actif) throw new Error("pagination_cassee");
          p.reinitialiser();
        },
      };
    },
  };
});

const LANGS = [{ code: "dyu", name: "Dioula", covered: 12, total: 54, missing: 42, up_to_date: false }];
// ref_dyu repris du corpus reel (dictionnaires/corpus_ivr.json) : aucun dioula invente.
const CONCEPTS = [
  { concept_id: "riz_saison_001", source_fr: "Quand planter le riz ?", ref_dyu: "Màlo sɛnɛli waati" },
  { concept_id: "riz_recolte_001", source_fr: "Quand recolter le riz ?", ref_dyu: "Màlo filɛli waati" },
];
const ADMIN = { user: "admin", language: "*", roles: ["admin"] };

/** Nombre d'appels a /assignments/missing deja faits (le 1er est celui du montage). */
let rechargements;

/** `rechargementKo` : le GET de rechargement qui suit l'envoi echoue. */
function useApi({ rechargementKo = null } = {}) {
  rechargements = 0;
  apiMock.mockImplementation((path, opt) => {
    if (path === "/auth/me") return Promise.resolve(ADMIN);
    if (path === "/coverage") return Promise.resolve({ languages: LANGS });
    if (path.startsWith("/assignments/missing")) {
      rechargements += 1;
      if (rechargementKo && rechargements > 1) return rechargementKo();
      return Promise.resolve({ concepts: CONCEPTS.map((c) => ({ ...c })) });
    }
    if (path === "/assignments" && opt && opt.method === "POST") {
      const ids = JSON.parse(opt.body).concept_ids;
      return Promise.resolve({ assigned: ids.length, already: 1, skipped: ["x"] });
    }
    return Promise.reject(new Error("appel API inattendu : " + path));
  });
}

function btn(wrapper, label) {
  const found = wrapper.findAll("button").find((b) => b.text().includes(label));
  if (!found) throw new Error('bouton "' + label + '" absent');
  return found;
}

async function envoyerLeLot() {
  const w = mount(AssignView);
  await flushPromises();
  await btn(w, "Tout cocher").trigger("click");
  await btn(w, "Assigner").trigger("click");
  await flushPromises();
  return w;
}

beforeEach(() => {
  pagineKo.actif = false;
  useApi();
});

describe("AssignView — le compte-rendu du lot survit au rechargement", () => {
  it("rechargement reussi : le compte-rendu est a l'ecran", async () => {
    const w = await envoyerLeLot();

    expect(w.text()).toContain("Assignés: 2 · déjà: 1 · ignorés: 1");
  });

  it("rechargement en echec : l'erreur ET le compte-rendu sont a l'ecran", async () => {
    // Le POST a reussi : l'operateur DOIT savoir que son lot est parti, sinon il le
    // relance en croyant avoir tout a refaire.
    useApi({ rechargementKo: () => Promise.reject(new Error("session_expiree")) });

    const w = await envoyerLeLot();

    expect(w.text()).toContain("session_expiree");
    expect(w.text()).toContain("Assignés: 2 · déjà: 1 · ignorés: 1");
  });

  it("rechargement qui LEVE : l'erreur est dite ET le compte-rendu reste", async () => {
    // Le cas que le `finally` tient : sans lui, `loadMissing()` a deja remis msg a ""
    // avant de lever, l'exception saute au `catch` d'assign() et le compte-rendu
    // n'est JAMAIS pose — le symptome de #499, deplace dans la branche d'echec.
    const w = mount(AssignView);
    await flushPromises();
    await btn(w, "Tout cocher").trigger("click");

    pagineKo.actif = true;
    await btn(w, "Assigner").trigger("click");
    await flushPromises();

    expect(w.text()).toContain("pagination_cassee");
    expect(w.text()).toContain("Assignés: 2 · déjà: 1 · ignorés: 1");
  });
});
