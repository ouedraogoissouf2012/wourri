// Téléversement d'un fichier audio dans l'onglet « Demandes » (#689).
//
// Fichier séparé de RequestsView.test.js, qui est à 262 lignes logiques sur un plafond
// ADR-0051 de 300 : même découpage que AssignView.compte-rendu.test.js.
//
// Ce qui casse en silence ici : le téléversement devient une SECONDE PORTE d'entrée, avec
// ses propres règles. Un fichier qui n'hériterait pas l'intent et les cultures de son
// concept (#465), ou qui n'entrerait pas dans la même empreinte de dédoublonnage, créerait
// des productions muettes ou des doublons — sans qu'aucune erreur ne se produise. C'est le
// défaut corrigé trois fois ce mois-ci sous trois formes (#531, #679, #465).
//
// Le test central est donc `test_l_envoi_est_identique_...` : il compare, champ par champ,
// la requête produite par un fichier joint et celle produite par un enregistrement.

import { readFileSync } from "node:fs";
import { resolve } from "node:path";

import { beforeEach, describe, expect, it, vi } from "vitest";
import { flushPromises, mount } from "@vue/test-utils";
import RequestsView from "./RequestsView.vue";
import { FORMATS_AUDIO } from "../formats_audio.js";

const { apiMock } = vi.hoisted(() => ({ apiMock: vi.fn() }));
vi.mock("../api.js", () => ({ api: apiMock }));
vi.mock("vue-router", () => ({ useRouter: () => ({ push: vi.fn() }) }));

const DEMANDE = {
  concept_id: "mais_conseil_001",
  source_fr: "Plante ton mais",
  kind: "contenu",
};

function routes() {
  apiMock.mockImplementation(async (path) => {
    if (path === "/assignments") return { assignments: [DEMANDE] };
    if (path === "/auth/me") return { user: "loc", language: "bci", roles: ["ingest"] };
    return { ok: true };
  });
}

async function monter() {
  routes();
  const w = mount(RequestsView);
  await flushPromises();
  return w;
}

/** Le champ de fichier de cette demande, et un `change` avec le fichier donné. */
async function joindre(w, cid, fichier) {
  const champ = w.find(`[data-joindre="${cid}"]`);
  if (!champ.exists()) throw new Error("selecteur de fichier absent pour " + cid);
  Object.defineProperty(champ.element, "files", { value: [fichier], configurable: true });
  await champ.trigger("change");
  await flushPromises();
}

function bouton(w, libelle) {
  return w.findAll("button").find((b) => b.text().includes(libelle));
}

/** Le POST /ingest/audio décodé : { champs, nomDuFichier, typeDuBlob }. */
function envoi() {
  const appel = apiMock.mock.calls.find(
    ([p, o]) => p === "/ingest/audio" && o && o.method === "POST");
  if (!appel) return null;
  const fd = appel[1].body;
  const champs = {};
  for (const [cle, valeur] of fd.entries()) {
    if (typeof valeur === "string") champs[cle] = valeur;
  }
  const audio = fd.get("audio");
  return { champs, nom: audio.name, type: audio.type, taille: audio.size };
}

beforeEach(() => {
  apiMock.mockReset();
  vi.spyOn(URL, "createObjectURL").mockReturnValue("blob:fichier");
  vi.spyOn(URL, "revokeObjectURL").mockImplementation(() => {});
});

describe("RequestsView — joindre un fichier (#689)", () => {
  it("un fichier joint devient l'extrait de la demande, rejouable et envoyable", async () => {
    const w = await monter();
    expect(w.find("audio").exists()).toBe(false);

    await joindre(w, DEMANDE.concept_id,
      new File([new Uint8Array([1, 2, 3])], "ma-voix.ogg", { type: "audio/ogg" }));

    expect(w.find("audio").exists()).toBe(true);
    expect(bouton(w, "Produire").attributes("disabled")).toBeUndefined();
  });

  it("l'envoi est IDENTIQUE a celui d'un enregistrement du navigateur", async () => {
    // Le critere qui compte : meme route, memes champs. Le fichier ne doit pas ouvrir
    // une seconde porte avec ses propres regles.
    const w = await monter();
    await joindre(w, DEMANDE.concept_id,
      new File([new Uint8Array([1, 2, 3, 4])], "ma-voix.ogg", { type: "audio/ogg" }));

    await bouton(w, "Produire").trigger("click");
    await flushPromises();

    const parFichier = envoi();
    expect(parFichier, "aucun POST /ingest/audio").toBeTruthy();
    expect(parFichier.champs).toEqual({
      concept_id: DEMANDE.concept_id,
      text_fr: DEMANDE.source_fr,
      text_local: "",
      // `kind` suit l'assignation : c'est LUI qui decide du catalogue dont la production
      // herite intent et cultures cote backend (#465). Un televersement qui l'oublierait
      // produirait une fiche muette.
      kind: "contenu",
    });
    expect(parFichier.type).toBe("audio/ogg");
    expect(parFichier.taille).toBe(4);
    // Le nom reel est conserve : le backend derive l'extension du MIME, mais annoncer
    // « reponse.webm » pour un fichier .ogg serait faux.
    expect(parFichier.nom).toBe("ma-voix.ogg");
  });

  it("le texte optionnel part avec le fichier, comme avec un enregistrement", async () => {
    const w = await monter();
    await w.find('input[type="text"]').setValue("kaba sene");
    await joindre(w, DEMANDE.concept_id,
      new File(["x"], "v.wav", { type: "audio/wav" }));

    await bouton(w, "Produire").trigger("click");
    await flushPromises();

    expect(envoi().champs.text_local).toBe("kaba sene");
  });

  it("un format refuse par le backend est refuse A L'ECRAN, sans rien envoyer", async () => {
    const w = await monter();

    await joindre(w, DEMANDE.concept_id,
      new File(["%PDF"], "notice.pdf", { type: "application/pdf" }));

    expect(w.text()).toContain("Format audio non accepté");
    expect(w.text()).toContain("application/pdf");
    expect(w.find("audio").exists()).toBe(false);
    expect(envoi(), "un fichier refuse ne doit rien poster").toBeNull();
  });

  it("un fichier sans type declare est refuse, pas envoye au hasard", async () => {
    const w = await monter();

    await joindre(w, DEMANDE.concept_id, new File(["x"], "sans-type", { type: "" }));

    expect(w.text()).toContain("inconnu");
    expect(w.find("audio").exists()).toBe(false);
  });

  it("joindre apres un premier fichier revoque l'URL du precedent", async () => {
    const w = await monter();
    await joindre(w, DEMANDE.concept_id, new File(["a"], "un.ogg", { type: "audio/ogg" }));
    await bouton(w, "Refaire").trigger("click");

    expect(URL.revokeObjectURL).toHaveBeenCalledWith("blob:fichier");
  });

  it("le champ de fichier est remis a zero, pour qu'un 2e choix du MEME fichier compte", async () => {
    // Sans cela, rechoisir le fichier refuse ne declenche aucun `change` : l'ecran
    // resterait muet et le locuteur croirait l'application cassee.
    const w = await monter();
    const champ = w.find(`[data-joindre="${DEMANDE.concept_id}"]`);

    await joindre(w, DEMANDE.concept_id,
      new File(["%PDF"], "notice.pdf", { type: "application/pdf" }));

    expect(champ.element.value).toBe("");
  });
});

// ---------------------------------------------------------------------------
// La liste des formats ne doit pas diverger du backend
// ---------------------------------------------------------------------------

describe("formats audio — une seule source", () => {
  it("la liste de l'ecran est EXACTEMENT celle du backend", () => {
    // Deux copies d'une meme table divergent : #531 (CULTURE_LABELS), #679
    // (ANIMAL_LABELS) et #465 (intent/cultures) l'ont montre trois fois. Ici l'ecran et
    // le backend ne peuvent pas partager de module, alors on EPINGLE : ce test lit la
    // source Python et exige l'egalite. Ajouter un format = le backend d'abord.
    // Vitest s'execute depuis wouri-lqe-web/ (vitest.config.js) : le backend est a cote.
    const source = readFileSync(
      resolve(process.cwd(), "../wouri-lqe/app/routers/ingest.py"), "utf-8");
    const ligne = source.match(/_ALLOWED_AUDIO\s*=\s*\{([^}]*)\}/);

    expect(ligne, "_ALLOWED_AUDIO introuvable dans wouri-lqe/app/routers/ingest.py")
      .toBeTruthy();
    const duBackend = [...ligne[1].matchAll(/"([^"]+)"/g)].map((m) => m[1]);
    expect([...FORMATS_AUDIO].sort()).toEqual([...duBackend].sort());
  });
});
