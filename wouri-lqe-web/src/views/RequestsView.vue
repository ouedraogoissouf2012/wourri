<script setup>
import { onMounted, onUnmounted, ref } from "vue";
import { useRouter } from "vue-router";
import { api } from "../api.js";
import NavBar from "../components/NavBar.vue";
// Messages du micro : partages par import avec l'enregistreur de la Dictee, jamais
// recopies — deux libelles divergents pour la meme panne sont un defaut en soi.
import {
  MESSAGE_ENREGISTREUR_INDISPONIBLE,
  MESSAGE_MICRO_REFUSE,
} from "../composables/useEnregistreur.js";
// Memes formats que le backend (epingles par un test) : refuser ici evite au locuteur
// d'attendre un televersement pour recevoir un 400 technique (#689).
import { ACCEPT_AUDIO, FORMATS_AUDIO, formatAccepte } from "../formats_audio.js";

const router = useRouter();
const me = ref({ user: "", language: "", roles: [] });
const items = ref([]);
const drafts = ref({});          // concept_id -> texte optionnel
const audios = ref({});          // concept_id -> { blob, url, mime }
const recordingFor = ref(null);  // concept_id en cours d'enregistrement
const msg = ref("");
const err = ref("");
let recorder = null;       // l'enregistreur en cours, pour « Arreter »
let demarrage = false;     // garde anti-re-entrance de startRec (await getUserMedia)
// Le flux de l'enregistrement en cours, pour le demontage SEULEMENT : `rec.onstop`
// arrete le sien, pris en portee de fermeture (#500), et ne doit pas lire cet etat.
let fluxCourant = null;
let demonte = false;       // l'ecran a disparu : ne plus rien ouvrir ni fabriquer

async function load() {
  const d = await api("/assignments");
  items.value = d.assignments || [];
}

onMounted(async () => {
  try {
    me.value = await api("/auth/me");
    await load();
  } catch (e) {
    if (e.status !== 401) err.value = String(e.message || e);
  }
});

async function startRec(cid) {
  // Garde synchrone AVANT l'await : le bouton de la ligne reste rendu pendant
  // getUserMedia (`recordingFor` n'est pose qu'apres), un double-clic ouvrirait un
  // 2e flux micro orphelin. Meme garde que DictationView, via useEnregistreur.
  if (demonte || demarrage) return;
  // Un seul enregistrement a la fois : le bouton « Enregistrer » des AUTRES lignes
  // reste affiche, et `recorder` est partage par toute la liste. Sans ce refus, un
  // clic sur une 2e demande laissait le micro de la 1re ouvert et perdait son
  // enregistrement sans un mot (#500).
  if (recordingFor.value !== null) {
    err.value = "Un enregistrement est déjà en cours — arrête-le avant d'en commencer un autre.";
    return;
  }
  demarrage = true;
  try {
    err.value = "";
    msg.value = "";
    let flux;
    try {
      flux = await navigator.mediaDevices.getUserMedia({ audio: true });
    } catch {
      err.value = MESSAGE_MICRO_REFUSE;
      return;
    }
    if (demonte) {
      // getUserMedia a rendu la main apres le demontage : le micro est ouvert et
      // personne ne le fermera.
      flux.getTracks().forEach((t) => t.stop());
      return;
    }
    try {
      const chunks = [];
      // `rec` et `flux` sont propres a CET enregistrement : `onstop` tire apres
      // « Arreter », fenetre pendant laquelle une autre ligne a pu demarrer. En lisant
      // l'etat du module, il arretait le flux de l'AUTRE ligne et laissait le sien
      // ouvert (#500).
      const rec = new MediaRecorder(flux);
      rec.ondataavailable = (e) => {
        if (e.data && e.data.size) chunks.push(e.data);
      };
      rec.onstop = () => {
        const mime = rec.mimeType || "audio/webm";
        const blob = new Blob(chunks, { type: mime });
        audios.value = { ...audios.value, [cid]: { blob, url: URL.createObjectURL(blob), mime } };
        flux.getTracks().forEach((t) => t.stop());
        if (fluxCourant === flux) fluxCourant = null;
      };
      rec.start();
      recorder = rec;
      fluxCourant = flux;
      recordingFor.value = cid;
    } catch {
      // Le micro EST deja ouvert : tout ce qui leve ici (navigateur sans
      // MediaRecorder, codec refuse, start() en mauvais etat) le laisserait ouvert
      // pour toujours, voyant allume, sans enregistrement — le defaut de #500 sur
      // un chemin plus rare. On relache avant de rendre la main.
      flux.getTracks().forEach((t) => t.stop());
      err.value = MESSAGE_ENREGISTREUR_INDISPONIBLE;
    }
  } finally {
    // Relache la garde a TOUTE sortie : le refus du micro sort par `return`, un
    // imprevu par une exception. Dans les deux cas le bouton doit redevenir
    // utilisable, jamais mort pour de bon.
    demarrage = false;
  }
}

function stopRec() {
  if (recorder && recorder.state !== "inactive") recorder.stop();
  recordingFor.value = null;
}

/** Revoque l'Object URL d'un extrait avant d'en perdre la reference : sans cela le blob
 *  reste en memoire jusqu'a la fermeture de l'onglet, et cet ecran est fait pour
 *  enchainer les enregistrements (#674). */
function oublier(cid) {
  const extrait = audios.value[cid];
  if (extrait && extrait.url) URL.revokeObjectURL(extrait.url);
}

function redo(cid) {
  oublier(cid);
  const a = { ...audios.value };
  delete a[cid];
  audios.value = a;
}

/** Joint un fichier deja enregistre ailleurs (telephone, enregistreur, session
 *  precedente) a une demande.
 *
 *  Le fichier entre dans `audios` SOUS LA MEME FORME qu'un enregistrement du navigateur
 *  — meme `{ blob, url, mime }`. C'est ce qui rend l'envoi identique par CONSTRUCTION :
 *  `produce()` n'est pas touche, donc meme route, meme `kind`, donc meme heritage
 *  intent/cultures (#465), meme empreinte de dedoublonnage et meme garde PII. Un second
 *  chemin d'envoi aurait ete une seconde porte aux regles divergentes (#689). */
function joindre(cid, ev) {
  err.value = "";
  msg.value = "";
  const fichier = ev.target.files && ev.target.files[0];
  // Le champ est remis a zero dans tous les cas : sans cela, rechoisir LE MEME fichier
  // apres un refus ne declenche aucun `change` et l'ecran reste muet.
  ev.target.value = "";
  if (!fichier) return;
  if (!formatAccepte(fichier.type)) {
    err.value = `Format audio non accepté (${fichier.type || "inconnu"}) — `
      + `formats acceptés : ${FORMATS_AUDIO.join(", ")}.`;
    return;
  }
  oublier(cid); // un extrait deja la cede la place, son Object URL est revoquee (#674)
  audios.value = {
    ...audios.value,
    [cid]: {
      blob: fichier,
      url: URL.createObjectURL(fichier),
      mime: fichier.type,
      nom: fichier.name,
    },
  };
}

// L'ecran disparait, mais le micro et les rappels de MediaRecorder lui survivent. Meme
// discipline que useEnregistreur (useEnregistreur.js:88-102), que cet ecran ne peut pas
// consommer tel quel : le composable ne porte QU'UN extrait a la fois, alors qu'ici le
// locuteur enregistre plusieurs demandes avant de les produire (`audios` par concept).
onUnmounted(() => {
  demonte = true;
  if (recorder) {
    // Inconditionnel, et AVANT stop() : stop() passe a « inactive » tout de suite mais
    // onstop tire plus tard — apres « Arreter » il serait encore en vol et creerait une
    // Object URL que plus personne ne revoquerait.
    recorder.ondataavailable = null;
    recorder.onstop = null;
    if (recorder.state !== "inactive") recorder.stop();
  }
  if (fluxCourant) fluxCourant.getTracks().forEach((t) => t.stop());
  fluxCourant = null;
  Object.keys(audios.value).forEach(oublier);
});

async function produce(a) {
  err.value = "";
  msg.value = "";
  const rec = audios.value[a.concept_id];
  if (!rec) {
    err.value = "Enregistre d'abord ta voix (bouton 🎙️).";
    return;
  }
  const ext = rec.mime.includes("ogg") ? "ogg" : "webm";
  const nom = rec.nom || "reponse." + ext;
  const fd = new FormData();
  fd.append("concept_id", a.concept_id);
  fd.append("text_fr", a.source_fr);
  fd.append("text_local", (drafts.value[a.concept_id] || "").trim());
  // Ce que l'assignation demande : une phrase ou un mot-clé (ADR-0047).
  fd.append("kind", a.kind || "contenu");
  fd.append("audio", rec.blob, nom);
  try {
    const r = await api("/ingest/audio", { method: "POST", body: fd });
    msg.value = r.duplicate
      ? "Déjà enregistré pour ce concept."
      : "Envoyé ✓ — en attente d'acceptation.";
    redo(a.concept_id);
    drafts.value[a.concept_id] = "";
    await load();
  } catch (e) {
    err.value = String(e.message || e);
  }
}
</script>
<template>
  <div class="max-w-3xl mx-auto p-6">
    <header class="flex justify-between items-start gap-4">
      <div>
        <h1 class="text-xl font-semibold text-wouri-700">Mes demandes</h1>
        <p class="text-sm text-stone-600">{{ me.user }} · langue <code>{{ me.language }}</code></p>
      </div>
    </header>
    <NavBar :roles="me.roles || []" actif="/demandes" />
    <p class="text-sm text-stone-600 mt-2">
      Pour chaque demande : lis la consigne (français), puis <strong>enregistre ta voix</strong> dans ta langue.
      Le texte est facultatif.
    </p>
    <p v-if="msg" class="mt-3 text-green-800 text-sm">{{ msg }}</p>
    <p v-if="err" class="mt-3 text-red-700 text-sm">{{ err }}</p>

    <div class="mt-4 space-y-3">
      <article v-for="a in items" :key="a.concept_id" class="border rounded p-3 bg-white">
        <p v-if="a.kind === 'mot_cle'" class="text-xs font-semibold uppercase text-wouri-700"
           data-demande="mot_cle">Un mot pour ce sens</p>
        <p class="font-medium">{{ a.source_fr }}</p>
        <p v-if="a.ref_dyu" class="text-xs text-stone-500" data-ref>
          En dioula on dit : <em>{{ a.ref_dyu }}</em> — à titre de repère, ne pas recopier.
        </p>
        <p class="text-xs text-stone-500"><code>{{ a.concept_id }}</code></p>

        <input v-model="drafts[a.concept_id]" type="text"
          :placeholder="'Texte en ' + me.language + ' (facultatif)'"
          class="mt-2 w-full border rounded p-2 text-sm" />

        <div class="mt-2 flex items-center gap-2 flex-wrap">
          <button v-if="recordingFor !== a.concept_id && !audios[a.concept_id]" type="button"
            class="border px-3 py-1 rounded" @click="startRec(a.concept_id)">🎙️ Enregistrer</button>
          <label v-if="recordingFor !== a.concept_id && !audios[a.concept_id]"
            class="border px-3 py-1 rounded cursor-pointer text-sm">
            📎 Joindre un fichier
            <input type="file" class="hidden" :accept="ACCEPT_AUDIO"
              :data-joindre="a.concept_id" @change="joindre(a.concept_id, $event)" />
          </label>
          <button v-if="recordingFor === a.concept_id" type="button"
            class="border px-3 py-1 rounded bg-red-600 text-white" @click="stopRec">⏹️ Arrêter</button>
          <template v-if="audios[a.concept_id]">
            <audio :src="audios[a.concept_id].url" controls class="h-8"></audio>
            <button type="button" class="underline text-sm" @click="redo(a.concept_id)">Refaire</button>
          </template>
        </div>

        <button type="button" class="mt-2 bg-wouri-700 text-white px-3 py-1 rounded disabled:opacity-50"
          :disabled="recordingFor === a.concept_id || !audios[a.concept_id]"
          @click="produce(a)">Produire</button>
      </article>
      <p v-if="!items.length" class="text-stone-500 text-sm">Aucune demande ouverte.</p>
    </div>
  </div>
</template>
