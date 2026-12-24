// Formats audio acceptes par l'atelier.
//
// MEME LISTE QUE LE BACKEND : `_ALLOWED_AUDIO` dans wouri-lqe/app/routers/ingest.py.
// L'ecran la connait pour refuser un fichier AVANT de l'envoyer (#689, critere 4) — sans
// quoi le locuteur recoit un 400 technique apres l'attente du televersement.
//
// Deux copies d'une meme table divergent : c'est le defaut corrige trois fois en #531,
// #679 et #465. Celle-ci est donc EPINGLEE contre la source Python par
// `src/views/RequestsView.televersement.test.js`, qui lit le fichier du backend et exige
// l'egalite. Ajouter un format = le backend d'abord, cette liste ensuite, sinon le test
// tombe.
export const FORMATS_AUDIO = [
  "audio/webm",
  "audio/ogg",
  "audio/wav",
  "audio/mpeg",
  "audio/mp4",
];

/** Attribut `accept` du selecteur de fichier : filtre le dialogue systeme, sans jamais
 *  remplacer la verification (un navigateur peut rendre un type vide ou inattendu). */
export const ACCEPT_AUDIO = FORMATS_AUDIO.join(",");

/** Le type MIME est-il accepte ? Compare sans les parametres (`;codecs=opus`). */
export function formatAccepte(mime) {
  return FORMATS_AUDIO.includes(String(mime || "").split(";")[0].trim().toLowerCase());
}
