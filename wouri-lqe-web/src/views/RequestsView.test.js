// Écran « Mes demandes » : le locuteur répond à une assignation (ADR-0047).
//
// Deux catalogues alimentent le même écran — une phrase du corpus, ou un mot pour un
// concept NLU. Le repère dioula est affiché, jamais à recopier (ADR-0046).

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { flushPromises, mount } from "@vue/test-utils";
import RequestsView from "./RequestsView.vue";

const { apiMock } = vi.hoisted(() => ({ apiMock: vi.fn() }));
vi.mock("../api.js", () => ({ api: apiMock }));
vi.mock("vue-router", () => ({ useRouter: () => ({ push: vi.fn() }) }));

const MOT = {
  concept_id: "TEMPS_METEO", source_fr: "météo",
  kind: "mot_cle", ref_dyu: "tile, foroko",
};
const PHRASE = { concept_id: "cacao_001", source_fr: "Plantez en début de saison.", kind: "contenu" };

function routes(assignments) {
  apiMock.mockImplementation(async (path) => {
    if (path === "/assignments") return { assignments };
    if (path === "/auth/me") return { user: "loc", language: "bci", roles: ["ingest"] };
    return {};
  });
}

beforeEach(() => apiMock.mockReset());

describe("RequestsView — demander un mot pour un concept", () => {
  it("annonce qu'on attend un mot et montre le repère dioula", async () => {
    routes([MOT]);
    const w = mount(RequestsView);
    await flushPromises();

    expect(w.find('[data-demande="mot_cle"]').exists()).toBe(true);
    expect(w.text()).toContain("météo");
    const ref = w.find("[data-ref]");
    expect(ref.exists()).toBe(true);
    expect(ref.text()).toContain("tile, foroko");
    // la consigne de ne pas recopier doit être visible, c'est une règle du projet
    expect(ref.text()).toContain("ne pas recopier");
  });

  it("une phrase du corpus reste présentée comme avant", async () => {
    routes([PHRASE]);
    const w = mount(RequestsView);
    await flushPromises();

    expect(w.find('[data-demande="mot_cle"]').exists()).toBe(false);
    expect(w.find("[data-ref]").exists()).toBe(false);
    expect(w.text()).toContain("Plantez en début de saison.");
  });
});


// ---------------------------------------------------------------------------
// Cycle micro (#500)
// ---------------------------------------------------------------------------
//
// Ce qui casse en silence ici : `recorder` et `stream` etaient au scope du module,
// partages par TOUTES les lignes de la liste, et les pistes n'etaient arretees que
// dans `recorder.onstop`, sur le `stream` COURANT. Un `stream` ecrase n'etait donc
// jamais arrete : micro ouvert jusqu'a la fermeture de l'onglet, voyant du
// navigateur allume, sur une application de collecte de voix.
//
// Le double de MediaRecorder est ASYNCHRONE a dessein (lecon de #634) : un double
// qui tire `onstop` depuis `stop()` masque exactement ce genre de fuite, puisque la
// liberation des pistes arrive alors avant tout entrelacement possible. Ici `stop()`
// passe a « inactive » tout de suite — comme le vrai — et les evenements ne tirent
// que lorsque le test appelle `tirer()`.
class MediaRecorderDiffere {
  static instances = [];

  constructor(flux) {
    this.flux = flux;
    this.state = "inactive";
    this.mimeType = "audio/ogg;codecs=opus";
    this.ondataavailable = null;
    this.onstop = null;
    MediaRecorderDiffere.instances.push(this);
  }

  start() {
    this.state = "recording";
  }

  stop() {
    this.state = "inactive"; // evenements encore en vol
  }

  tirer() {
    if (this.ondataavailable) {
      this.ondataavailable({ data: new Blob(["audio"], { type: this.mimeType }) });
    }
    if (this.onstop) this.onstop();
  }
}

let pistes; // une MediaStreamTrack par flux ouvert, dans l'ordre d'ouverture
let urls; // compteur d'Object URL creees, pour en donner une distincte a chaque extrait
let getUserMedia;
let attentes; // resolveurs des getUserMedia en vol (mode differe)

function fluxNeuf() {
  const piste = { stop: vi.fn() };
  pistes.push(piste);
  return { getTracks: () => [piste] };
}

/** getUserMedia qui rend la main tout de suite. */
function microImmediat() {
  getUserMedia.mockImplementation(async () => fluxNeuf());
}

/** getUserMedia suspendu : c'est la fenetre pendant laquelle le bouton reste rendu. */
function microEnAttente() {
  getUserMedia.mockImplementation(() => new Promise((r) => attentes.push(() => r(fluxNeuf()))));
}

async function servirLeMicro() {
  attentes.splice(0).forEach((f) => f());
  await flushPromises();
}

/** Nombre de pistes micro ouvertes et jamais arretees : 0 attendu, toujours. */
function pistesOuvertes() {
  return pistes.filter((p) => p.stop.mock.calls.length === 0).length;
}

function boutonEnregistrer(w, cid) {
  const article = w.findAll("article").find((a) => a.text().includes(cid));
  if (!article) throw new Error("ligne " + cid + " absente");
  const b = article.findAll("button").find((x) => x.text().includes("Enregistrer"));
  return b || { exists: () => false };
}

function boutonArreter(w) {
  const b = w.findAll("button").find((x) => x.text().includes("Arrêter"));
  return b || { exists: () => false };
}

async function monter(assignments) {
  routes(assignments);
  const w = mount(RequestsView);
  await flushPromises();
  return w;
}

describe("RequestsView — cycle micro", () => {
  beforeEach(() => {
    MediaRecorderDiffere.instances = [];
    pistes = [];
    attentes = [];
    getUserMedia = vi.fn();
    microImmediat();
    Object.defineProperty(navigator, "mediaDevices", {
      configurable: true, writable: true, value: { getUserMedia },
    });
    vi.stubGlobal("MediaRecorder", MediaRecorderDiffere);
    // Une URL DISTINCTE par extrait : sans cela on ne peut pas verifier QUELLE URL
    // est revoquee, seulement qu'il y en a eu une.
    urls = 0;
    vi.spyOn(URL, "createObjectURL").mockImplementation(() => `blob:extrait-${++urls}`);
    vi.spyOn(URL, "revokeObjectURL").mockImplementation(() => {});
  });

  afterEach(() => {
    delete navigator.mediaDevices;
    vi.restoreAllMocks();
  });

  it("double-clic pendant getUserMedia : un seul flux, aucune piste orpheline", async () => {
    // Le bouton reste rendu pendant l'await : `recordingFor` n'est pose qu'apres.
    microEnAttente();
    const w = await monter([MOT]);

    const bouton = boutonEnregistrer(w, "TEMPS_METEO");
    bouton.trigger("click");
    bouton.trigger("click");
    await servirLeMicro();

    await boutonArreter(w).trigger("click");
    MediaRecorderDiffere.instances.forEach((r) => r.tirer());
    await flushPromises();

    expect(pistesOuvertes(), "piste(s) micro laissee(s) ouverte(s)").toBe(0);
    expect(getUserMedia).toHaveBeenCalledTimes(1);
    expect(MediaRecorderDiffere.instances).toHaveLength(1);
  });

  it("une 2e demande pendant un enregistrement est refusee, la 1re n'est pas perdue", async () => {
    const w = await monter([MOT, PHRASE]);

    await boutonEnregistrer(w, "TEMPS_METEO").trigger("click");
    await flushPromises();
    expect(boutonArreter(w).exists()).toBe(true);

    await boutonEnregistrer(w, "cacao_001").trigger("click");
    await flushPromises();

    expect(getUserMedia).toHaveBeenCalledTimes(1); // aucun 2e flux ouvert
    expect(MediaRecorderDiffere.instances).toHaveLength(1);
    expect(w.text()).toContain("Un enregistrement est déj\u00e0 en cours");

    // l'enregistrement de la 1re demande arrive bien a son terme
    await boutonArreter(w).trigger("click");
    MediaRecorderDiffere.instances[0].tirer();
    await flushPromises();

    expect(w.find("audio").exists()).toBe(true);
    expect(pistesOuvertes(), "piste(s) micro laissee(s) ouverte(s)").toBe(0);
  });

  it("la 2e demande passe une fois la 1re arretee, chacune avec SON flux", async () => {
    // La garde ne doit pas bloquer le cas legitime. Cas le plus serre : le 2e
    // enregistrement demarre pendant que le `onstop` du 1er est encore en vol.
    const w = await monter([MOT, PHRASE]);

    await boutonEnregistrer(w, "TEMPS_METEO").trigger("click");
    await flushPromises();
    await boutonArreter(w).trigger("click"); // onstop pas encore tire

    await boutonEnregistrer(w, "cacao_001").trigger("click");
    await flushPromises();

    expect(getUserMedia).toHaveBeenCalledTimes(2);
    MediaRecorderDiffere.instances[0].tirer(); // le 1er rend son extrait apres coup
    await flushPromises();
    // chaque onstop arrete SON flux, jamais le flux courant d'un autre
    expect(pistes[0].stop).toHaveBeenCalledTimes(1);
    expect(pistes[1].stop).not.toHaveBeenCalled(); // la 2e enregistre encore

    await boutonArreter(w).trigger("click");
    MediaRecorderDiffere.instances[1].tirer();
    await flushPromises();

    expect(pistesOuvertes(), "piste(s) micro laissee(s) ouverte(s)").toBe(0);
    expect(w.findAll("audio")).toHaveLength(2);
  });

  // --- demontage (#674) ---
  //
  // Quitter l'ecran est un TROISIEME chemin, distinct du cycle ci-dessus : l'ecran
  // disparait, mais le micro et les rappels de MediaRecorder, eux, survivent. Le double
  // differe est indispensable ici — avec un double synchrone, le `onstop` « encore en
  // vol » au moment du demontage n'existe tout simplement pas (lecon de #634 et #500).

  /** Enregistre une demande jusqu'a l'extrait pret. */
  async function enregistrerEtArreter(w, cid) {
    await boutonEnregistrer(w, cid).trigger("click");
    await flushPromises();
    await boutonArreter(w).trigger("click");
    MediaRecorderDiffere.instances[MediaRecorderDiffere.instances.length - 1].tirer();
    await flushPromises();
  }

  it("demontage PENDANT un enregistrement : micro relache, aucun extrait fabrique", async () => {
    const w = await monter([MOT]);
    await boutonEnregistrer(w, "TEMPS_METEO").trigger("click");
    await flushPromises();

    w.unmount();
    MediaRecorderDiffere.instances[0].tirer(); // les rappels tirent apres le demontage
    await flushPromises();

    expect(pistesOuvertes(), "piste(s) micro laissee(s) ouverte(s)").toBe(0);
    // On ne fabrique pas un extrait que plus personne ne verra, et dont l'URL ne
    // serait jamais revoquee.
    expect(URL.createObjectURL).not.toHaveBeenCalled();
  });

  it("demontage pendant l'attente du micro : le flux obtenu ensuite est relache", async () => {
    microEnAttente();
    const w = await monter([MOT]);
    boutonEnregistrer(w, "TEMPS_METEO").trigger("click");

    w.unmount();
    await servirLeMicro(); // getUserMedia rend la main APRES le demontage

    expect(pistes, "le flux a bien ete obtenu").toHaveLength(1);
    expect(pistesOuvertes(), "piste(s) micro laissee(s) ouverte(s)").toBe(0);
    expect(MediaRecorderDiffere.instances).toHaveLength(0);
  });

  it("demontage apres « Arreter », onstop encore en vol : aucune URL orpheline", async () => {
    const w = await monter([MOT]);
    await boutonEnregistrer(w, "TEMPS_METEO").trigger("click");
    await flushPromises();
    await boutonArreter(w).trigger("click"); // etat « inactive », evenements en vol

    w.unmount();
    MediaRecorderDiffere.instances[0].tirer();
    await flushPromises();

    expect(URL.createObjectURL).not.toHaveBeenCalled();
    expect(pistesOuvertes(), "piste(s) micro laissee(s) ouverte(s)").toBe(0);
  });

  it("demontage avec des extraits prets : toutes leurs URL sont revoquees", async () => {
    const w = await monter([MOT, PHRASE]);
    await enregistrerEtArreter(w, "TEMPS_METEO");
    await enregistrerEtArreter(w, "cacao_001");
    expect(w.findAll("audio")).toHaveLength(2);

    w.unmount();

    expect(URL.revokeObjectURL).toHaveBeenCalledWith("blob:extrait-1");
    expect(URL.revokeObjectURL).toHaveBeenCalledWith("blob:extrait-2");
    expect(pistesOuvertes(), "piste(s) micro laissee(s) ouverte(s)").toBe(0);
  });

  it("« Refaire » revoque l'URL de l'extrait abandonne", async () => {
    // L'ecran est fait pour enchainer : sans revocation, un blob par essai reste en
    // memoire jusqu'a la fermeture de l'onglet.
    const w = await monter([MOT]);
    await enregistrerEtArreter(w, "TEMPS_METEO");

    await w.findAll("button").find((b) => b.text().includes("Refaire")).trigger("click");

    expect(URL.revokeObjectURL).toHaveBeenCalledWith("blob:extrait-1");
  });

  it("un envoi reussi revoque l'URL de l'extrait consomme", async () => {
    const w = await monter([MOT]);
    await enregistrerEtArreter(w, "TEMPS_METEO");

    await w.findAll("button").find((b) => b.text().includes("Produire")).trigger("click");
    await flushPromises();

    expect(w.text()).toContain("Envoyé");
    expect(URL.revokeObjectURL).toHaveBeenCalledWith("blob:extrait-1");
  });

  it("MediaRecorder qui leve : le flux obtenu est relache, le bouton n'est pas mort", async () => {
    // Le flux EST obtenu avant que le constructeur ne leve : sans relache explicite,
    // le micro reste ouvert — le defaut meme de #500, sur un chemin plus rare.
    const w = await monter([MOT]);
    vi.stubGlobal("MediaRecorder", class {
      constructor() {
        throw new Error("MediaRecorder non pris en charge");
      }
    });

    await boutonEnregistrer(w, "TEMPS_METEO").trigger("click");
    await flushPromises();

    expect(pistes, "le flux avait bien ete obtenu").toHaveLength(1);
    expect(pistesOuvertes(), "piste(s) micro laissee(s) ouverte(s)").toBe(0);
    expect(w.text()).toContain("ne sait pas enregistrer");
    expect(boutonArreter(w).exists()).toBe(false);

    // la garde ne doit pas laisser le bouton mort pour de bon
    vi.stubGlobal("MediaRecorder", MediaRecorderDiffere);
    await boutonEnregistrer(w, "TEMPS_METEO").trigger("click");
    await flushPromises();

    expect(boutonArreter(w).exists()).toBe(true);
    expect(pistes).toHaveLength(2);
  });

  it("micro refuse : message, aucune piste ouverte, nouvel essai possible", async () => {
    const w = await monter([MOT]);
    getUserMedia.mockRejectedValueOnce(new DOMException("denied", "NotAllowedError"));

    await boutonEnregistrer(w, "TEMPS_METEO").trigger("click");
    await flushPromises();

    expect(w.text()).toContain("Micro non autorisé");
    expect(pistes).toHaveLength(0);

    // la garde ne doit pas laisser le bouton mort apres un refus
    await boutonEnregistrer(w, "TEMPS_METEO").trigger("click");
    await flushPromises();
    expect(getUserMedia).toHaveBeenCalledTimes(2);
    expect(boutonArreter(w).exists()).toBe(true);
  });
});
