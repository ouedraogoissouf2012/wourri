<script setup>
import { computed, onMounted, ref, watch } from "vue";
import { useRouter } from "vue-router";
import { api } from "../api.js";
import NavBar from "../components/NavBar.vue";
import Pagination from "../components/Pagination.vue";
import { usePagination } from "../composables/usePagination.js";

const router = useRouter();
const roles = ref([]);
// Deux catalogues alimentent le meme mecanisme (ADR-0047) : les phrases du corpus
// a traduire, et les concepts NLU dont le locuteur donne les mots.
const CATALOGUES = [
  { valeur: "corpus", texte: "Phrases du corpus" },
  { valeur: "nlu", texte: "Concepts NLU (mots-clés)" },
];
const catalogue = ref("corpus");
const langs = ref([]);
const lang = ref("");
const concepts = ref([]);
const selected = ref(new Set());
const recherche = ref("");
const loading = ref(false);
const msg = ref("");
const err = ref("");

/** Minuscules sans accents, pour que « mais » trouve « maïs ».
 *  Les lettres propres aux langues ivoiriennes (ɛ, ɔ, ɲ…) ne sont PAS des
 *  accents : elles traversent la normalisation intactes et restent cherchables. */
function normaliser(texte) {
  return String(texte || "")
    .normalize("NFD")
    .replace(/\p{Diacritic}/gu, "")
    .toLowerCase();
}

/** Les concepts visibles : le catalogue « Phrases du corpus » en compte 183 pour
 *  le baoulé, impossibles à parcourir à l'œil. La recherche porte sur le texte
 *  français, l'identifiant et la référence dioula. */
const conceptsAffiches = computed(() => {
  const q = normaliser(recherche.value).trim();
  if (!q) return concepts.value;
  return concepts.value.filter((c) =>
    normaliser(c.source_fr).includes(q)
    || normaliser(c.concept_id).includes(q)
    || normaliser(c.ref_dyu).includes(q));
});

// La liste est paginee, mais la SELECTION porte sur tout le filtre : « Tout cocher »
// prend les 45 concepts trouves, pas les 20 de la page affichee.
const pagination = usePagination(conceptsAffiches);

// Une nouvelle recherche repart de la premiere page : rester en page 3 d'un filtre
// qui n'a qu'une page afficherait une liste vide.
watch(recherche, () => pagination.reinitialiser());

onMounted(async () => {
  try {
    const me = await api("/auth/me");
    roles.value = me.roles || [];
    if (!(me.roles || []).includes("admin")) {
      router.push("/");
      return;
    }
    const d = await api("/coverage");
    langs.value = d.languages || [];
    if (langs.value.length) {
      lang.value = langs.value[0].code;
      await loadMissing();
    }
  } catch (e) {
    if (e.status !== 401) err.value = String(e.message || e);
  }
});

const currentLang = computed(() => langs.value.find((l) => l.code === lang.value) || null);

async function loadMissing() {
  err.value = "";
  msg.value = "";
  selected.value = new Set();
  // Une recherche héritée d'une autre langue masquerait des concepts sans raison.
  recherche.value = "";
  pagination.reinitialiser();
  concepts.value = [];
  if (!lang.value) return;
  loading.value = true;
  try {
    const d = await api("/assignments/missing?language=" + encodeURIComponent(lang.value)
      + "&catalogue=" + encodeURIComponent(catalogue.value));
    concepts.value = d.concepts || [];
  } catch (e) {
    err.value = String(e.message || e);
  } finally {
    loading.value = false;
  }
}

function toggle(cid) {
  const s = new Set(selected.value);
  s.has(cid) ? s.delete(cid) : s.add(cid);
  selected.value = s;
}
/** Coche ce qui est AFFICHÉ, en gardant ce qui l'était déjà.
 *  Sans la restriction à l'affiché, un filtre sur deux concepts suivi d'un
 *  « Tout cocher » en assignerait 183 au locuteur. Sans le cumul, une sélection
 *  faite sous un filtre précédent serait perdue en silence. */
function selectAll() {
  const s = new Set(selected.value);
  conceptsAffiches.value.forEach((c) => s.add(c.concept_id));
  selected.value = s;
}
function clearAll() {
  selected.value = new Set();
}

async function assign() {
  err.value = "";
  msg.value = "";
  const ids = [...selected.value];
  if (!ids.length) {
    err.value = "Sélectionne au moins un concept.";
    return;
  }
  try {
    const r = await api("/assignments", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
          target_language: lang.value, concept_ids: ids,
          catalogue: catalogue.value,
        }),
    });
    const bilan = `Assignés: ${r.assigned} · déjà: ${r.already} · ignorés: ${r.skipped.length}`;
    try {
      await loadMissing();
    } finally {
      // Le compte-rendu se pose APRES le rechargement, jamais avant : loadMissing()
      // remet msg a "" et s'execute jusqu'a son premier await sans rendre la main a
      // Vue — pose avant, le message etait efface avant d'etre peint une seule fois
      // (#499, #503).
      // Et dans un `finally`, donc sur TOUS les chemins : le POST a reussi, le lot est
      // parti. Si le rechargement echoue, err le dit et le compte-rendu reste — sinon
      // l'operateur relance le lot en croyant avoir tout a refaire.
      msg.value = bilan;
    }
  } catch (e) {
    err.value = String(e.message || e);
  }
}
</script>
<template>
  <div class="max-w-3xl mx-auto p-6">
    <NavBar :roles="roles" actif="/assign" />
    <h1 class="text-xl font-semibold text-wouri-700">Assigner des concepts</h1>
    <p class="text-sm text-stone-600">
      Choisis une langue, coche les concepts manquants à faire produire, envoie le lot.
    </p>
    <p v-if="err" class="text-red-700 text-sm mt-2">{{ err }}</p>
    <p v-if="msg" class="text-green-800 text-sm mt-2">{{ msg }}</p>

    <div class="mt-4 flex items-center gap-3">
      <label class="text-sm">Langue cible</label>
      <select v-model="lang" data-langue class="border rounded p-1 text-sm"
              @change="loadMissing">
        <option v-for="l in langs" :key="l.code" :value="l.code">
          {{ l.name }} ({{ l.code }}) — {{ l.covered }}/{{ l.total }} {{ l.up_to_date ? "✅" : "" }}
        </option>
      </select>

      <label class="text-sm">Catalogue</label>
      <select v-model="catalogue" class="border rounded p-1 text-sm" data-catalogue
              @change="loadMissing">
        <option v-for="c in CATALOGUES" :key="c.valeur" :value="c.valeur">{{ c.texte }}</option>
      </select>
      <span v-if="currentLang" class="text-sm text-stone-600">{{ currentLang.missing }} manquant(s)</span>
    </div>

    <div v-if="concepts.length" class="mt-3">
      <input v-model="recherche" data-recherche type="search"
        class="w-full border rounded p-2 text-sm"
        placeholder="Rechercher : texte français, identifiant (ex. generic_fallback) ou dioula" />
    </div>

    <div v-if="concepts.length" class="mt-3 text-sm space-x-3">
      <button type="button" class="underline" @click="selectAll">Tout cocher</button>
      <button type="button" class="underline" @click="clearAll">Tout décocher</button>
      <span class="text-stone-600">{{ selected.size }} sélectionné(s)</span>
      <span v-if="recherche.trim()" class="text-stone-600">
        · {{ conceptsAffiches.length }} affiché(s) sur {{ concepts.length }}
      </span>
    </div>

    <div class="mt-3 space-y-2">
      <label v-for="c in pagination.tranche.value" :key="c.concept_id"
        class="flex items-start gap-2 border rounded p-3 bg-white cursor-pointer">
        <input type="checkbox" class="mt-1" :checked="selected.has(c.concept_id)"
          @change="toggle(c.concept_id)" />
        <span>
          <span class="font-medium">{{ c.source_fr }}</span>
          <span class="block text-xs text-stone-500">
            <code>{{ c.concept_id }}</code>
            <template v-if="c.ref_dyu"> · réf. dioula : {{ c.ref_dyu }}</template>
          </span>
        </span>
      </label>
      <p v-if="loading" class="text-stone-500 text-sm">Chargement…</p>
      <p v-else-if="!concepts.length" class="text-stone-500 text-sm">
        Aucun concept à assigner (langue à jour ou tout déjà assigné).
      </p>
      <p v-else-if="!conceptsAffiches.length" class="text-stone-500 text-sm">
        Aucun concept ne correspond à « {{ recherche }} ».
      </p>
    </div>

    <Pagination :page="pagination.page.value" :pages="pagination.pages.value"
      :premier="pagination.premier.value" :dernier="pagination.dernier.value"
      :total="pagination.total.value" @aller="pagination.allerA" />

    <button v-if="concepts.length" type="button"
      class="mt-4 bg-wouri-700 text-white px-3 py-1 rounded" @click="assign">
      Assigner {{ selected.size }} concept(s) à {{ lang }}
    </button>
  </div>
</template>
