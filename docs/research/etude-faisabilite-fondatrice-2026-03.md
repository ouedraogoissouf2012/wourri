# Agent IA vocal pour agriculteurs ivoiriens : feuille de route technique complète

**Un agent conversationnel vocal en Dioula est réalisable dès aujourd'hui grâce aux modèles Bambara existants, pour un budget d'environ 100 000 $ et un calendrier de 12 à 15 mois.** Le Dioula, mutuellement intelligible avec le Bambara, bénéficie d'un écosystème ASR en plein essor — les modèles MALIBA-AI et Meta MMS atteignent déjà des taux d'erreur de 19-25 % après fine-tuning. Le Baoulé et l'Adioukrou, en revanche, sont des langues à « ressources zéro » qui nécessiteront une collecte de données conséquente. L'approche recommandée : démarrer exclusivement en Dioula via WhatsApp (notes vocales, dont les conversations de service sont gratuites), puis étendre progressivement. L'idée d'une « langue intermédiaire » doit être abandonnée au profit du fine-tuning de modèles fondation et du transfer learning.

---

## Les modèles ASR pour le Dioula existent déjà — grâce au Bambara

Le paysage de la reconnaissance vocale pour les langues ivoiriennes est radicalement asymétrique. Le Dioula est dans une position favorable car il appartient au continuum linguistique Manding avec le Bambara, langue pour laquelle une communauté active (RobotsMali, MALIBA-AI, Djelia) a construit des ressources substantielles. Le Baoulé et l'Adioukrou partent de zéro.

**Meta MMS** (Massively Multilingual Speech) est le modèle le plus prometteur pour un démarrage rapide. Couvrant **1 100+ langues** dont le Bambara et le Dioula, il atteint un WER de **19,0 %** après fine-tuning sur seulement 20 heures de données Bambara — le meilleur ratio performance/données parmi tous les modèles testés. Son architecture à adaptateurs permet d'ajouter une langue avec un coût computationnel minimal. Le modèle est open source sous licence MIT sur HuggingFace (`facebook/mms-1b-all`).

**OpenAI Whisper**, sans fine-tuning, est catastrophique sur le Bambara — WER supérieur à **100 %** (le modèle hallucine dans d'autres langues). Mais une fois fine-tuné, il devient compétitif. Le modèle **MALIBA-AI/bambara-asr-v2** (Whisper-large-v2 fine-tuné) atteint un WER de **25,07 %** et un CER de **11,42 %**, avec un avantage crucial : il gère le **code-switching Bambara-français**, omniprésent en Côte d'Ivoire. C'est le meilleur point de départ pour un prototype Dioula.

**Djelia** propose le meilleur CER (**13,00 %**) sur le benchmark Bambara de février 2026, et offre une plateforme API complète (ASR + TTS + traduction) via djelia.cloud. Pour les données d'entraînement, le dataset **AfVoices** de RobotsMali offre **612 heures** de parole spontanée en Bambara — la plus grande ressource disponible. Mozilla Common Voice collecte également des données en « Dioula ye », bien que le volume reste faible.

Pour le Baoulé (famille Kwa, non apparentée au Manding), Google Translate le supporte désormais en texte, et le modèle MMS pourrait le couvrir via ses données religieuses, mais **aucun modèle ASR dédié n'existe**. L'Adioukrou (~150 000 locuteurs) est dans une situation encore plus précaire. Ces deux langues nécessiteront une collecte de données de terrain avant tout développement.

| Modèle | Dioula/Bambara | WER (fine-tuné) | Licence | Atout clé |
|--------|---------------|-----------------|---------|-----------|
| Meta MMS-1b-all | ✅ | 19,0 % (20h) | MIT | Meilleur ratio données/performance |
| MALIBA-AI bambara-asr-v2 | ✅ | 25,07 % | Apache 2.0 | Code-switching français |
| Djelia asr-v2 | ✅ | 47,5 % WER / 13,0 % CER | Open | Plateforme API complète |
| RobotsMali Soloni-114M | ✅ | 48,32 % | Open | Léger (114M params) |
| Google USM | ✅ (Bambara) | <30 % (estimé) | Propriétaire | Non accessible publiquement |

---

## L'approche RAG phonétique est faisable — mais secondaire au fine-tuning

L'idée d'utiliser un système RAG avec des embeddings phonétiques pour gérer les variations dialectales est techniquement fondée. Le système **LA-RAG** (2024) a démontré son efficacité précisément sur des **dialectes chinois**, en utilisant des datastores acoustiques token-par-token pour corriger les sorties ASR. **WavRAG** (ACL 2025) va plus loin en contournant entièrement la transcription, travaillant directement sur des embeddings audio dans une base vectorielle FAISS.

L'architecture fonctionnerait ainsi pour le domaine agricole ivoirien : enregistrer les termes du domaine (noms de cultures, actions agricoles, conditions météo) prononcés par des locuteurs de différents dialectes → extraire des embeddings acoustiques via wav2vec 2.0 → stocker dans FAISS indexé par signification canonique → à l'inférence, l'audio du paysan est embedé et le nearest-neighbor retrieval mappe la prononciation dialectale vers le sens correct. Les **Acoustic Word Embeddings** (AWE) permettent de projeter des segments audio de longueur variable dans un espace vectoriel fixe où les prononciations d'un même mot, quel que soit l'accent, se retrouvent proches.

Cependant, **cette approche doit être un complément, pas le cœur du système**. Le fine-tuning de modèles fondation (MMS, Whisper) sur des données locales est plus efficace et mieux documenté. Le RAG phonétique est pertinent comme couche de correction pour le vocabulaire agricole spécifique — noms de cultures locales, termes techniques — que les modèles généralistes ne connaissent pas. L'approche recommandée par ordre de priorité :

1. **Fine-tuning de MMS/Whisper** sur données Dioula collectées (impact maximal)
2. **RAG phonétique** pour le vocabulaire agricole de domaine (complément)
3. **Normalisation IPA** via PanPhon/Epitran comme couche de similarité phonétique (outil)
4. **Adaptation régionale GLoRIA** conditionnée par métadonnées géographiques (phase avancée)

---

## Abandonner l'idée de « langue intermédiaire »

L'idée de créer une nouvelle langue intermédiaire pour normaliser les dialectes est séduisante intellectuellement mais **fortement déconseillée**. Trois raisons fondamentales l'invalident. Premièrement, le Baoulé (famille Kwa) et l'Adioukrou (famille Kwa/Kru) sont **génétiquement non apparentés** au Dioula (famille Mandé) — concevoir une représentation unifiée entre ces familles linguistiques est un défi de recherche fondamentale, pas un projet d'ingénierie. Deuxièmement, toute normalisation explicite détruit de l'information : les distinctions tonales, les patterns phonologiques porteurs de sens disparaissent. Troisièmement, les modèles auto-supervisés modernes (wav2vec 2.0, MMS) apprennent **implicitement** des représentations cross-dialectales sans normalisation explicite.

Le transfer learning entre langues Manding est en revanche très prometteur. Bambara, Dioula et Malinké forment un **continuum dialectal mutuellement intelligible**. Les recherches montrent que l'ajout de données d'une langue Manding apparentée (comme le Fulfulde Maasina) améliore le WER Bambara de **6,7 %** — l'effet serait encore plus fort avec du Dioula, linguistiquement plus proche. La stratégie optimale : partir des modèles Bambara existants, fine-tuner avec 10-20 heures de Dioula ivoirien, et traiter le Baoulé/Adioukrou séparément via MMS multilingue.

---

## Des projets similaires en Afrique de l'Ouest éclairent la voie

Au moins six projets majeurs ont abordé ce même défi, offrant des leçons précieuses.

**Farmerline/Darli AI** (Ghana, TIME Best Inventions 2024) est le plus proche analogue. Couvrant **27 langues** et atteignant **2,3 millions d'agriculteurs**, Darli AI combine IVR conversationnel et chatbot WhatsApp avec GenAI. Leçon clé : Farmerline a **abandonné le SMS dès le départ** car les agriculteurs illettrés ne pouvaient pas lire. Les agriculteurs sont **60 % plus susceptibles d'adopter** les techniques quand elles sont délivrées dans leur langue maternelle. Le modèle hybride « agents de terrain + IA vocale » produit les meilleurs résultats.

**Viamo/AVA** (29 pays, 120 millions d'abonnés) offre le modèle de distribution le plus scalable. Leur service **3-2-1** fonctionne sur n'importe quel téléphone basique via IVR gratuit, grâce à des partenariats avec les opérateurs télécoms (Orange, Airtel). Leur nouveau produit **AVA** (Ask Viamo Anything) combine IVR et IA générative pour des réponses en temps réel — sur téléphone basique, sans internet. Viamo opère déjà massivement en **Afrique francophone** (Sénégal, Mali, Niger, Burkina Faso) avec des bureaux locaux et des intégrations Orange — le même opérateur dominant en Côte d'Ivoire.

**Jokalante/NAFOORE** (Sénégal) est particulièrement pertinent pour le contexte francophone. Leur plateforme délivre des conseils agro-écologiques via radio, IVR et maintenant un **chatbot vocal GenAI sur WhatsApp** en Wolof, Pulaar et Mandingue. Leur dataset **Kallaama** (125 heures de parole agricole transcrite en Wolof/Pulaar/Sérère) publié via Lacuna Fund fournit un modèle méthodologique directement réplicable pour les langues ivoiriennes.

**Farm Radio International/Longa** opère **déjà en Côte d'Ivoire** et développe un outil ASR spécifiquement pour le **Bambara** (via le projet Longa). Leur réseau de 203 stations radio et la plateforme Uliza Interactive pour les messages vocaux des agriculteurs en font un partenaire naturel.

**UlangiziAI** (Malawi) offre le meilleur modèle d'architecture : chatbot WhatsApp acceptant notes vocales et photos, utilisant Meta MMS pour la transcription en Chichewa, RAG sur un guide agricole de 450 pages, et des « farmer support agents » locaux munis de smartphones pour servir les agriculteurs sans smartphone. Ce modèle d'agents intermédiaires est directement applicable en Côte d'Ivoire.

**Constat critique** : aucun projet d'IA vocale agricole n'existe spécifiquement en Côte d'Ivoire en mars 2026. Orange mAgri offre des services basiques (SMS, USSD, IVR pré-enregistré) mais sans IA. C'est une opportunité de marché significative.

---

## Architecture technique : WhatsApp voice notes d'abord, gratuitement

La découverte la plus impactante pour le budget du projet : depuis novembre 2024, **toutes les conversations de service WhatsApp sont gratuites**. Quand un agriculteur envoie une note vocale, l'ensemble de la fenêtre de 24 heures — y compris les réponses audio — ne coûte rien côté Meta. C'est un avantage décisif pour le modèle économique.

Le pipeline MVP recommandé fonctionne ainsi :

```
Agriculteur envoie note vocale (OGG/Opus) sur WhatsApp
    → Webhook WhatsApp Cloud API → Serveur (Europe, Paris)
    → Download audio → FFmpeg → WAV
    → Détection de langue (Meta MMS LID, 4000+ langues)
    → STT : Dioula → Djelia/MALIBA-AI | Français → Whisper
    → Traduction → Français si nécessaire
    → LLM + RAG (base de connaissances agricoles CI)
    → Génération réponse
    → TTS : Dioula → MALIBA-AI TTS | Français → Google TTS
    → Conversion OGG/Opus → Envoi note vocale
Agriculteur reçoit réponse vocale (6-16 secondes de latence)
```

Pour la Phase 2, le **WhatsApp Business Calling API** (lancé juillet 2025) permet de recevoir des appels vocaux directement dans WhatsApp. Les **appels entrants sont gratuits mondialement**, et la Côte d'Ivoire n'est pas sur la liste d'exclusion. Cela élimine le besoin d'un fournisseur téléphonique séparé pour cette phase. Twilio est le BSP recommandé car il supporte à la fois le messaging, le calling WhatsApp et les appels PSTN vers la CI (~0,30-0,50 $/minute). **Africa's Talking** couvre également la Côte d'Ivoire avec des tarifs potentiellement plus avantageux pour les appels PSTN.

Pour le TTS (synthèse vocale), **MALIBA-AI Bambara TTS** offre une synthèse haute-fidélité avec 10 locuteurs authentiques, en open source. **LAfricaMobile** propose un TTS commercial spécifiquement en Dioula, adapté à l'IVR. Meta MMS TTS couvre le Bambara parmi ses 1 100+ langues mais avec un seul locuteur par langue.

| Composant | MVP | Coût mensuel estimé |
|-----------|-----|-------------------|
| WhatsApp API (conversations service) | Gratuit | 0 $ |
| BSP (Turn.io ou Cloud API direct) | Plateforme | 80-300 $ |
| STT (Djelia.cloud ou auto-hébergé) | API ou GPU | 72-150 $ |
| LLM (GPT-4o ou Claude API) | Par interaction | 120-360 $ |
| TTS (MALIBA-AI auto-hébergé) | GPU hosting | 100 $ |
| Cloud hosting (serveur, stockage) | Europe (Paris) | 100-200 $ |
| **Total MVP (1 000 agriculteurs)** | | **540-1 060 $/mois** |

---

## Collecte de données : le goulot d'étranglement est la transcription

Pour le Dioula, le MVP nécessite **10-15 heures** de parole transcrite ; la production nécessite **50-100 heures**. L'écosystème Bambara existant (AfVoices 612h, Jeli-ASR 30h, Common Voice Dioula) réduit considérablement l'effort, mais ces données devront être complétées par de la parole spécifiquement ivoirienne couvrant le vocabulaire agricole et les accents locaux. Pour le Baoulé et l'Adioukrou, les mêmes volumes sont nécessaires mais partent de zéro.

La méthodologie recommandée combine quatre approches. **L'élicitation par images** (scènes agricoles, marchés, météo) fonctionne avec des locuteurs non lettrés — l'outil **Lig-Aikuma** sur Android est conçu pour cela. **L'enregistrement de conversations naturelles** entre agriculteurs produit de la parole spontanée, plus représentative que la lecture. **L'exploitation d'archives radio** (technique validée par Doumbouya et al., 2021) est particulièrement pertinente pour le Dioula, langue véhiculaire largement utilisée à la radio ivoirienne. Enfin, **Mozilla Common Voice** peut être utilisé pour les locuteurs lettrés.

Le **défi majeur est la transcription** : une étude de 2025 sur le Bambara (Diarra et al.) documente **30 à 36 heures de travail humain** pour transcrire 1 heure de parole. La pénurie de personnes lettrées en Dioula/Baoulé/Adioukrou aggrave ce ratio. La mitigation : utiliser une transcription assistée par ASR — générer des ébauches avec MMS, puis faire corriger par des humains, réduisant le temps de moitié environ.

Le consentement communautaire est essentiel. Le protocole doit inclure un consentement verbal enregistré (pas écrit, vu l'analphabétisme), une explication claire en langue locale, l'approbation des chefs de village, une compensation équitable des participants (5-10 $ par locuteur), et un engagement sur la propriété communautaire des données. Le modèle de licence **Nwulite Obodo**, développé spécifiquement pour les datasets de langues africaines, offre un cadre juridique adapté.

---

## Budget de ~107 000 $ et calendrier de 12-15 mois pour le MVP

Le projet est réaliste pour une équipe débutante, à condition de respecter trois conditions non négociables : **recruter un ingénieur ML** (même à temps partiel ou en freelance), **commencer exclusivement par le Dioula**, et **s'appuyer sur la communauté Masakhane/RobotsMali** pour le support technique.

Le budget total se décompose ainsi : la collecte de données représente **57 000 $** (dont 27 000 $ pour la transcription seule — le poste le plus lourd), le développement des modèles **15 000 $**, le développement MVP **9 000 $**, et les tests terrain **8 600 $**, plus 20 % de contingence. Les coûts opérationnels mensuels post-lancement se situent entre **800 et 1 800 $** pour 1 000 agriculteurs.

- **Mois 1-6** : Recrutement linguistes, collecte de données Dioula (10-15h), début transcription, tests baseline avec MMS sur données Bambara existantes
- **Mois 5-8** : Recrutement ingénieur ML, fine-tuning MMS adapters + Whisper sur données Dioula, premiers benchmarks WER
- **Mois 8-10** : Construction pipeline vocal (ASR → RAG → TTS), intégration WhatsApp, base de connaissances agricoles (partenariat ANADER/CNRA)
- **Mois 10-12** : Déploiement test auprès de 20-50 agriculteurs, itération sur précision et design conversationnel
- **Mois 12-15** : V1.0 prête pour déploiement élargi, début collecte données Baoulé

L'équipe minimale comprend : un chef de projet (existant), **un ingénieur ML** (1 500-3 000 $/mois, peut être distant), trois linguistes natifs (500-1 000 $/mois chacun), un coordinateur terrain (600-1 000 $/mois), 5-10 collecteurs de données (200-400 $/mois), 5-10 transcripteurs par langue (300-600 $/mois), et un développeur backend (800-2 000 $/mois).

Les tutoriels HuggingFace pour le fine-tuning MMS (`huggingface.co/blog/mms_adapters`) et Whisper (`huggingface.co/blog/fine-tune-whisper`) sont accessibles à un développeur Python sans expérience ML. Google Colab offre un GPU T4 gratuit suffisant pour le fine-tuning d'adaptateurs MMS. Mais le passage en production — préprocessing, debugging, optimisation, déploiement — nécessite une expertise ML. La communauté **Masakhane** (masakhane.io) est la meilleure source pour trouver des collaborateurs et des ingénieurs ML spécialisés dans les langues africaines.

---

## Conclusion : trois décisions stratégiques à prendre maintenant

Ce projet est un **GO conditionnel**. La fenêtre d'opportunité est réelle — aucun agent vocal IA agricole n'existe en Côte d'Ivoire, alors que les briques technologiques (MMS, Bambara ASR, WhatsApp gratuit, TTS Dioula) sont désormais disponibles. Trois décisions stratégiques détermineront le succès.

**Premièrement, résister à la tentation de tout faire en même temps.** Dioula d'abord, exclusivement. Le transfer learning depuis le Bambara offre un raccourci que ni le Baoulé ni l'Adioukrou ne possèdent. Un MVP Dioula fonctionnel en 10-12 mois est réaliste ; trois langues simultanées ne le sont pas.

**Deuxièmement, investir dans les partenariats plutôt que dans la technologie propriétaire.** Farm Radio International (déjà en CI, ASR Bambara via Longa), Viamo (Afrique francophone, partenariat Orange), Jokalante (méthodologie Kallaama), RobotsMali (datasets Bambara) et l'Université Félix Houphouët-Boigny (linguistique) sont des partenaires naturels. Le budget de 100 000 $ est modeste — les partenariats multiplient son impact.

**Troisièmement, adopter le modèle « phygital » validé par tous les projets réussis.** UlangiziAI, Farmerline et Digital Green convergent sur le même constat : l'IA vocale seule ne suffit pas. Des agents de terrain locaux munis de smartphones, servant d'intermédiaires pour les agriculteurs sans smartphone, sont indispensables. Le design du système doit prévoir ce rôle dès le départ, pas comme un ajout tardif. La confiance se construit en personne ; la technologie amplifie ensuite cette confiance.