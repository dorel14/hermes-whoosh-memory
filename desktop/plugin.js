// Page « Whoosh Memory » du Webapp et de Hermes Desktop (Desktop Plugin SDK).
// Module chargé tel quel par Hermes : pas de JSX, seuls @hermes/plugin-sdk et react/jsx-runtime
// sont importés. Fichier généré par scripts/build_ui.py à partir de ui/desktop.js et ui/core.js :
// ne pas l'éditer.
//
// - page /whoosh-memory et bouton dans la barre latérale : indexations, collections, navigateur
//   de dossiers du serveur ;
// - les réglages sont dans les onglets Réglages et Vision de la page (aucune page de réglages) ;
// - les données viennent de dashboard/plugin_api.py par ctx.rest (profil de l'agent actif) ;
// - l'avancement arrive par l'évènement plugin.whoosh-memory.progress, avec un relevé régulier
//   en secours ;
// - champs de formulaire du SDK (Input, Select, Textarea, Switch, ListRow) : même apparence que
//   les réglages de Hermes, thème clair ou sombre ;
// - langue : celle de Hermes (useI18n), français ou anglais.
import {
  Badge,
  Button,
  Input,
  ROUTES_AREA,
  SIDEBAR_NAV_AREA,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
  Switch,
  Textarea,
  host,
  useI18n
} from '@hermes/plugin-sdk'
import * as React from 'react'

const PLUGIN_ID = 'whoosh-memory'
const PAGE = '/whoosh-memory'

// -- styles : classes utilitaires du cœur -> styles en ligne sur les variables du thème --------

const SPACE = { '0': '0', '1': '0.25rem', '1.5': '0.375rem', '2': '0.5rem', '3': '0.75rem', '4': '1rem', '5': '1.25rem' }
const MUTED_BG = 'color-mix(in srgb, var(--ui-text-secondary) 10%, transparent)'
const STROKE = 'var(--ui-stroke-secondary)'

const UTIL = {
  absolute: { position: 'absolute' },
  relative: { position: 'relative' },
  flex: { display: 'flex' },
  'inline-flex': { display: 'inline-flex' },
  grid: { display: 'grid' },
  'flex-col': { flexDirection: 'column' },
  'flex-wrap': { flexWrap: 'wrap' },
  'flex-1': { flex: '1 1 0%', minWidth: 0 },
  'items-center': { alignItems: 'center' },
  'justify-between': { justifyContent: 'space-between' },
  'justify-center': { justifyContent: 'center' },
  'justify-end': { justifyContent: 'flex-end' },
  'grid-cols-3': { gridTemplateColumns: 'repeat(3, minmax(0, 1fr))' },
  'md:grid-cols-2': { gridTemplateColumns: 'repeat(auto-fit, minmax(16rem, 1fr))' },
  'md:grid-cols-3': { gridTemplateColumns: 'repeat(auto-fit, minmax(12rem, 1fr))' },
  'w-full': { width: '100%' },
  'w-4': { width: '1rem' },
  'h-4': { height: '1rem' },
  'w-24': { width: '6rem' },
  'h-24': { height: '6rem' },
  'w-28': { width: '7rem' },
  'w-72': { width: '18rem' },
  'h-2': { height: '0.5rem' },
  'h-full': { height: '100%' },
  'max-h-72': { maxHeight: '18rem' },
  'left-5': { left: '1.25rem' },
  'top-0': { top: 0 },
  'z-50': { zIndex: 50 },
  'ml-1': { marginLeft: '0.25rem' },
  'overflow-auto': { overflow: 'auto' },
  'overflow-hidden': { overflow: 'hidden' },
  truncate: { overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' },
  'object-cover': { objectFit: 'cover' },
  rounded: { borderRadius: '4px' },
  'rounded-md': { borderRadius: '6px' },
  'rounded-full': { borderRadius: '9999px' },
  border: { border: '1px solid ' + STROKE },
  'border-b': { borderBottom: '1px solid ' + STROKE },
  'border-border': {},
  'border-destructive': { borderColor: 'var(--ui-red)' },
  'bg-muted': { background: MUTED_BG },
  'bg-background': { background: 'var(--ui-bg-input, transparent)' },
  'bg-popover': { background: 'var(--ui-bg-elevated)' },
  'bg-primary': { background: 'var(--ui-accent)' },
  'bg-emerald-500': { background: 'var(--ui-green)' },
  'bg-destructive': { background: 'var(--ui-red)' },
  'shadow-lg': { boxShadow: '0 8px 24px rgba(0, 0, 0, 0.25)' },
  'text-xs': { fontSize: '0.75rem', lineHeight: '1rem' },
  'text-sm': { fontSize: '0.8125rem', lineHeight: '1.25rem' },
  'text-lg': { fontSize: '1.125rem', lineHeight: '1.75rem' },
  'text-[10px]': { fontSize: '10px' },
  'text-center': { textAlign: 'center' },
  'text-left': { textAlign: 'left' },
  'text-muted-foreground': { color: 'var(--ui-text-tertiary)' },
  'text-popover-foreground': { color: 'var(--ui-text-primary)' },
  'text-destructive': { color: 'var(--ui-red)' },
  'font-medium': { fontWeight: 500 },
  'font-semibold': { fontWeight: 600 },
  'font-normal': { fontWeight: 400 },
  'font-mono': { fontFamily: 'var(--font-mono, ui-monospace, monospace)' },
  'leading-none': { lineHeight: 1 },
  'normal-case': { textTransform: 'none' },
  'animate-pulse': { opacity: 0.6 },
  'w-1/3': { width: '33%' }
}

function util(token) {
  if (UTIL[token]) return UTIL[token]
  const m = /^(gap|p|px|py)-([\d.]+)$/.exec(token)
  if (!m || SPACE[m[2]] === undefined) return null
  const v = SPACE[m[2]]
  if (m[1] === 'gap') return { gap: v }
  if (m[1] === 'p') return { padding: v }
  if (m[1] === 'px') return { paddingLeft: v, paddingRight: v }
  return { paddingTop: v, paddingBottom: v }
}

const styleCache = new Map()

function toStyle(className) {
  if (styleCache.has(className)) return styleCache.get(className)
  const out = {}
  for (const token of className.split(/\s+/)) {
    const s = token && util(token)
    if (s) Object.assign(out, s)
  }
  styleCache.set(className, out)
  return out
}

// Les champs du cœur (input, select, textarea, case à cocher) deviennent ceux du SDK : mêmes
// couleurs, focus et tailles que le reste de Hermes. Les évènements sont rendus sous la forme
// attendue par le cœur (e.target.value / e.target.checked).
const EMPTY = '__whoosh_memory_empty__'

function fieldEvent(value, type) {
  return { target: { value, checked: value, type: type || 'text' }, preventDefault() {} }
}

function optionsOf(children) {
  const out = []
  React.Children.forEach(children, child => {
    if (Array.isArray(child)) out.push(...optionsOf(child))
    else if (child && child.props) {
      const v = child.props.value === undefined ? '' : String(child.props.value)
      out.push({ value: v === '' ? EMPTY : v, label: child.props.children })
    }
  })
  return out
}

function selectControl(props, children) {
  const value = props.value === undefined || props.value === null || props.value === '' ? EMPTY : String(props.value)
  const onChange = props.onChange
  return React.createElement(
    Select,
    {
      value,
      disabled: props.disabled,
      onValueChange: v => onChange && onChange(fieldEvent(v === EMPTY ? '' : v))
    },
    React.createElement(SelectTrigger, { 'aria-label': props['aria-label'] }, React.createElement(SelectValue, null)),
    React.createElement(
      SelectContent,
      null,
      optionsOf(children).map(o => React.createElement(SelectItem, { key: o.value, value: o.value }, o.label))
    )
  )
}

function control(type, props, children) {
  const next = { ...props }
  delete next.className
  if (type === 'select') return selectControl(props, children)
  if (type === 'input' && props.type === 'checkbox') {
    return React.createElement(Switch, {
      checked: !!props.checked,
      disabled: props.disabled,
      'aria-label': props['aria-label'],
      onCheckedChange: on => props.onChange && props.onChange(fieldEvent(on, 'checkbox'))
    })
  }
  if (type === 'textarea') return React.createElement(Textarea, next)
  return React.createElement(Input, next)
}

function h(type, props, ...children) {
  if (type === 'select' || type === 'input' || type === 'textarea') return control(type, props || {}, children)
  if (typeof type === 'string' && props) {
    const next = { ...props }
    let style = props.className ? toStyle(props.className) : {}
    if (type === 'button' && !props.style) style = { cursor: 'pointer', background: 'transparent', color: 'inherit', border: 0, ...style }
    delete next.className
    next.style = { ...style, ...(props.style || {}) }
    return React.createElement(type, next, ...children)
  }
  return React.createElement(type, props, ...children)
}

function useLang() {
  const i18n = useI18n()
  return (i18n && i18n.locale) || 'en'
}

function Card(props) {
  return h('section', {
    style: {
      border: '1px solid ' + STROKE,
      borderRadius: '8px',
      background: 'var(--ui-bg-card, transparent)',
      color: 'var(--ui-text-primary)'
    }
  }, props.children)
}

function CardHeader(props) {
  return h('div', { style: { padding: '0.75rem 1rem 0.25rem' } }, props.children)
}

function CardTitle(props) {
  return h('h3', {
    className: props.className || '',
    style: { margin: 0, fontSize: '0.9375rem', fontWeight: 600 }
  }, props.children)
}

function CardContent(props) {
  return h('div', { className: props.className || '', style: { padding: '0.5rem 1rem 1rem' } }, props.children)
}

function SmallBadge(props) {
  return React.createElement(Badge, { variant: 'muted' }, props.children)
}

// Catalogue anglais de l'interface : clé = texte français tel qu'écrit dans ui/core.js
// (T("…") et l'aide HELP_FR), valeur = traduction ; {0} {1}… sont les valeurs insérées.
// Un texte absent reste en français. tests/test_ui_bundles.py vérifie que tout est traduit.
var WM_EN = {
  "Rangement des faits": "Fact tidying",
  "remplace « {0} » par « {1} »": "replaces “{0}” with “{1}”",
  "signale à revoir : {0}": "flags for review: {0}",
  "résumé de « {0} »": "summary of “{0}”",
  "{0} rangement(s) proposé(s), rien n'est appliqué avant votre accord": "{0} tidying(s) proposed, nothing is applied until you agree",
  "{0} appliqué(s), {1} ignoré(s)": "{0} applied, {1} skipped",
  "Appliquer le plan": "Apply the plan",
  "Plan écarté": "Plan discarded",
  "Écarter le plan": "Discard the plan",
  "{0} opération(s)": "{0} operation(s)",
  "{0} annulée(s)": "{0} undone",
  "{0} annulée(s), {1} laissée(s) telle(s) quelle(s)": "{0} undone, {1} left as they are",
  "Annuler": "Undo",
  "Aucun rangement pour l'instant.": "No tidying yet.",
  "Recherche par le sens : enregistrée, active quand whoosh-ng la proposera.": "Search by meaning: saved, active once whoosh-ng provides it.",
  "{0} remplacés · {1} à revoir": "{0} replaced · {1} to review",
  "{0} relation(s)": "{0} relation(s)",
  "{0} documents": "{0} documents",
  "{0} collection(s) de photos": "{0} photo collection(s)",
  "vision de Hermes": "Hermes vision",
  "souvenirs": "memories",
  "serveur MCP": "MCP server",
  "indisponibles": "unavailable",
  "extraction désactivée": "extraction off",
  "en cours": "running",
  "documents": "documents",
  "Vues": "Views",
  "Vue d'ensemble": "Overview",
  "Vision": "Vision",
  "Vecteurs": "Vectors",
  "Tester sur une image": "Test on an image",
  "Taille de l'index": "Index size",
  "Résultats pour « {0} »": "Results for “{0}”",
  "Réglages de vision": "Vision settings",
  "Partage & journal": "Sharing & log",
  "Notes de travail": "Work notes",
  "Mémoire de Hermes": "Hermes memory",
  "Index internes": "Internal indexes",
  "Groupes de réglages": "Setting groups",
  "Graphe": "Graph",
  "Filtrer…": "Filter…",
  "Filtrer les collections": "Filter collections",
  "Explorateur": "Explorer",
  "Entités": "Entities",
  "Dernière consolidation": "Last consolidation",
  "Crée d'abord une collection de photos : le test utilise sa consigne et ses champs.": "Create a photo collection first: the test uses its prompt and fields.",
  "Collections": "Collections",
  "Collection de photos": "Photo collection",
  "Chercher un réglage…": "Search a setting…",
  "Chercher un réglage": "Search a setting",
  "Aucun réglage ne correspond.": "No setting matches.",
  "Aperçu de {0}": "Preview of {0}",
  "Activité récente": "Recent activity",
  "API compatible OpenAI": "OpenAI-compatible API",
  "+ Nouvelle collection": "+ New collection",
  "aucun (vidéos gardées sans description)": "none (videos kept without description)",
  "Ajouter {0}": "Add {0}",
  "Dossiers seulement ; dossiers cachés et d'identifiants masqués.": "Folders only; hidden and credential folders are not shown.",
  "Aucun sous-dossier.": "No subfolder.",
  "Accueil": "Home",
  "Parcourir…": "Browse…",
  "Aucun dossier en plus de HERMES_HOME.": "No folder besides HERMES_HOME.",
  "Retirer ce dossier.": "Remove this folder.",
  "Outil {0} introuvable sur le serveur.": "Tool {0} not found on the server.",
  "Paramètres de l'outil {0}": "Parameters of the {0} tool",
  "jamais envoyé (none)": "never sent (none)",
  "détection automatique": "automatic detection",
  "aucun": "none",
  "● déjà téléchargé": "● already downloaded",
  "{0} choix · {1}": "{0} choices · {1}",
  "Liste indisponible : {0}": "List unavailable: {0}",
  "Relire la liste.": "Read the list again.",
  "aucun choix disponible": "no choice available",
  "{0} (introuvable)": "{0} (not found)",
  "Partagé avec {0}": "Shared with {0}",
  "{0} avec {1}": "{0} with {1}",
  "personnes, projets, lieux et leurs liens": "people, projects, places and their links",
  "faits tirés des conversations": "facts drawn from conversations",
  "Entités et relations": "Entities and relations",
  "Faits": "Facts",
  "collection": "collection",
  "collection privée : jamais partagée": "private collection: never shared",
  "Le seul endroit où se règle le partage. Lecture seule pour les autres agents ; faits et entités filtrés par leurs propres règles de visibilité (conversation, auteur).": "The only place where sharing is set. Read-only for other agents; facts and entities filtered by their own visibility rules (conversation, author).",
  "Ce que {0} partage, et avec qui": "What {0} shares, and with whom",
  "Une ligne par contenu, une colonne par agent (profil Hermes) : cochez ce que chaque agent peut lire. Les collections apparaissent chez lui en lecture seule, sous le nom agent/collection, dans ses outils de recherche (pas dans le rappel automatique) ; les faits et les entités dans whoosh_facts et whoosh_entities. Chacun de ses accès est noté dans le journal des accès de cet agent. Une collection privée ne se partage pas.": "One row per content, one column per agent (Hermes profile): check what each agent may read. Collections show up on their side read-only, named agent/collection, in their search tools (not in the automatic recall); facts and entities in whoosh_facts and whoosh_entities. Each access is written to this agent's access log. A private collection is never shared.",
  "échange": "exchange",
  "échec d'outil": "tool failure",
  "média reçu": "received media",
  "verdict de note": "note verdict",
  "note envoyée": "note sent",
  "Conversations": "Conversations",
  "{0} échange(s)": "{0} exchange(s)",
  "{0} échec(s)": "{0} failure(s)",
  "{0} média(s)": "{0} media",
  "Faits tirés de cette conversation": "Facts from this conversation",
  "Choisissez une conversation.": "Pick a conversation.",
  "Chaque conversation retenue par la mémoire, avec dans l'ordre : les échanges, les rappels automatiques et les outils de mémoire utilisés (journal des accès), les notes envoyées pendant le travail et leur verdict, les actions et échecs d'outils, les médias reçus, et les faits tirés de la conversation.": "Each conversation kept by the memory, in order: the exchanges, the automatic recalls and memory tools used (access log), the notes sent during work and their verdict, tool actions and failures, received media, and the facts drawn from the conversation.",
  "Graphe de la mémoire": "Memory graph",
  "mots à mettre en évidence": "words to highlight",
  "Tout le graphe": "Whole graph",
  "{0} lien(s)": "{0} link(s)",
  "Recentrer": "Recenter",
  "{0} nœuds affichés sur {1}": "{0} nodes shown of {1}",
  "Liens ({0})": "Links ({0})",
  "Vue locale": "Local view",
  "Oublier ce souvenir ?": "Forget this memory?",
  "conversations": "conversations",
  "échecs d'outils": "tool failures",
  "USER.md (archives)": "USER.md (archives)",
  "Tous les souvenirs et leurs liens de provenance : un fait relié aux conversations dont il vient, un résumé aux faits qu'il résume, une entité à ses relations et aux souvenirs qui la citent. Molette : zoom ; glisser : déplacer ; survol : voisins ; clic : texte, liens, épingler, oublier ; « Vue locale » : un souvenir et ses voisins.": "All memories and their provenance links: a fact linked to the conversations it came from, a summary to the facts it sums up, an entity to its relations and to the memories citing it. Wheel: zoom; drag: move; hover: neighbours; click: text, links, pin, forget; “Local view”: one memory and its neighbours.",
  "médias reçus": "received media",
  "actions": "actions",
  "sous-agents": "sub-agents",
  "Pourquoi": "Why",
  "{0} % des mots": "{0}% of words",
  "sens {0}": "meaning {0}",
  "épinglé": "pinned",
  "confiance ×{0}": "trust ×{0}",
  "archive ×{0}": "archive ×{0}",
  "récent ({0} j) ×{1}": "recent ({0} d) ×{1}",
  "confirmé {0} fois ×{1}": "confirmed {0} times ×{1}",
  "Aucun autre agent (profil Hermes).": "No other agent (Hermes profile).",
  "Rien pour l'instant.": "Nothing yet.",
  "Journal des accès": "Access log",
  "tous les agents": "all agents",
  "toutes les actions": "all actions",
  "rappel automatique": "automatic recall",
  "tous les accès": "all accesses",
  "cet agent": "this agent",
  "autres agents (partage)": "other agents (sharing)",
  "Actualiser": "Refresh",
  "{0} accès": "{0} access(es)",
  "Action": "Action",
  "Cible": "Target",
  "Requête": "Query",
  "Résultats": "Results",
  "Qui": "Who",
  "mémoire": "memory",
  "erreur": "error",
  "Aucun accès enregistré.": "No access recorded.",
  "Chaque lecture de la mémoire : outils de recherche, rappel automatique, et accès des autres agents aux collections partagées (↘). Les secrets sont masqués dans les requêtes. Réglage « Journal des accès ».": "Every read of the memory: search tools, automatic recall, and other agents' accesses to shared collections (↘). Secrets are masked in queries. Setting \"Access log\".",
  "{0} entité(s), {1} relation(s)": "{0} entity(ies), {1} relation(s)",
  "entités": "entities",
  "résumés": "summaries",
  "{0} à revoir": "{0} to review",
  "{0} résumé(s)": "{0} summary(ies)",
  "consolidé le {0}": "consolidated on {0}",
  "MEMORY.md (archives)": "MEMORY.md (archive)",
  "Oublier ce souvenir ? Les faits qui n'ont que lui pour source seront retirés aussi.": "Forget this memory? Facts whose only source it is will be retracted too.",
  "Oublié : {0} document(s), {1} fait(s) retiré(s)": "Forgotten: {0} document(s), {1} fact(s) retracted",
  "Export : {0} lignes": "Export: {0} lines",
  "Import : {0} souvenirs, {1} faits, {2} réglages ({3} lignes ignorées)": "Import: {0} memories, {1} facts, {2} settings ({3} lines skipped)",
  "tours": "turns",
  "faits": "facts",
  "notes": "notes",
  "Explorer la mémoire": "Explore memory",
  "Télécharger toute la mémoire (souvenirs, faits, épinglages) au format JSONL.": "Download the whole memory (memories, facts, pins) as JSONL.",
  "Exporter": "Export",
  "Ajouter un export JSONL de whoosh-memory à cette mémoire.": "Add a whoosh-memory JSONL export to this memory.",
  "Importer": "Import",
  "mots à chercher": "words to search",
  "tous les types": "all types",
  "Chercher": "Search",
  "{0} souvenir(s)": "{0} memory(ies)",
  "Désépingler": "Unpin",
  "Épingler": "Pin",
  "Oublier": "Forget",
  "Tous les souvenirs de l'index mémoire de ce profil : tours de conversation, faits, notes et entrées de MEMORY.md. Épingler un souvenir le place plus haut dans le rappel et le protège de la durée de conservation. Oublier le supprime, ainsi que les faits qui n'avaient que lui pour source. L'export (JSONL versionné) sert de sauvegarde ou à passer la mémoire sur une autre machine ; les vecteurs sont recalculés à l'arrivée.": "Every memory of this profile's memory index: conversation turns, facts, notes and MEMORY.md entries. Pinning a memory ranks it higher in recall and protects it from the retention period. Forgetting deletes it, along with the facts whose only source it was. The export (versioned JSONL) serves as a backup or to move memory to another machine; vectors are recomputed on arrival.",
  "Faits tirés des conversations : {0} actuels, {1} remplacés, {2} retirés ({3} conversations lues)": "Facts from conversations: {0} current, {1} replaced, {2} retracted ({3} conversations read)",
  "En fin de conversation, le modèle auxiliaire de Hermes en extrait les faits durables (préférences, décisions, engagements). Une nouvelle valeur remplace l'ancienne, qui reste dans l'historique. L'agent les consulte avec whoosh_facts.": "At the end of a conversation, Hermes' auxiliary model extracts its durable facts (preferences, decisions, commitments). A new value replaces the old one, which stays in the history. The agent reads them with whoosh_facts.",
  "Recherche par le sens indisponible : {0}": "Search by meaning unavailable: {0}",
  "Recherche par le sens active ({0}, {1} souvenirs)": "Search by meaning active ({0}, {1} memories)",
  "Recherche par le sens : calcul des vecteurs {0} / {1} ; recherche par mots en attendant": "Search by meaning: computing vectors {0} / {1}; word search meanwhile",
  "Chaque souvenir reçoit un vecteur calculé en arrière-plan par le modèle d'embeddings choisi dans l'onglet Réglages (groupe Recherche). La recherche combine mots et sens une fois tous les souvenirs vectorisés ; avant, elle se fait par mots. Changer de modèle relance le calcul.": "Each memory gets a vector computed in the background by the embedding model chosen in the Settings tab (Search group). Search combines words and meaning once every memory has its vector; until then it uses words. Changing the model restarts the computation.",
  "Outil des réglages ({0})": "Tool from the settings ({0})",
  "vide : outil des réglages": "empty: tool from the settings",
  "Outil MCP de la collection": "Collection MCP tool",
  "Les vidéos ne sont décrites que par un serveur MCP : choisis « Serveur MCP » comme modèle de vision dans les réglages.": "Videos are only described by an MCP server: choose \"MCP server\" as the vision model in the settings.",
  "défaut : gif mp4 webm mov mkv m4v": "default: gif mp4 webm mov mkv m4v",
  "Fichiers à décrire": "Files to describe",
  "Images (photos)": "Images (photos)",
  "Vidéos et GIF animés": "Videos and animated GIFs",
  "{0} vidéo(s)": "{0} video(s)",
  "vidéo": "video",
  "Outil du serveur MCP qui décrit les fichiers de cette collection, par exemple un outil pour les vidéos (analyze_animation_json) à côté de celui des photos. Vide : l'outil choisi dans les réglages. Changer d'outil relance les descriptions. Son argument image est détecté (image_base64, video_base64…).": "MCP server tool that describes this collection's files, for example a video tool (analyze_animation_json) next to the photo one. Empty: the tool chosen in the settings. Changing the tool runs the descriptions again. Its image argument is detected (image_base64, video_base64…).",
  "Images : photos (jpg, png, webp…). Vidéos : GIF animés et courtes vidéos (mp4, webm, mov…), envoyés tels quels au serveur MCP qui en extrait des images ; taille limitée par le réglage « Taille max d'une vidéo ».": "Images: photos (jpg, png, webp…). Videos: animated GIFs and short videos (mp4, webm, mov…), sent as is to the MCP server, which extracts frames from them; size capped by the \"Max video size\" setting.",
  "Hermes garde sa mémoire dans MEMORY.md et USER.md (copie injectée dans le prompt au début de chaque session, avec un plafond de caractères). whoosh-memory en tient une copie cherchable dans son index « mémoire », avec les conversations et les notes de l'agent. Une entrée retirée de MEMORY.md ou USER.md (quand Hermes condense sa mémoire) reste dans l'index comme archive.": "Hermes keeps its memory in MEMORY.md and USER.md (a copy is injected into the prompt at the start of each session, with a character cap). whoosh-memory keeps a searchable copy in its \"memory\" index, alongside conversations and the agent's notes. An entry removed from MEMORY.md or USER.md (when Hermes consolidates its memory) stays in the index as an archive.",
  "Relit MEMORY.md et USER.md : indexe les entrées absentes de l'index (écrites avant le plugin ou à la main) et archive celles qui ont disparu des fichiers. Fait aussi au démarrage de chaque session.": "Reads MEMORY.md and USER.md again: indexes the entries missing from the index (written before the plugin or by hand) and archives those that disappeared from the files. Also done when each session starts.",
  "Entrées retirées de MEMORY.md ou USER.md, gardées cherchables. Poids réduit au rappel automatique (réglage memory_archive_weight). Seul un oubli explicite (whoosh_forget) les efface.": "Entries removed from MEMORY.md or USER.md, kept searchable. Lower weight in automatic recall (memory_archive_weight setting). Only an explicit forget (whoosh_forget) deletes them.",
  "{0} ajoutée(s), {1} archivée(s), {2} inchangée(s).": "{0} added, {1} archived, {2} unchanged.",
  "absent": "missing",
  "{0} entrée(s) · {1} / {2} caractères ({3} %)": "{0} entries · {1} / {2} characters ({3}%)",
  "Dans l'index : entrées actives": "In the index: active entries",
  "{0} (MEMORY.md) · {1} (USER.md)": "{0} (MEMORY.md) · {1} (USER.md)",
  "Entrées archivées": "Archived entries",
  "désactivé (effacées)": "off (deleted)",
  "Tours de conversation": "Conversation turns",
  "Notes de l'agent": "Agent notes",
  "Total de l'index": "Index total",
  "{0} documents · {1} sur le disque": "{0} documents · {1} on disk",
  "Mémoire Hermes et index de mémoire": "Hermes memory and memory index",
  "Synchronisation…": "Syncing…",
  "Resynchroniser MEMORY.md / USER.md": "Resync MEMORY.md / USER.md",
  "{0} o": "{0} B",
  "{0} Ko": "{0} KB",
  "{0} Mo": "{0} MB",
  "{0} Go": "{0} GB",
  "Abandonner les modifications.": "Discard the changes.",
  "activé": "on",
  "Afficher quelques images du dossier pour vérifier que c'est le bon.": "Show a few images from the folder to check it is the right one.",
  "Affichée à l'agent dans son prompt : c'est elle qui lui dit quand chercher dans cette collection. Dis quoi et quand.": "Shown to the agent in its prompt: it tells the agent when to search this collection. Say what it holds and when to use it.",
  "Agent": "Agent",
  "Agent (profil Hermes) dont la page affiche et modifie la mémoire, les collections et les réglages, serveurs MCP compris. Par défaut, celui de la conversation en cours ; le choix est retenu.": "Agent (Hermes profile) whose memory, collections and settings, MCP servers included, the page shows and edits. By default, the agent of the current conversation; the choice is remembered.",
  "Aide": "Help",
  "Ajoute wm_skill_search, wm_collection_search, wm_veille_search et wm_veille_add à la liste extra_tools de codemode, sans toucher au reste. Effet au prochain appel codemode.": "Adds wm_skill_search, wm_collection_search, wm_veille_search and wm_veille_add to codemode's extra_tools list, leaving the rest unchanged. Takes effect on the next codemode call.",
  "Ajouter ce dossier (et ses sous-dossiers) aux sources de la collection.": "Add this folder (and its subfolders) to the collection's sources.",
  "Ajouter les outils": "Add the tools",
  "Ajoutée avant les consignes des champs (modèle qui répond en JSON)": "Added before the field instructions (model that answers in JSON)",
  "Aller": "Go",
  "Annuler": "Cancel",
  "Aperçu": "Preview",
  "Articles de veille enregistrés par l'agent (whoosh_veille_add).": "Research sources saved by the agent (whoosh_veille_add).",
  "Aucun serveur MCP déclaré dans Hermes (mcp_servers).": "No MCP server declared in Hermes (mcp_servers).",
  "Aucun sous-dossier": "No subfolder",
  "Aucune collection pour l'instant.": "No collection yet.",
  "Aucune indexation récente.": "No recent indexing.",
  "Avancement des indexations en arrière-plan : index des skills (au démarrage et quand un skill change), scans des collections et descriptions de photos, qu'ils soient lancés ici, par l'agent ou par une tâche cron. {live}": "Progress of background indexing: skills index (at startup and when a skill changes), collection scans and photo descriptions, whether started here, by the agent or by a cron job. {live}",
  "Avec le plugin codemode, l'agent écrit un court script qui enchaîne les appels (MCP, recherches whoosh-memory, veille) et ne renvoie que le résultat : moins d'allers-retours et de gros résultats dans le contexte. whoosh-memory détecte codemode au démarrage et lui ajoute ses outils de recherche (réglage codemode_integration). Sans codemode, tout fonctionne normalement.": "With the codemode plugin, the agent writes a short script that chains calls (MCP, whoosh-memory searches, research) and returns only the result: fewer round trips and fewer large results in the context. whoosh-memory detects codemode at startup and adds its search tools to it (codemode_integration setting). Without codemode, everything works as usual.",
  "Barre : éléments traités sur le total de ce passage. « reste ≈ » est une estimation d'après la vitesse actuelle. « interrompu » : la tâche ne donne plus de nouvelles (redémarrage de la passerelle…) ; relance l'indexation, le travail déjà fait est conservé.": "Bar: items processed out of this run's total. \"left ≈\" is an estimate from the current speed. \"interrupted\": the task stopped reporting (gateway restart…); start indexing again, the work already done is kept.",
  "Budget du rappel (caractères)": "Recall budget (characters)",
  "Champ": "Field",
  "Champs : JSON invalide ({0})": "Fields: invalid JSON ({0})",
  "Champs : {0}": "Fields: {0}",
  "Changer la description, les dossiers, les champs ou la consigne. Ajouter un champ ou changer la consigne relance les descriptions au prochain passage.": "Change the description, folders, fields or instructions. Adding a field or changing the instructions redoes the descriptions on the next run.",
  "Chargement…": "Loading…",
  "Chemin du dossier": "Folder path",
  "Choisir ce dossier": "Choose this folder",
  "Code mode : activé dans la configuration, redémarrage nécessaire.": "Code mode: enabled in the configuration, restart required.",
  "Code mode : activé, mais il manque {0} dans extra_tools.": "Code mode: enabled, but {0} missing from extra_tools.",
  "Code mode : activé, outils whoosh-memory disponibles dans les scripts ({0}).": "Code mode: enabled, whoosh-memory tools available in scripts ({0}).",
  "Code mode : installé mais désactivé — mode normal.": "Code mode: installed but disabled — normal mode.",
  "Code mode : non installé — mode normal.": "Code mode: not installed — normal mode.",
  "Collection créée, indexation lancée.": "Collection created, indexing started.",
  "Collection de veille créée.": "Research collection created.",
  "Collection mise à jour.": "Collection updated.",
  "Collection supprimée.": "Collection deleted.",
  "Collection {0}": "Collection {0}",
  "transport {0}": "transport {0}",
  "Connexion de Hermes active : elle est réutilisée.": "Hermes' connection is open: it is reused.",
  "Consigne pour le modèle de vision (facultatif)": "Instructions for the vision model (optional)",
  "Contenu": "Content",
  "Contexte ou style attendu. {champs} est remplacé par la liste des champs. Changer la consigne relance les descriptions.": "Context or expected style. {champs} is replaced by the list of fields. Changing the instructions redoes the descriptions.",
  "Conversations et entrées MEMORY.md / USER.md indexées (morceaux de texte).": "Indexed conversations and MEMORY.md / USER.md entries (text chunks).",
  "Créer": "Create",
  "Créer et indexer": "Create and index",
  "Créer la collection puis lancer un premier passage en arrière-plan ; suis l'avancement dans la liste.": "Create the collection, then start a first run in the background; follow the progress in the list.",
  "Dans les résultats, une fiche perd la moitié de son bonus de fraîcheur tous les N jours : plus la valeur est petite, plus les sources récentes passent devant.": "In results, an entry loses half of its freshness bonus every N days: the smaller the value, the more recent sources come first.",
  "Demi-vie de la fraîcheur (jours)": "Freshness half-life (days)",
  "dernière fiche : {0}": "last entry: {0}",
  "Description": "Description",
  "dit à l'agent quand chercher ici": "tells the agent when to search here",
  "Dossiers": "Folders",
  "Dossiers du serveur à indexer, sous-dossiers compris. Seuls HERMES_HOME et les racines de collections_allowed_roots sont accessibles ; en Docker, le dossier de l'hôte doit être monté dans le conteneur.": "Server folders to index, subfolders included. Only HERMES_HOME and the roots in collections_allowed_roots are reachable; with Docker, the host folder must be mounted in the container.",
  "durée {0}": "took {0}",
  "défaut : jpg jpeg png webp gif bmp tif tiff heic": "default: jpg jpeg png webp gif bmp tif tiff heic",
  "défini (laisser vide pour le garder)": "set (leave empty to keep it)",
  "désactivé": "off",
  "Effacer": "Clear",
  "Enregistrer": "Save",
  "Enregistrer les modifications. Pense à relancer « Indexer » ensuite.": "Save the changes. Remember to run \"Index\" afterwards.",
  "Enregistrer les réglages de cette section.": "Save this section's settings.",
  "Enregistrer les réglages.": "Save the settings.",
  "Enregistré.": "Saved.",
  "Envoyée seule (petit modèle type moondream, texte libre)": "Sent alone (small model like moondream, free text)",
  "erreur : {0}": "error: {0}",
  "ex. .pdf .docx .md": "e.g. .pdf .docx .md",
  "Extensions (facultatif)": "Extensions (optional)",
  "Fermer": "Close",
  "Fermer le navigateur": "Close the browser",
  "Fermer le navigateur de dossiers.": "Close the folder browser.",
  "Fiche enregistrée pour chaque source": "Entry saved for each source",
  "Fiches rappelées": "Recalled entries",
  "fichiers": "files",
  "Fichiers (PDF, DOCX, Markdown, texte)": "Files (PDF, DOCX, Markdown, text)",
  "Identifiant de la collection, utilisé par l'agent (whoosh_collection_search, collections=[...]). Ne peut plus être changé ensuite.": "Collection identifier, used by the agent (whoosh_collection_search, collections=[...]). Cannot be changed later.",
  "images": "images",
  "Images à décrire au premier passage": "Images to describe in the first run",
  "inconnue": "unknown",
  "Index des skills": "Skills index",
  "indexation en cours…": "indexing…",
  "Indexation lancée.": "Indexing started.",
  "Indexations": "Indexing",
  "Indexe les skills ajoutés ou modifiés depuis le dernier passage. Fait aussi automatiquement à l'ouverture de cette page et au début de chaque conversation.": "Indexes skills added or changed since the last run. Also done automatically when this page opens and at the start of each conversation.",
  "Indexer": "Index",
  "Indexer les nouveautés : seules les images ou fichiers nouveaux ou modifiés sont traités ; les photos déjà décrites viennent du cache.": "Index what is new: only new or changed images or files are processed; photos already described come from the cache.",
  "Injecte les fiches récentes les plus proches du message dans le contexte de l'agent, sans qu'il ait à chercher. Coûte des tokens à chaque tour.": "Injects the recent entries closest to the message into the agent's context, without it having to search. Costs tokens on every turn.",
  "interrompu (plus de nouvelles depuis {0}) à {1} / {2}": "interrupted (no news for {0}) at {1} / {2}",
  "jamais indexée": "never indexed",
  "Photos de famille prises en extérieur. Décris en français, de façon neutre et factuelle.": "Family photos taken outdoors. Describe in English, neutrally and factually.",
  "Le modèle de vision se règle dans {where} : Hermes, serveur MCP (ex. moondream) ou API compatible OpenAI.": "The vision model is set in {where}: Hermes, an MCP server (e.g. moondream) or an OpenAI-compatible API.",
  "Le plugin s'y connecte lui-même.": "The plugin connects to it directly.",
  "Le schéma est le même pour toutes les collections de veille : l'agent remplit les champs « agent » avec whoosh_veille_add, les autres sont tenus à jour automatiquement. La recherche porte sur le titre, le résumé, les points clés et les thèmes.": "The schema is the same for every research collection: the agent fills the \"agent\" fields with whoosh_veille_add, the others are kept up to date automatically. Search covers the title, summary, key points and topics.",
  "Les fiches non revues depuis N jours (ni ajoutées ni remises à jour) sont supprimées au démarrage de l'agent et au bouton « Purger les anciennes ». 0 : jamais.": "Entries not seen for N days (neither added nor updated) are deleted when the agent starts and with the \"Purge old entries\" button. 0: never.",
  "Limite l'indexation à ces extensions. Vide : toutes les images (photos) ou tous les formats lisibles (fichiers). Les fichiers sensibles (.env, clés…) ne sont jamais indexés.": "Limits indexing to these extensions. Empty: all images (photos) or all readable formats (files). Sensitive files (.env, keys…) are never indexed.",
  "Limite le rappel automatique aux fiches récentes.": "Limits the automatic recall to recent entries.",
  "lot par défaut : {0} images": "default batch: {0} images",
  "Masquer l'aperçu": "Hide the preview",
  "Mettre à jour les skills": "Update skills",
  "minuscules, chiffres, - ou _": "lowercase, digits, - or _",
  "Mise à jour en direct pendant un travail (relevé toutes les 3 s en secours).": "Live updates while a job runs (checked every 3 s as a fallback).",
  "Mise à jour toutes les 1,5 s pendant un travail.": "Updated every 1.5 s while a job runs.",
  "Modifications annulées.": "Changes discarded.",
  "Modifications non enregistrées.": "Unsaved changes.",
  "Modifier": "Edit",
  "Modifier « {0} »": "Edit \"{0}\"",
  "Modèle de vision : {0}": "Vision model: {0}",
  "Morceaux de skills indexés (SKILL.md et annexes), utilisés par whoosh_skill_search.": "Indexed skill chunks (SKILL.md and attached files), used by whoosh_skill_search.",
  "Mémoire": "Memory",
  "Ne rappeler que les N derniers jours": "Only recall the last N days",
  "Nom": "Name",
  "Nombre d'images à décrire pour le prochain passage (vide : réglage photos_batch_size).": "Number of images to describe in the next run (empty: photos_batch_size setting).",
  "Nombre maximal d'images décrites lors de ce passage (chaque image = un appel au modèle). Les suivantes restent « en attente » et seront traitées au prochain passage.": "Maximum number of images described in this run (each image = one model call). The rest stay \"pending\" and are processed in the next run.",
  "Nombre maximal de fiches injectées par tour (si le rappel automatique est activé).": "Maximum number of entries injected per turn (if automatic recall is on).",
  "non défini": "not set",
  "Non proposés : {0}.": "Not offered: {0}.",
  "Nouvelle collection": "New collection",
  "OAuth : utilisable quand Hermes a connecté ce serveur (après une conversation).": "OAuth: usable once Hermes has connected this server (after a conversation).",
  "Outils ajoutés à codemode.": "Tools added to codemode.",
  "Ouvrir le chemin saisi (il doit se trouver sous une racine autorisée).": "Open the typed path (it must be under an allowed root).",
  "l’onglet « Réglages » de la page Whoosh Memory": "the \"Settings\" tab of the Whoosh Memory page",
  "Parcourir le serveur…": "Browse the server…",
  "Parcourir les dossiers du serveur pour choisir ceux à indexer.": "Browse the server's folders to choose the ones to index.",
  "Pas de dossier : l'agent (souvent une tâche cron) y enregistre ses sources avec whoosh_veille_add.": "No folder: the agent (often a cron job) saves its sources here with whoosh_veille_add.",
  "photos": "photos",
  "Photos de vacances : lieux, personnes, activités": "Holiday photos: places, people, activities",
  "Documents administratifs : factures, contrats, notices": "Paperwork: invoices, contracts, manuals",
  "Veille technologique : articles et annonces sur l'IA": "Tech watch: articles and announcements about AI",
  "Livres lus : titre, auteur, avis": "Books read: title, author, review",
  "Photos décrites par le modèle de vision": "Photos described by the vision model",
  "privée": "private",
  "Privée (admins et agents autorisés)": "Private (admins and allowed agents)",
  "Profil : {0} — réglages et serveurs MCP de ce profil (agent sélectionné).": "Profile: {0} — settings and MCP servers of this profile (selected agent).",
  "Purger les anciennes": "Purge old entries",
  "Racines": "Roots",
  "Racines autorisées (HERMES_HOME et collections_allowed_roots).": "Allowed roots (HERMES_HOME and collections_allowed_roots).",
  "Rappel automatique avant chaque tour": "Automatic recall before each turn",
  "Reconstruire": "Rebuild",
  "Remonter d'un dossier.": "Go up one folder.",
  "Rempli par": "Filled by",
  "Repris de Hermes : {0}. Rien à ressaisir ici.": "Taken from Hermes: {0}. Nothing to enter again here.",
  "reste ≈ {0}": "left ≈ {0}",
  "Revenir aux valeurs enregistrées.": "Go back to the saved values.",
  "Revenir à la liste des racines autorisées.": "Back to the list of allowed roots.",
  "Rien à enregistrer.": "Nothing to save.",
  "rien à faire": "nothing to do",
  "Réglages": "Settings",
  "Tous les réglages de whoosh-memory, et seulement ici : rappel, recherche, faits, contenu indexé, collections, accès, outils (onglet Réglages) et modèle de vision (onglet Vision). Les scans lancés ici les appliquent tout de suite ; l'agent les prend à sa prochaine session.": "All whoosh-memory settings, and only here: recall, search, facts, indexed content, collections, access, tools (Settings tab) and the vision model (Vision tab). Scans started here apply them at once; the agent picks them up in its next session.",
  "Secret rangé dans le .env du profil par Hermes ; jamais affiché ici.": "Secret stored in the profile's .env by Hermes; never shown here.",
  "Skills": "Skills",
  "skills": "skills",
  "Supprime le secret du .env du profil.": "Removes the secret from the profile's .env.",
  "Supprime les fiches plus anciennes que l'âge maximal de la collection (fait aussi au démarrage de l'agent).": "Deletes entries older than the collection's maximum age (also done when the agent starts).",
  "Supprimer": "Delete",
  "Supprimer la collection et son index. Les fichiers et les photos sur le disque ne sont pas touchés.": "Delete the collection and its index. Files and photos on disk are not touched.",
  "Supprimer la collection « {0} » et son index ? Les fichiers ne sont pas touchés.": "Delete the collection \"{0}\" and its index? The files are not touched.",
  "Taille maximale du bloc de veille injecté avant un tour.": "Maximum size of the research block injected before a turn.",
  "terminé il y a {0}": "finished {0} ago",
  "Texte ajouté à la consigne envoyée au modèle de vision : qui est sur les photos, langue, style, ce qu'il faut ignorer. Pour un serveur MCP, il faut aussi renseigner « Argument consigne de l'outil » dans les réglages, sinon la consigne n'est pas transmise.": "Text added to the instructions sent to the vision model: who is in the photos, language, style, what to ignore. For an MCP server, also fill in \"Tool's instruction argument\" in the settings, otherwise the instructions are not sent.",
  "Thèmes : {0}": "Topics: {0}",
  "Tout reconstruire": "Rebuild all",
  "Type": "Type",
  "Un passage est déjà en cours.": "A run is already in progress.",
  "Une collection privée n'est visible que des admins et des agents autorisés (cron, sous-agents). Les autres utilisateurs ne la voient pas et ne peuvent pas y chercher.": "A private collection is only visible to admins and allowed agents (cron, sub-agents). Other users do not see it and cannot search it.",
  "Utilisation de la consigne": "How the instructions are used",
  "Veille": "Research",
  "veille": "research",
  "Veille (sources web enregistrées par l'agent)": "Research (web sources saved by the agent)",
  "vide : réglage photos_batch_size": "empty: photos_batch_size setting",
  "Vide l'index des skills et réindexe tous les skills.": "Empties the skills index and reindexes every skill.",
  "Vider l'index et tout réindexer. Pour les photos, les descriptions en cache sont réutilisées (pas de nouvel appel au modèle si les champs et la consigne n'ont pas changé).": "Empty the index and reindex everything. For photos, cached descriptions are reused (no new model call if the fields and instructions have not changed).",
  "Visibilité": "Visibility",
  "{0} (documents)": "{0} (documents)",
  "{0} document(s)": "{0} document(s)",
  "{0} décrite(s)": "{0} described",
  "{0} décrites, {1} en cache, {2} en attente, {3} erreurs": "{0} described, {1} cached, {2} pending, {3} errors",
  "{0} en attente": "{0} pending",
  "{0} en cache": "{0} cached",
  "{0} erreur(s)": "{0} error(s)",
  "{0} h {1} min": "{0} h {1} min",
  "{0} image(s) dans ce dossier": "{0} image(s) in this folder",
  "{0} indexé(s)": "{0} indexed",
  "{0} indexés, {1} erreurs": "{0} indexed, {1} errors",
  "{0} min {1} s": "{0} min {1} s",
  "{0} purgée(s)": "{0} purged",
  "{0} retiré(s)": "{0} removed",
  "{0} s": "{0} s",
  "« Ajoutée » : ta consigne puis la liste des champs à remplir en JSON (modèles capables : Hermes, API OpenAI). « Seule » : ta consigne est envoyée telle quelle ; la réponse libre va dans le champ « description… » (petits modèles comme moondream).": "\"Added\": your instructions, then the list of fields to fill in JSON (capable models: Hermes, OpenAI API). \"Alone\": your instructions are sent as is; the free answer goes into the \"description…\" field (small models like moondream).",
  "Âge maximal des fiches (jours)": "Maximum entry age (days)",
  "Économie de tokens": "Token savings",
  "↑ Parent": "↑ Parent",
  "+ Ajouter un champ": "+ Add a field",
  "Ajouter un champ est possible ensuite ; changer le type d'un champ existant ne l'est pas.": "Fields can be added later; an existing field's type cannot be changed.",
  "Ajouter un champ à la fin de la liste.": "Add a field at the end of the list.",
  "Aucun champ ajouté : seuls les champs de base sont enregistrés.": "No field added: only the base fields are saved.",
  "Champs ajoutés à chaque source": "Fields added to each source",
  "Champs de base, toujours présents : {0}": "Base fields, always present: {0}",
  "Champs de chaque fiche": "Fields of each entry",
  "Champs dont le texte est utilisé pour la recherche par le sens.": "Fields whose text is used for search by meaning.",
  "Champs tirés des métadonnées des documents": "Fields taken from document metadata",
  "Champs utilisés": "Fields used",
  "Champs à remplir pour chaque photo": "Fields to fill for each photo",
  "Collection de fiches créée.": "Records collection created.",
  "Date": "Date",
  "Descendre ce champ.": "Move this field down.",
  "Fiches remplies par l'agent (contacts, lectures, recettes…)": "Records filled by the agent (contacts, reading, recipes…)",
  "Indication": "Hint",
  "Indication donnée à celui qui remplit le champ (modèle de vision ou agent) : ce qu'il faut y mettre, avec un exemple.": "Hint given to whoever fills the field (vision model or agent): what to put in it, with an example.",
  "JSON invalide ({0})": "Invalid JSON ({0})",
  "L'agent doit donner une valeur, sinon la fiche est refusée avec la liste des champs attendus.": "The agent must give a value, otherwise the entry is refused with the list of expected fields.",
  "Le même schéma en JSON, pour copier, coller ou écrire à la main. Une fiche d'exemple est aussi acceptée : « a / b / c » devient une liste de choix, une liste des mots-clés, un autre texte un champ libre.": "The same schema in JSON, to copy, paste or write by hand. An example entry is also accepted: \"a / b / c\" becomes a choice list, a list becomes keywords, any other text a free field.",
  "Les champs existants gardent leur nom et leur type ; un champ ajouté s'applique aux prochains enregistrements.": "Existing fields keep their name and type; an added field applies to the next entries.",
  "Les champs existants gardent leur nom et leur type. Les métadonnées sont relues au prochain « Indexer ».": "Existing fields keep their name and type. Metadata is read again on the next \"Index\".",
  "Les champs existants gardent leur nom et leur type. Modifier les champs relance la description des photos au prochain passage.": "Existing fields keep their name and type. Changing the fields describes the photos again on the next run.",
  "Les informations à relever pour chaque élément de la collection, en plus des champs de base. Un schéma est proposé pour chaque type : garde-le, modifie-le ou ajoute tes champs. Les champs servent de filtres à l'agent (whoosh_collection_search, where).": "The information to record for each item of the collection, in addition to the base fields. A schema is proposed for each kind: keep it, change it or add your own fields. The agent uses the fields as filters (whoosh_collection_search, where).",
  "Liste de choix": "Choice list",
  "Mode avancé (JSON)": "Advanced mode (JSON)",
  "Monter ce champ.": "Move this field up.",
  "Mots-clés": "Keywords",
  "Nom du champ": "Field name",
  "Nom du champ, en clair. Le nom technique utilisé par l'agent en est déduit (minuscules, sans accents ni espaces).": "Field name, in plain words. The technical name used by the agent is derived from it (lower case, no accents or spaces).",
  "Nombre": "Number",
  "Obligatoire": "Required",
  "Pas de dossier : l'agent y dépose des fiches avec whoosh_collection_add, selon les champs ci-dessous.": "No folder: the agent adds entries with whoosh_collection_add, following the fields below.",
  "Photos : chaque image est envoyée au modèle de vision, qui remplit les champs ci-dessous ; la fiche est ensuite indexée. Fichiers : le texte des documents est indexé, les champs sont lus dans leurs métadonnées. Veille : sources enregistrées par l'agent. Fiches : entrées remplies par l'agent selon tes champs (contacts, lectures, recettes, matériel…).": "Photos: each image is sent to the vision model, which fills the fields below; the entry is then indexed. Files: the documents' text is indexed, the fields are read from their metadata. Research: sources saved by the agent. Records: entries the agent fills following your fields (contacts, reading, recipes, equipment…).",
  "Recherche par le sens (bientôt)": "Search by meaning (soon)",
  "Remplacer les champs par le schéma proposé pour ce type.": "Replace the fields with the schema proposed for this kind.",
  "Remplis par l'agent pour chaque fiche (whoosh_collection_add). Les valeurs sont vérifiées : une valeur hors liste, un nombre ou une date illisible est refusé.": "Filled by the agent for each entry (whoosh_collection_add). Values are checked: a value outside the list, an unreadable number or date is refused.",
  "Remplis par l'agent pour chaque source, en plus des champs de base ci-dessus.": "Filled by the agent for each source, in addition to the base fields above.",
  "Remplis par le modèle de vision pour chaque photo.": "Filled by the vision model for each photo.",
  "Remplis à partir des métadonnées de chaque document : en-tête YAML d'un Markdown, propriétés d'un PDF ou d'un Word. Une métadonnée est reprise quand elle porte le nom du champ ou un nom proche (auteur / author, date / created, mots_cles / keywords / tags…).": "Filled from each document's metadata: YAML header of a Markdown file, properties of a PDF or Word file. A metadata value is used when it has the field's name or a close one (author / auteur, date / created, keywords / tags…).",
  "Retirer": "Remove",
  "Retirer ce champ.": "Remove this field.",
  "Revenir au schéma proposé": "Back to the proposed schema",
  "Revenir à l'éditeur": "Back to the editor",
  "Revenir à l'éditeur, avec les champs du JSON.": "Back to the editor, with the fields from the JSON.",
  "Schéma en JSON": "Schema in JSON",
  "Texte": "Text",
  "Texte : champ libre, cherché par mots. Liste de choix : une valeur parmi celles que tu donnes, filtrable exactement. Mots-clés : plusieurs mots courts. Nombre : filtrable par intervalle. Date : AAAA-MM-JJ, filtrable par mois ou par intervalle. Recherche par le sens : retrouve un élément par une formulation proche, sur les champs choisis ; enregistrée dès maintenant, active quand whoosh-ng proposera la recherche vectorielle.": "Text: free field, searched by words. Choice list: one value among those you give, filterable exactly. Keywords: several short words. Number: filterable by range. Date: YYYY-MM-DD, filterable by month or range. Search by meaning: finds an item from a close wording, on the chosen fields; saved now, active once whoosh-ng provides vector search.",
  "Une collection de photos demande au moins un champ.": "A photo collection needs at least one field.",
  "Valeurs possibles": "Possible values",
  "Valeurs possibles, séparées par des virgules. Une valeur hors liste est refusée.": "Possible values, separated by commas. A value outside the list is refused.",
  "ajoute d'abord un champ texte": "add a text field first",
  "ce qu'il faut y mettre, avec un exemple": "what to put in it, with an example",
  "ce que le modèle doit relever": "what the model should note",
  "ex. : {0}": "e.g. {0}",
  "ex. auteur": "e.g. author",
  "ex. à lire, en cours, lu": "e.g. to read, reading, read",
  "fiches": "records",
  "nom technique : {0}": "technical name: {0}",
  "séparées par des virgules": "separated by commas",
  "un objet JSON est attendu": "a JSON object is expected",
  "Description du modèle (facultatif)": "Template description (optional)",
  "Enregistrer comme modèle…": "Save as template…",
  "Enregistrer le modèle": "Save template",
  "Modèle supprimé.": "Template deleted.",
  "Mon modèle : {0}": "My template: {0}",
  "Ne pas enregistrer de modèle.": "Do not save a template.",
  "Partir d'un modèle": "Start from a template",
  "Point de départ du schéma : le schéma proposé, un modèle fourni par le plugin ou un modèle que tu as enregistré. Les champs restent modifiables ensuite ; le modèle n'est qu'une copie.": "Starting point of the schema: the proposed schema, a template provided by the plugin or one you saved. The fields can still be changed afterwards; the template is only a copy.",
  "Supprime ce modèle enregistré. Les collections déjà créées avec lui ne changent pas.": "Deletes this saved template. Collections already created with it do not change.",
  "Supprimer ce modèle": "Delete this template",
  "Supprimer le modèle « {0} » ? Les collections déjà créées ne changent pas.": "Delete the template \"{0}\"? Collections already created do not change.",
  "Titre du modèle": "Template title",
  "ex. Ma bibliothèque": "e.g. My library",
  "à quoi il sert": "what it is for",
  "Enregistre les champs ci-dessus (et la consigne pour des photos) comme modèle réutilisable par cet agent. Si le partage des modèles est activé dans la configuration, tu peux aussi le proposer à tous les agents de l'installation.": "Saves the fields above (and the instructions, for photos) as a template this agent can reuse. If template sharing is on in the configuration, you can also offer it to every agent of the installation.",
  "Modèle partagé : {0}": "Shared template: {0}",
  "Modèle « {0} » enregistré : il est proposé pour les prochaines collections de cet agent.": "Template \"{0}\" saved: it is offered for this agent's next collections.",
  "Modèle « {0} » enregistré : il est proposé à tous les agents qui partagent les modèles.": "Template \"{0}\" saved: it is offered to every agent that shares templates.",
  "Partager avec tous les agents de l'installation": "Share with every agent of the installation",
  "Dépendance manquante : whoosh-ng": "Missing dependency: whoosh-ng",
  "(réponse non conservée : décrite avant cette version, utilise « Redécrire »)": "(answer not kept: described before this version, use \"Describe again\")",
  "Aperçu de l'index": "Index preview",
  "Aucun élément.": "No items.",
  "Chemin de l'image": "Image path",
  "Description…": "Describing…",
  "Décrite le {0}": "Described on {0}",
  "Envoie une seule image au modèle avec la consigne et le schéma de la collection, et montre ce qu'il répond. Rien n'est indexé : pratique pour ajuster la consigne avant de tout relancer.": "Sends a single image to the model with the collection's instructions and schema, and shows its answer. Nothing is indexed: handy to adjust the instructions before running everything again.",
  "Filtrer par titre ou texte": "Filter by title or text",
  "Masquer": "Hide",
  "Masquer les échecs": "Hide failures",
  "Montre ce que l'index contient vraiment : les valeurs relevées pour chaque élément, leur répartition par champ, les champs vides, les valeurs hors des choix ou « indéterminé », et les photos dont la description a échoué. Clique sur une valeur pour filtrer.": "Shows what the index really holds: the values recorded for each item, how they spread per field, empty fields, values outside the choices or \"undetermined\", and photos whose description failed. Click a value to filter.",
  "Nouvelle description de {0} lancée.": "New description of {0} started.",
  "Oublie la description de cette photo et la fait redécrire tout de suite, avec la consigne et le schéma actuels.": "Forgets this photo's description and has it described again right away, with the current instructions and schema.",
  "Pas de schéma : seuls le titre et le texte sont indexés.": "No schema: only the title and text are indexed.",
  "Photos : la réponse brute du modèle de vision, telle qu'il l'a renvoyée. Autres collections : le texte réellement indexé.": "Photos: the vision model's raw answer, as it returned it. Other collections: the text actually indexed.",
  "Précédent": "Previous",
  "Redécrire": "Describe again",
  "Réponse du modèle": "Model answer",
  "Seulement les éléments hors schéma": "Only items off the schema",
  "Suivant": "Next",
  "Tester": "Test",
  "Tester la consigne et le schéma sur une image": "Test the instructions and schema on one image",
  "Texte indexé": "Indexed text",
  "Voir les échecs ({0})": "Show failures ({0})",
  "décrite par {0}": "described by {0}",
  "hors des choix": "not in the choices",
  "indéterminé": "undetermined",
  "obligatoire": "required",
  "obligatoire vide": "required, empty",
  "vide": "empty",
  "{0} extrait(s) indexé(s)": "{0} indexed chunk(s)",
  "{0} hors schéma": "{0} off the schema",
  "{0} résultat(s)": "{0} result(s)",
  "{0} · {1} ms · rien n'est indexé": "{0} · {1} ms · nothing is indexed",
  "{0} échec(s) de description": "{0} failed description(s)",
  "{0} élément(s) indexé(s)": "{0} indexed item(s)",
  "{0}–{1} sur {2}": "{0}–{1} of {2}",
  "Écarts relevés à la description : {0}": "Issues found when describing: {0}",
  "{0} : {1}": "{0}: {1}",
  "Ajouter « {0} » aux choix de « {1} » ? Changer le schéma fait redécrire toutes les photos de la collection au prochain passage.": "Add \"{0}\" to the choices of \"{1}\"? Changing the schema has every photo of the collection described again on the next run.",
  "« {0} » ajouté aux choix de « {1} ».": "\"{0}\" added to the choices of \"{1}\".",
  "Qualité des descriptions": "Description quality",
  "{0} valide(s)": "{0} valid",
  "{0} corrigée(s) (valeur hors liste → indéterminé)": "{0} corrected (value not in the list → undetermined)",
  "{0} écartée(s) après {1} essais": "{0} set aside after {1} tries",
  "{0} à réessayer": "{0} to retry",
  "{0} photo(s) décrite(s) avec un ancien schéma ou une ancienne consigne : redécrites au prochain passage.": "{0} photo(s) described with an older schema or instructions: described again on the next run.",
  "Valeurs inconnues les plus fréquentes :": "Most frequent unknown values:",
  "Ajouter aux choix": "Add to the choices",
  "Chaque réponse du modèle passe par le contrat du schéma. Une valeur hors de la liste d'un choix devient « indéterminé » (fiche corrigée) quand la liste a cette valeur. Une réponse inexploitable ou sans champ obligatoire n'est pas indexée : la photo est réessayée, puis écartée après plusieurs essais (« Redécrire » la relance). Clique sur une valeur inconnue fréquente pour l'ajouter aux choix ; pour la recherche seulement, ajoute-la plutôt comme synonyme.": "Every model answer goes through the schema contract. A value outside a choice list becomes \"undetermined\" (corrected record) when the list has that value. An unusable answer, or one without a required field, is not indexed: the photo is retried, then set aside after several tries (\"Describe again\" restarts it). Click a frequent unknown value to add it to the choices; for search only, add it as a synonym instead.",
  "Synonymes (facultatif)": "Synonyms (optional)",
  "une ligne par mot : mot: synonyme1, synonyme2": "one line per word: word: synonym1, synonym2",
  "facture: note, reçu\ncheveux foncés: noirs, bruns": "invoice: bill, receipt\ndark hair: black, brown",
  "Chercher aussi en anglais (légendes en anglais, recherche en français)": "Also search in English (English captions, French queries)",
  "Mots cherchés en plus d'un mot de la requête, avec un poids plus faible. Une ligne par mot : « facture: note, reçu ». Une clé de plusieurs mots (« cheveux foncés ») ne s'applique que si tous ses mots sont dans la requête. Complète les dictionnaires fournis et le fichier synonyms.yaml du profil.": "Words searched in addition to a query word, with a lower weight. One line per word: \"invoice: bill, receipt\". A key of several words (\"dark hair\") applies only when all its words are in the query. Adds to the bundled dictionaries and the profile's synonyms.yaml file.",
  "Les légendes produites en anglais sont plus stables. Avec cette option, une recherche en français cherche aussi les mots anglais correspondants (dictionnaire fourni d'environ 750 mots : vêtements, couleurs, cadrages, lieux, objets) : « robe rouge » trouve « red dress ».": "Captions produced in English are more stable. With this option, a French search also looks for the matching English words (bundled dictionary of about 750 words: clothing, colours, framing, places, objects): \"robe rouge\" finds \"red dress\".",
  "Tester le rappel": "Test the recall",
  "Un message comme ceux envoyés à l'agent": "A message like those sent to the agent",
  "Mode : {0}": "Mode: {0}",
  "vu depuis une session locale (admin)": "seen from a local session (admin)",
  "synonymes : {0}": "synonyms: {0}",
  "Bloc injecté avant le message": "Block injected before the message",
  "(rien : aucun résultat, ou message trop court)": "(nothing: no result, or message too short)",
  "Classement unifié": "Unified ranking",
  "Source": "Source",
  "Rang dans la source": "Rank in source",
  "Poids": "Weight",
  "Score fusionné": "Fused score",
  "Score dans la source": "Score in source",
  "Montre ce que le rappel automatique ajouterait avant un message : le bloc injecté (selon le mode du rappel) et, pour chaque ligne du classement unifié, sa source, son rang dans la source, le poids de la source et le score fusionné (poids / (60 + rang)). Vu depuis une session locale, qui voit tous les souvenirs : dans un groupe, l'agent en voit moins.": "Shows what the automatic recall would add before a message: the injected block (depending on the recall mode) and, for each line of the unified ranking, its source, its rank in the source, the source weight and the fused score (weight / (60 + rank)). Seen from a local session, which sees every memory: in a group, the agent sees less.",
  "utilisée": "used",
  "déjà connue": "already known",
  "rien à changer": "nothing to change",
  "périmée": "outdated",
  "sans réponse": "no answer",
  "Notes en cours de travail": "Notes while working",
  "Activées": "On",
  "Désactivées": "Off",
  "Session": "Session",
  "Note": "Note",
  "Verdict": "Verdict",
  "Aucune note pour l'instant.": "No notes yet.",
  "Pendant que l'agent travaille, une recherche tourne en arrière-plan à chaque nouvelle demande, puis toutes les 5 actions ou après un outil en échec. Un souvenir pertinent et nouveau est ajouté au résultat de l'outil suivant, cité avec son id ; l'agent répond par un verdict. « utilisée » et « périmée » ajustent le score de confiance du souvenir. Réglage « Notes en cours de travail » de la page Mémoire de Hermes.": "While the agent works, a search runs in the background at each new request, then every 5 actions or after a failed tool. A relevant new memory is added to the next tool result, quoted with its id; the agent answers with a verdict. \"used\" and \"outdated\" adjust the memory's trust score. Setting \"Notes while working\" on Hermes' Memory page.",
  "Image sensible masquée (réglage « Images sensibles dans le dashboard »)": "Sensitive image hidden (setting \"Sensitive images in the dashboard\")",
  "Image masquée": "Image hidden",
  "Image sensible : cliquer pour l'afficher": "Sensitive image: click to show",
  "Afficher": "Show",
  "{0} (absent du serveur)": "{0} (not on the server)",
  "Relire la liste des outils du serveur.": "Reload the server's tool list.",
  "Saisir le nom de l'outil à la main.": "Type the tool name by hand.",
  "Saisir": "Type",
  "Lister les outils du serveur MCP choisi.": "List the tools of the chosen MCP server.",
  "Lecture…": "Reading…",
  "Lister les outils": "List tools",
  "Outils indisponibles : {0}": "Tools unavailable: {0}",
  "Lecture des outils du serveur…": "Reading the server's tools…",
  "Paramètres : {0}": "Parameters: {0}",
  "argument image détecté : {0}": "image argument detected: {0}",
  "Le serveur ne propose aucun outil.": "The server offers no tools.",
  "· v{0} installée : redémarre Hermes pour l'utiliser": "\u00b7 v{0} installed: restart Hermes to use it"
};

// Interface whoosh-memory partagée entre l'onglet de l'ancien dashboard (dashboard/dist/index.js)
// et la page du Webapp / Hermes Desktop (desktop/plugin.js). Source unique : scripts/build_ui.py
// insère ce fichier dans les deux enveloppes (ui/dashboard.js, ui/desktop.js). Ne pas éditer les
// fichiers générés.
//
// env : React, h (createElement), components {Card, CardHeader, CardTitle, CardContent, Badge},
// button(props, active, children), api(path, method, body) -> Promise<JSON>,
// thumb(path) -> Promise<{url, release?} | null>, confirm(text), later(fn), onProgress(fn) -> dispose,
// pollActive / pollIdle (ms), liveText, settingsWhere.
function createWhooshMemoryUI(env) {
  "use strict";
  var React = env.React;
  var h = env.h;
  var useState = React.useState;
  var useEffect = React.useEffect;
  var useCallback = React.useCallback;
  var useRef = React.useRef;
  var C = env.components;
  var Card = C.Card;
  var CardHeader = C.CardHeader;
  var CardTitle = C.CardTitle;
  var CardContent = C.CardContent;
  var Badge = C.Badge;

  // -- langue ---------------------------------------------------------------------
  // Les textes sont écrits en français ; T() les traduit avec le catalogue anglais
  // (ui/i18n_en.js, clé = texte français, {0} {1}… = valeurs insérées). Toute autre langue
  // que le français affiche l'anglais. La langue vient de l'hôte (env.useLang) : celle
  // de Hermes dans le Webapp et Desktop, celle du navigateur dans l'ancien dashboard.
  var EN = env.messages || {};
  var LANG = "fr";

  function T(text) {
    var out = LANG === "fr" || EN[text] === undefined ? text : EN[text];
    for (var i = 1; i < arguments.length; i++) out = out.split("{" + (i - 1) + "}").join(String(arguments[i]));
    return out;
  }

  function useLang() {
    var raw = env.useLang ? env.useLang() : "fr";
    LANG = /^fr/i.test(String(raw || "")) ? "fr" : "en";
    return LANG;
  }

  var inputCls = "w-full rounded-md border border-border bg-background px-3 py-2 text-sm";
  var labelCls = "text-xs font-medium text-muted-foreground";

  // Chaque appel transmet la langue : libellés des réglages et messages d'erreur traduits.
  function api(path, method, body) {
    return env.api(path + (path.indexOf("?") < 0 ? "?" : "&") + "lang=" + LANG, method, body);
  }

  function errText(err) {
    if (err && typeof err.detail === "string") return err.detail;
    if (err && err.body && typeof err.body.detail === "string") return err.body.detail;
    var msg = String((err && err.message) || err);
    var m = msg.match(/"detail"\s*:\s*"([^"]+)"/);
    return m ? m[1] : msg;
  }

  // Bulle d'aide : « ? » à survoler, cliquer ou atteindre au clavier.
  function Help(props) {
    var _o = useState(false), open = _o[0], setOpen = _o[1];
    return h("span", {
      className: "relative inline-flex",
      onMouseEnter: function () { setOpen(true); },
      onMouseLeave: function () { setOpen(false); }
    },
      h("button", {
        type: "button", "aria-label": T("Aide"), "aria-expanded": open,
        className: "ml-1 inline-flex h-4 w-4 items-center justify-center rounded-full border border-border text-[10px] leading-none text-muted-foreground hover:bg-muted",
        onClick: function (e) { e.preventDefault(); setOpen(!open); },
        onFocus: function () { setOpen(true); },
        onBlur: function () { setOpen(false); }
      }, "?"),
      open ? h("span", {
        role: "tooltip",
        className: "absolute left-5 top-0 z-50 w-72 rounded-md border border-border bg-popover p-2 text-xs font-normal normal-case text-popover-foreground shadow-lg"
      }, props.text) : null);
  }

  function Field(props) {
    return h("label", { className: "flex flex-col gap-1" },
      h("span", { className: labelCls + " flex items-center" }, props.label,
        props.help ? h(Help, { text: props.help }) : null),
      props.children,
      props.hint ? h("span", { className: "text-xs text-muted-foreground" }, props.hint) : null);
  }

  // Bouton avec bulle native (title) : l'aide s'affiche au survol.
  function Btn(props) {
    var rest = Object.assign({ type: "button" }, props);
    delete rest.help;
    delete rest.active;
    if (props.help) { rest.title = props.help; rest["aria-label"] = undefined; }
    return env.button(rest, !!props.active, props.children);
  }

  var HELP_FR = {
    name: "Identifiant de la collection, utilisé par l'agent (whoosh_collection_search, collections=[...]). Ne peut plus être changé ensuite.",
    kind: "Photos : chaque image est envoyée au modèle de vision, qui remplit les champs ci-dessous ; la fiche est ensuite indexée. Fichiers : le texte des documents est indexé, les champs sont lus dans leurs métadonnées. Veille : sources enregistrées par l'agent. Fiches : entrées remplies par l'agent selon tes champs (contacts, lectures, recettes, matériel…).",
    sessions: "Chaque conversation retenue par la mémoire, avec dans l'ordre : les échanges, les rappels automatiques et les outils de mémoire utilisés (journal des accès), les notes envoyées pendant le travail et leur verdict, les actions et échecs d'outils, les médias reçus, et les faits tirés de la conversation.",
    memory_graph: "Tous les souvenirs et leurs liens de provenance : un fait relié aux conversations dont il vient, un résumé aux faits qu'il résume, une entité à ses relations et aux souvenirs qui la citent. Molette : zoom ; glisser : déplacer ; survol : voisins ; clic : texte, liens, épingler, oublier ; « Vue locale » : un souvenir et ses voisins.",
    sharing: "Une ligne par contenu, une colonne par agent (profil Hermes) : cochez ce que chaque agent peut lire. Les collections apparaissent chez lui en lecture seule, sous le nom agent/collection, dans ses outils de recherche (pas dans le rappel automatique) ; les faits et les entités dans whoosh_facts et whoosh_entities. Chacun de ses accès est noté dans le journal des accès de cet agent. Une collection privée ne se partage pas.",
    access_log: "Chaque lecture de la mémoire : outils de recherche, rappel automatique, et accès des autres agents aux collections partagées (↘). Les secrets sont masqués dans les requêtes. Réglage « Journal des accès ».",
    private: "Une collection privée n'est visible que des admins et des agents autorisés (cron, sous-agents). Les autres utilisateurs ne la voient pas et ne peuvent pas y chercher.",
    description: "Affichée à l'agent dans son prompt : c'est elle qui lui dit quand chercher dans cette collection. Dis quoi et quand.",
    paths: "Dossiers du serveur à indexer, sous-dossiers compris. Seuls HERMES_HOME et les racines de collections_allowed_roots sont accessibles ; en Docker, le dossier de l'hôte doit être monté dans le conteneur.",
    extensions: "Limite l'indexation à ces extensions. Vide : toutes les images (photos) ou tous les formats lisibles (fichiers). Les fichiers sensibles (.env, clés…) ne sont jamais indexés.",
    schema: "Les informations à relever pour chaque élément de la collection, en plus des champs de base. Un schéma est proposé pour chaque type : garde-le, modifie-le ou ajoute tes champs. Les champs servent de filtres à l'agent (whoosh_collection_search, where).",
    field_name: "Nom du champ, en clair. Le nom technique utilisé par l'agent en est déduit (minuscules, sans accents ni espaces).",
    field_type: "Texte : champ libre, cherché par mots. Liste de choix : une valeur parmi celles que tu donnes, filtrable exactement. Mots-clés : plusieurs mots courts. Nombre : filtrable par intervalle. Date : AAAA-MM-JJ, filtrable par mois ou par intervalle. Recherche par le sens : retrouve un élément par une formulation proche, sur les champs choisis ; enregistrée dès maintenant, active quand whoosh-ng proposera la recherche vectorielle.",
    field_hint: "Indication donnée à celui qui remplit le champ (modèle de vision ou agent) : ce qu'il faut y mettre, avec un exemple.",
    field_values: "Valeurs possibles, séparées par des virgules. Une valeur hors liste est refusée.",
    field_required: "L'agent doit donner une valeur, sinon la fiche est refusée avec la liste des champs attendus.",
    field_source: "Champs dont le texte est utilisé pour la recherche par le sens.",
    schema_json: "Le même schéma en JSON, pour copier, coller ou écrire à la main. Une fiche d'exemple est aussi acceptée : « a / b / c » devient une liste de choix, une liste des mots-clés, un autre texte un champ libre.",
    schema_reset: "Remplacer les champs par le schéma proposé pour ce type.",
    template: "Point de départ du schéma : le schéma proposé, un modèle fourni par le plugin ou un modèle que tu as enregistré. Les champs restent modifiables ensuite ; le modèle n'est qu'une copie.",
    template_save: "Enregistre les champs ci-dessus (et la consigne pour des photos) comme modèle réutilisable par cet agent. Si le partage des modèles est activé dans la configuration, tu peux aussi le proposer à tous les agents de l'installation.",
    template_delete: "Supprime ce modèle enregistré. Les collections déjà créées avec lui ne changent pas.",
    prompt: "Texte ajouté à la consigne envoyée au modèle de vision : qui est sur les photos, langue, style, ce qu'il faut ignorer. Pour un serveur MCP, il faut aussi renseigner « Argument consigne de l'outil » dans les réglages, sinon la consigne n'est pas transmise.",
    memory_explorer: "Tous les souvenirs de l'index mémoire de ce profil : tours de conversation, faits, notes et entrées de MEMORY.md. Épingler un souvenir le place plus haut dans le rappel et le protège de la durée de conservation. Oublier le supprime, ainsi que les faits qui n'avaient que lui pour source. L'export (JSONL versionné) sert de sauvegarde ou à passer la mémoire sur une autre machine ; les vecteurs sont recalculés à l'arrivée.",
    facts: "En fin de conversation, le modèle auxiliaire de Hermes en extrait les faits durables (préférences, décisions, engagements). Une nouvelle valeur remplace l'ancienne, qui reste dans l'historique. L'agent les consulte avec whoosh_facts.",
    vectors: "Chaque souvenir reçoit un vecteur calculé en arrière-plan par le modèle d'embeddings choisi dans l'onglet Réglages (groupe Recherche). La recherche combine mots et sens une fois tous les souvenirs vectorisés ; avant, elle se fait par mots. Changer de modèle relance le calcul.",
    vision_tool: "Outil du serveur MCP qui décrit les fichiers de cette collection, par exemple un outil pour les vidéos (analyze_animation_json) à côté de celui des photos. Vide : l'outil choisi dans les réglages. Changer d'outil relance les descriptions. Son argument image est détecté (image_base64, video_base64…).",
    media: "Images : photos (jpg, png, webp…). Vidéos : GIF animés et courtes vidéos (mp4, webm, mov…), envoyés tels quels au serveur MCP qui en extrait des images ; taille limitée par le réglage « Taille max d'une vidéo ».",
    prompt_mode: "« Ajoutée » : ta consigne puis la liste des champs à remplir en JSON (modèles capables : Hermes, API OpenAI). « Seule » : ta consigne est envoyée telle quelle ; la réponse libre va dans le champ « description… » (petits modèles comme moondream).",
    limit: "Nombre maximal d'images décrites lors de ce passage (chaque image = un appel au modèle). Les suivantes restent « en attente » et seront traitées au prochain passage.",
    browse_roots: "Revenir à la liste des racines autorisées.",
    browse_parent: "Remonter d'un dossier.",
    browse_go: "Ouvrir le chemin saisi (il doit se trouver sous une racine autorisée).",
    browse_preview: "Afficher quelques images du dossier pour vérifier que c'est le bon.",
    browse_pick: "Ajouter ce dossier (et ses sous-dossiers) aux sources de la collection.",
    browse_open: "Parcourir les dossiers du serveur pour choisir ceux à indexer.",
    index: "Indexer les nouveautés : seules les images ou fichiers nouveaux ou modifiés sont traités ; les photos déjà décrites viennent du cache.",
    rebuild: "Vider l'index et tout réindexer. Pour les photos, les descriptions en cache sont réutilisées (pas de nouvel appel au modèle si les champs et la consigne n'ont pas changé).",
    edit: "Changer la description, les dossiers, les champs ou la consigne. Ajouter un champ ou changer la consigne relance les descriptions au prochain passage.",
    drop: "Supprimer la collection et son index. Les fichiers et les photos sur le disque ne sont pas touchés.",
    lot: "Nombre d'images à décrire pour le prochain passage (vide : réglage photos_batch_size).",
    create: "Créer la collection puis lancer un premier passage en arrière-plan ; suis l'avancement dans la liste.",
    save: "Enregistrer les modifications. Pense à relancer « Indexer » ensuite.",
    codemode: "Avec le plugin codemode, l'agent écrit un court script qui enchaîne les appels (MCP, recherches whoosh-memory, veille) et ne renvoie que le résultat : moins d'allers-retours et de gros résultats dans le contexte. whoosh-memory détecte codemode au démarrage et lui ajoute ses outils de recherche (réglage codemode_integration). Sans codemode, tout fonctionne normalement.",
    codemode_connect: "Ajoute wm_skill_search, wm_collection_search, wm_veille_search et wm_veille_add à la liste extra_tools de codemode, sans toucher au reste. Effet au prochain appel codemode.",
    indexing: "Avancement des indexations en arrière-plan : index des skills (au démarrage et quand un skill change), scans des collections et descriptions de photos, qu'ils soient lancés ici, par l'agent ou par une tâche cron. {live}",
    progress_row: "Barre : éléments traités sur le total de ce passage. « reste ≈ » est une estimation d'après la vitesse actuelle. « interrompu » : la tâche ne donne plus de nouvelles (redémarrage de la passerelle…) ; relance l'indexation, le travail déjà fait est conservé.",
    idx_memory: "Conversations et entrées MEMORY.md / USER.md indexées (morceaux de texte).",
    memory_detail: "Hermes garde sa mémoire dans MEMORY.md et USER.md (copie injectée dans le prompt au début de chaque session, avec un plafond de caractères). whoosh-memory en tient une copie cherchable dans son index « mémoire », avec les conversations et les notes de l'agent. Une entrée retirée de MEMORY.md ou USER.md (quand Hermes condense sa mémoire) reste dans l'index comme archive.",
    memory_sync: "Relit MEMORY.md et USER.md : indexe les entrées absentes de l'index (écrites avant le plugin ou à la main) et archive celles qui ont disparu des fichiers. Fait aussi au démarrage de chaque session.",
    memory_archives: "Entrées retirées de MEMORY.md ou USER.md, gardées cherchables. Poids réduit au rappel automatique (réglage memory_archive_weight). Seul un oubli explicite (whoosh_forget) les efface.",
    idx_skills: "Morceaux de skills indexés (SKILL.md et annexes), utilisés par whoosh_skill_search.",
    idx_veille: "Articles de veille enregistrés par l'agent (whoosh_veille_add).",
    backend: "Le modèle de vision se règle dans {where} : Hermes, serveur MCP (ex. moondream) ou API compatible OpenAI.",
    purge: "Supprime les fiches plus anciennes que l'âge maximal de la collection (fait aussi au démarrage de l'agent).",
    settings: "Tous les réglages de whoosh-memory, et seulement ici : rappel, recherche, faits, contenu indexé, collections, accès, outils (onglet Réglages) et modèle de vision (onglet Vision). Les scans lancés ici les appliquent tout de suite ; l'agent les prend à sa prochaine session.",
    secret_clear: "Supprime le secret du .env du profil.",
    agent: "Agent (profil Hermes) dont la page affiche et modifie la mémoire, les collections et les réglages, serveurs MCP compris. Par défaut, celui de la conversation en cours ; le choix est retenu.",
    skills_update: "Indexe les skills ajoutés ou modifiés depuis le dernier passage. Fait aussi automatiquement à l'ouverture de cette page et au début de chaque conversation.",
    skills_rebuild: "Vide l'index des skills et réindexe tous les skills.",
    veille_schema: "Le schéma est le même pour toutes les collections de veille : l'agent remplit les champs « agent » avec whoosh_veille_add, les autres sont tenus à jour automatiquement. La recherche porte sur le titre, le résumé, les points clés et les thèmes.",
    secret: "Secret rangé dans le .env du profil par Hermes ; jamais affiché ici.",
    preview: "Montre ce que l'index contient vraiment : les valeurs relevées pour chaque élément, leur répartition par champ, les champs vides, les valeurs hors des choix ou « indéterminé », et les photos dont la description a échoué. Clique sur une valeur pour filtrer.",
    preview_detail: "Photos : la réponse brute du modèle de vision, telle qu'il l'a renvoyée. Autres collections : le texte réellement indexé.",
    redescribe: "Oublie la description de cette photo et la fait redécrire tout de suite, avec la consigne et le schéma actuels.",
    describe_test: "Envoie une seule image au modèle avec la consigne et le schéma de la collection, et montre ce qu'il répond. Rien n'est indexé : pratique pour ajuster la consigne avant de tout relancer.",
    quality: "Chaque réponse du modèle passe par le contrat du schéma. Une valeur hors de la liste d'un choix devient « indéterminé » (fiche corrigée) quand la liste a cette valeur. Une réponse inexploitable ou sans champ obligatoire n'est pas indexée : la photo est réessayée, puis écartée après plusieurs essais (« Redécrire » la relance). Clique sur une valeur inconnue fréquente pour l'ajouter aux choix ; pour la recherche seulement, ajoute-la plutôt comme synonyme.",
    synonyms: "Mots cherchés en plus d'un mot de la requête, avec un poids plus faible. Une ligne par mot : « facture: note, reçu ». Une clé de plusieurs mots (« cheveux foncés ») ne s'applique que si tous ses mots sont dans la requête. Complète les dictionnaires fournis et le fichier synonyms.yaml du profil.",
    query_bridge: "Les légendes produites en anglais sont plus stables. Avec cette option, une recherche en français cherche aussi les mots anglais correspondants (dictionnaire fourni d'environ 750 mots : vêtements, couleurs, cadrages, lieux, objets) : « robe rouge » trouve « red dress ».",
    recall_test: "Montre ce que le rappel automatique ajouterait avant un message : le bloc injecté (selon le mode du rappel) et, pour chaque ligne du classement unifié, sa source, son rang dans la source, le poids de la source et le score fusionné (poids / (60 + rang)). Vu depuis une session locale, qui voit tous les souvenirs : dans un groupe, l'agent en voit moins.",
    work_notes: "Pendant que l'agent travaille, une recherche tourne en arrière-plan à chaque nouvelle demande, puis toutes les 5 actions ou après un outil en échec. Un souvenir pertinent et nouveau est ajouté au résultat de l'outil suivant, cité avec son id ; l'agent répond par un verdict. « utilisée » et « périmée » ajustent le score de confiance du souvenir. Réglage « Notes en cours de travail » de la page Mémoire de Hermes."
  };

  // Aide traduite à l'affichage (la langue peut changer pendant que la page est ouverte).
  function H(key) {
    return T(HELP_FR[key]).replace("{where}", T(env.settingsWhere)).replace("{live}", T(env.liveText));
  }
  var HELP = {};
  Object.keys(HELP_FR).forEach(function (key) {
    Object.defineProperty(HELP, key, { get: function () { return H(key); } });
  });

  function scanText(c) {
    var s = c.last_scan;
    if (c.running) return T("indexation en cours…");
    if (!s && c.kind === "veille") return T("dernière fiche : {0}", c.last_collected || "—");
    if (!s) return T("jamais indexée");
    if (s.error) return T("erreur : {0}", s.error);
    if (c.kind === "veille") {
      return T("dernière fiche : {0}", c.last_collected || "—") + (s.purged ? " · " + T("{0} purgée(s)", s.purged) : "");
    }
    if (c.kind === "photos") {
      return T("{0} décrites, {1} en cache, {2} en attente, {3} erreurs",
        s.described || 0, s.cached || 0, s.pending || 0, s.errors || 0);
    }
    return T("{0} indexés, {1} erreurs", s.indexed || 0, s.errors || 0);
  }

  // -- parcours des dossiers --------------------------------------------------

  function Thumb(props) {
    var _s = useState(null), url = _s[0], setUrl = _s[1];
    var _r = useState(false), revealed = _r[0], setRevealed = _r[1];
    var hidden = props.sensitive && props.display === "hide";
    var blurred = props.sensitive && props.display !== "show" && !hidden && !revealed;
    var video = /\.(mp4|webm|mov|mkv|m4v)$/i.test(props.path || "");
    useEffect(function () {
      if (hidden || video) return undefined;  // image masquée : jamais téléchargée ; vidéo : pas d'aperçu
      var live = true, release = null;
      env.thumb(props.path).then(function (r) {
        if (!r) return;
        if (!live) { if (r.release) r.release(); return; }
        release = r.release || null;
        setUrl(r.url);
      }).catch(function () {});
      return function () { live = false; if (release) release(); };
    }, [props.path, hidden]);
    var box = "relative h-24 w-24 shrink-0 overflow-hidden rounded border border-border bg-muted";
    if (hidden) {
      return h("div", { className: box + " flex items-center justify-center p-1 text-center text-xs text-muted-foreground",
        title: T("Image sensible masquée (réglage « Images sensibles dans le dashboard »)") }, T("Image masquée"));
    }
    if (video && !hidden) {
      return h("div", { className: box + " flex items-center justify-center text-xs text-muted-foreground",
        title: props.path }, "▶ " + T("vidéo"));
    }
    return h("div", { className: box },
      url ? h("img", { src: url, alt: "", className: "h-full w-full object-cover",
        style: blurred ? { filter: "blur(18px)", transform: "scale(1.15)" } : undefined }) : null,
      blurred ? h("button", { type: "button", onClick: function () { setRevealed(true); },
        title: T("Image sensible : cliquer pour l'afficher"),
        className: "absolute inset-0 flex items-center justify-center text-xs font-medium text-white",
        style: { background: "rgba(0,0,0,0.25)" } }, T("Afficher")) : null);
  }

  function FolderBrowser(props) {
    var _d = useState(null), data = _d[0], setData = _d[1];
    var _e = useState(""), error = _e[0], setError = _e[1];
    var _p = useState(false), preview = _p[0], setPreview = _p[1];
    var _t = useState(""), typed = _t[0], setTyped = _t[1];

    var load = useCallback(function (path) {
      setError("");
      setPreview(false);
      api("/browse?path=" + encodeURIComponent(path || ""))
        .then(function (d) { setData(d); setTyped(d.path || ""); })
        .catch(function (e) { setError(errText(e)); });
    }, []);
    useEffect(function () { load(props.start || ""); }, [load, props.start]);

    if (!data) return h("div", { className: "text-sm" }, error || T("Chargement…"));
    var atRoots = !data.path;
    return h("div", { className: "flex flex-col gap-3 rounded-md border border-border p-3" },
      h("div", { className: "flex flex-wrap items-center gap-2" },
        h(Btn, { help: HELP.browse_roots, onClick: function () { load(""); } }, T("Racines")),
        data.parent ? h(Btn, { help: HELP.browse_parent, onClick: function () { load(data.parent); } }, T("↑ Parent")) : null,
        h("input", {
          className: inputCls + " flex-1 font-mono", value: typed,
          placeholder: T("Chemin du dossier"),
          onChange: function (e) { setTyped(e.target.value); },
          onKeyDown: function (e) { if (e.key === "Enter") load(typed); }
        }),
        h(Btn, { help: HELP.browse_go, onClick: function () { load(typed); } }, T("Aller"))),
      error ? h("div", { className: "text-sm text-destructive" }, error) : null,
      !atRoots ? h("div", { className: "flex flex-wrap items-center gap-2 text-sm" },
        h("span", null, T("{0} image(s) dans ce dossier", data.images)),
        data.videos ? h("span", null, T("{0} vidéo(s)", data.videos)) : null,
        data.images ? h(Btn, { help: HELP.browse_preview, onClick: function () { setPreview(!preview); } },
          preview ? T("Masquer l'aperçu") : T("Aperçu")) : null,
        h(Btn, { help: HELP.browse_pick, onClick: function () { props.onPick(data.path); } },
          T("Choisir ce dossier"))) : h("div", { className: "text-xs text-muted-foreground" },
        T("Racines autorisées (HERMES_HOME et collections_allowed_roots).")),
      preview ? h("div", { className: "flex flex-wrap gap-2" }, data.sample.slice(0, 8).map(function (n) {
        return h(Thumb, { key: n, path: data.path + "/" + n });
      })) : null,
      h("div", { className: "max-h-72 overflow-auto rounded border border-border" },
        data.dirs.length === 0 ? h("div", { className: "p-2 text-sm text-muted-foreground" }, T("Aucun sous-dossier")) : null,
        data.dirs.map(function (d) {
          return h("button", {
            type: "button", key: d.path,
            className: "flex w-full items-center gap-2 border-b border-border px-3 py-1.5 text-left text-sm hover:bg-muted",
            onClick: function () { load(d.path); }
          }, "📁 ", d.name);
        })),
      h("div", { className: "flex justify-end" },
        h(Btn, { help: T("Fermer le navigateur de dossiers."), onClick: props.onClose }, T("Fermer"))));
  }

  // -- formulaire -------------------------------------------------------------

  // -- schéma des champs : une ligne par champ (assistant), JSON en mode avancé ----------
  var FIELD_TYPES = [["text", "Texte"], ["choice", "Liste de choix"], ["keywords", "Mots-clés"],
    ["number", "Nombre"], ["date", "Date"], ["embedding", "Recherche par le sens (bientôt)"]];
  var rowSeq = 0;

  // Nom technique d'un champ : minuscules sans accents, « _ » à la place du reste.
  function slug(text) {
    var out = String(text || "").normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase()
      .replace(/[^a-z0-9]+/g, "_").replace(/^_+|_+$/g, "").slice(0, 40);
    return /^[0-9]/.test(out) ? "c_" + out : out;
  }

  function newRow(f) {
    f = f || {};
    rowSeq += 1;
    return { id: rowSeq, label: f.name || "", type: f.type || "text", description: f.description || "",
      values: (f.values || []).join(", "), required: !!f.required, source: (f.source || []).slice() };
  }

  function toRows(fields) { return (fields || []).map(newRow); }

  // Lignes → schéma explicite {fields: [...]} envoyé au serveur (lignes sans nom ignorées).
  function fromRows(rows) {
    var names = rows.map(function (r) { return slug(r.label); });
    return { fields: rows.filter(function (r) { return slug(r.label); }).map(function (r) {
      var out = { name: slug(r.label), type: r.type };
      if (r.description) out.description = r.description;
      if (r.type === "choice") out.values = r.values.split(",").map(function (v) { return v.trim(); }).filter(Boolean);
      if (r.type === "embedding") out.source = r.source.filter(function (n) { return names.indexOf(n) >= 0; });
      else if (r.required) out.required = true;
      return out;
    }) };
  }

  // JSON du mode avancé → lignes ; accepte aussi une fiche d'exemple (mêmes règles que le serveur).
  function rowsFromJson(obj) {
    if (obj && Array.isArray(obj.fields)) return toRows(obj.fields);
    if (!obj || typeof obj !== "object" || Array.isArray(obj)) throw new Error(T("un objet JSON est attendu"));
    return Object.keys(obj).map(function (name) {
      var v = obj[name];
      if (v && typeof v === "object" && !Array.isArray(v)) return newRow(Object.assign({ name: name }, v,
        { values: v.values || v.choices || [], source: typeof v.source === "string" ? [v.source] : v.source }));
      if (Array.isArray(v)) return newRow({ name: name, type: "keywords" });
      if (typeof v === "number") return newRow({ name: name, type: "number" });
      var text = String(v == null ? "" : v).trim();
      if (/^\d{4}-\d{2}-\d{2}$/.test(text)) return newRow({ name: name, type: "date" });
      var parts = text.split(/\s*\/\s*/).filter(Boolean);
      if (parts.length >= 2 && !/\betc\b/i.test(text)) return newRow({ name: name, type: "choice", values: parts });
      return newRow({ name: name, type: "text", description: text ? T("ex. : {0}", text) : "" });
    });
  }

  function typeLabel(type) {
    var found = FIELD_TYPES.filter(function (t) { return t[0] === type; })[0];
    return found ? found[1] : type;
  }

  function kindInfo(types, kind) {
    return (types || []).filter(function (t) { return t.kind === kind; })[0] || null;
  }

  function defaultRows(types, kind) {
    var info = kindInfo(types, kind);
    return toRows(info && info.default_schema ? info.default_schema.fields : []);
  }

  function emptyForm(types) {
    return {
      mode: "create", name: "", description: "", kind: "photos", paths: [], extensions: "",
      rows: defaultRows(types, "photos"), rowsOrig: "", lockedNames: [], json: null, touched: false,
      template: "builtin:default-photos",
      prompt: "", prompt_mode: "complete", synonyms: "", query_bridge: "", media: "images", vision_tool: "",
      private: false, limit: "", sourcesOrig: [], settings: Object.assign({}, VEILLE_DEFAULTS)
    };
  }

  var VEILLE_DEFAULTS = { half_life_days: 30, max_age_days: 180, prefetch: false,
    prefetch_top_k: 2, prefetch_days: 30, prefetch_max_chars: 1200 };
  var VEILLE_FIELDS = [
    { key: "half_life_days", label: "Demi-vie de la fraîcheur (jours)", type: "number",
      help: "Dans les résultats, une fiche perd la moitié de son bonus de fraîcheur tous les N jours : plus la valeur est petite, plus les sources récentes passent devant." },
    { key: "max_age_days", label: "Âge maximal des fiches (jours)", type: "number",
      help: "Les fiches non revues depuis N jours (ni ajoutées ni remises à jour) sont supprimées au démarrage de l'agent et au bouton « Purger les anciennes ». 0 : jamais." },
    { key: "prefetch", label: "Rappel automatique avant chaque tour", type: "boolean",
      help: "Injecte les fiches récentes les plus proches du message dans le contexte de l'agent, sans qu'il ait à chercher. Coûte des tokens à chaque tour." },
    { key: "prefetch_top_k", label: "Fiches rappelées", type: "integer",
      help: "Nombre maximal de fiches injectées par tour (si le rappel automatique est activé)." },
    { key: "prefetch_days", label: "Ne rappeler que les N derniers jours", type: "number",
      help: "Limite le rappel automatique aux fiches récentes." },
    { key: "prefetch_max_chars", label: "Budget du rappel (caractères)", type: "integer",
      help: "Taille maximale du bloc de veille injecté avant un tour." }
  ];

  function VeilleSettings(props) {
    var s = props.settings;
    function set(key, value) { var n = Object.assign({}, s); n[key] = value; props.onChange(n); }
    return h("div", { className: "grid gap-4 md:grid-cols-3" }, VEILLE_FIELDS.map(function (f) {
      return h(Field, { key: f.key, label: T(f.label), help: T(f.help) },
        f.type === "boolean"
          ? h("label", { className: "flex items-center gap-2 py-2 text-sm" },
              h("input", { type: "checkbox", checked: !!s[f.key], onChange: function (e) { set(f.key, e.target.checked); } }),
              s[f.key] ? T("activé") : T("désactivé"))
          : h("input", { className: inputCls, type: "number", min: 0, value: s[f.key],
              onChange: function (e) { set(f.key, e.target.value === "" ? "" : Number(e.target.value)); } }));
    }));
  }

  // Ce que l'agent enregistre dans une collection de veille (schéma fixe, une fiche par URL).
  function VeilleSchema(props) {
    var fields = props.fields || [];
    if (!fields.length) return null;
    return h(Field, { label: T("Fiche enregistrée pour chaque source"), help: HELP.veille_schema },
      h("div", { className: "overflow-auto rounded border" },
        h("table", { className: "w-full text-left text-xs" },
          h("thead", null, h("tr", { className: "border-b bg-muted" },
            h("th", { className: "px-2 py-1 font-medium" }, T("Champ")),
            h("th", { className: "px-2 py-1 font-medium" }, T("Type")),
            h("th", { className: "px-2 py-1 font-medium" }, T("Rempli par")),
            h("th", { className: "px-2 py-1 font-medium" }, T("Contenu")))),
          h("tbody", null, fields.map(function (x) {
            return h("tr", { key: x.name, className: "border-b" },
              h("td", { className: "px-2 py-1 font-mono" }, x.name),
              h("td", { className: "px-2 py-1" }, x.type),
              h("td", { className: "px-2 py-1" }, x.filled_by),
              h("td", { className: "px-2 py-1 text-muted-foreground" }, x.description));
          })))));
  }

  var SCHEMA_LABELS = {
    photos: "Champs à remplir pour chaque photo",
    files: "Champs tirés des métadonnées des documents",
    veille: "Champs ajoutés à chaque source",
    records: "Champs de chaque fiche"
  };
  var FILLED_BY = {
    photos: "Remplis par le modèle de vision pour chaque photo.",
    files: "Remplis à partir des métadonnées de chaque document : en-tête YAML d'un Markdown, propriétés d'un PDF ou d'un Word. Une métadonnée est reprise quand elle porte le nom du champ ou un nom proche (auteur / author, date / created, mots_cles / keywords / tags…).",
    veille: "Remplis par l'agent pour chaque source, en plus des champs de base ci-dessus.",
    records: "Remplis par l'agent pour chaque fiche (whoosh_collection_add). Les valeurs sont vérifiées : une valeur hors liste, un nombre ou une date illisible est refusé."
  };

  // Assistant de schéma : une ligne par champ, sans JSON. Le mode avancé montre le JSON.
  function SchemaEditor(props) {
    var rows = props.rows, kind = props.kind, locked = props.locked || [];
    var agentFilled = kind === "records" || kind === "veille";
    var _e = useState(""), jsonError = _e[0], setJsonError = _e[1];

    // Un seul appel par action : deux mises à jour successives partiraient du même état.
    function onRows(next) { props.onChange({ rows: next }); }
    function setRow(id, patch) {
      onRows(rows.map(function (r) { return r.id === id ? Object.assign({}, r, patch) : r; }));
    }
    function move(i, delta) {
      var next = rows.slice(), j = i + delta;
      if (j < 0 || j >= next.length) return;
      var tmp = next[i]; next[i] = next[j]; next[j] = tmp;
      onRows(next);
    }
    function remove(id) { onRows(rows.filter(function (r) { return r.id !== id; })); }
    function openJson() { setJsonError(""); props.onChange({ json: JSON.stringify(fromRows(rows), null, 2) }); }
    function editJson(text) {
      props.onChange({ json: text });
      try { JSON.parse(text); setJsonError(""); } catch (e) { setJsonError(T("JSON invalide ({0})", e.message)); }
    }
    function closeJson() {
      try { props.onChange({ rows: rowsFromJson(JSON.parse(props.json)), json: null }); setJsonError(""); }
      catch (e) { setJsonError(T("JSON invalide ({0})", e.message)); }
    }
    var textNames = rows.filter(function (r) { return ["text", "choice", "keywords"].indexOf(r.type) >= 0 && slug(r.label); })
      .map(function (r) { return slug(r.label); });
    var base = (props.baseFields || []).map(function (f) { return f.name; });

    // Bloc <div> (pas <label>) : il contient lui-même des champs étiquetés.
    return h("div", { className: "flex flex-col gap-1" },
      h("span", { className: labelCls + " flex items-center" }, T(SCHEMA_LABELS[kind] || SCHEMA_LABELS.records),
        h(Help, { text: HELP.schema })),
      h("div", { className: "flex flex-col gap-2" },
        h("div", { className: "text-xs text-muted-foreground" }, T(FILLED_BY[kind] || FILLED_BY.records)),
        base.length && kind !== "veille" ? h("div", { className: "text-xs text-muted-foreground" },
          T("Champs de base, toujours présents : {0}", base.join(", "))) : null,
        props.json !== null && props.json !== undefined ? h(React.Fragment, null,
          h("textarea", { className: inputCls + " font-mono", rows: 12, value: props.json, "aria-label": T("Schéma en JSON"),
            onChange: function (e) { editJson(e.target.value); } }),
          jsonError ? h("div", { className: "text-xs text-destructive" }, jsonError) : null)
          : h("div", { className: "flex flex-col gap-2" },
            rows.length === 0 ? h("div", { className: "text-sm text-muted-foreground" },
              T("Aucun champ ajouté : seuls les champs de base sont enregistrés.")) : null,
            rows.map(function (r, i) {
              var isLocked = locked.indexOf(slug(r.label)) >= 0 && r.label === slug(r.label);
              var name = slug(r.label);
              return h("div", { key: r.id, className: "flex flex-col gap-2 rounded-md border border-border p-2" },
                h("div", { className: "grid gap-2 md:grid-cols-3" },
                  h("div", null, h(Field, { label: T("Nom du champ"), help: HELP.field_name,
                    hint: name && name !== r.label ? T("nom technique : {0}", name) : null },
                    h("input", { className: inputCls, value: r.label, disabled: isLocked, placeholder: T("ex. auteur"),
                      onChange: function (e) { setRow(r.id, { label: e.target.value }); } }))),
                  h("div", null, h(Field, { label: T("Type"), help: HELP.field_type },
                    h("select", { className: inputCls, value: r.type, disabled: isLocked,
                      onChange: function (e) { setRow(r.id, { type: e.target.value }); } },
                      FIELD_TYPES.map(function (t) { return h("option", { key: t[0], value: t[0] }, T(t[1])); })))),
                  h("div", null, h(Field, { label: T("Indication"), help: HELP.field_hint },
                    h("input", { className: inputCls, value: r.description,
                      placeholder: kind === "photos" ? T("ce que le modèle doit relever") : T("ce qu'il faut y mettre, avec un exemple"),
                      onChange: function (e) { setRow(r.id, { description: e.target.value }); } })))),
                r.type === "choice" ? h(Field, { label: T("Valeurs possibles"), help: HELP.field_values,
                  hint: T("séparées par des virgules") },
                  h("input", { className: inputCls, value: r.values, placeholder: T("ex. à lire, en cours, lu"),
                    onChange: function (e) { setRow(r.id, { values: e.target.value }); } })) : null,
                r.type === "embedding" ? h(Field, { label: T("Champs utilisés"), help: HELP.field_source },
                  h("div", { className: "flex flex-wrap gap-3 text-sm" },
                    textNames.length === 0 ? h("span", { className: "text-muted-foreground" }, T("ajoute d'abord un champ texte")) : null,
                    textNames.map(function (n) {
                      return h("label", { key: n, className: "flex items-center gap-1" },
                        h("input", { type: "checkbox", checked: r.source.indexOf(n) >= 0, onChange: function (e) {
                          setRow(r.id, { source: e.target.checked ? r.source.concat([n]) : r.source.filter(function (x) { return x !== n; }) });
                        } }), n);
                    }))) : null,
                h("div", { className: "flex flex-wrap items-center gap-2" },
                  agentFilled && r.type !== "embedding" ? h("label", { className: "flex items-center gap-2 text-sm" },
                    h("input", { type: "checkbox", checked: r.required, onChange: function (e) { setRow(r.id, { required: e.target.checked }); } }),
                    T("Obligatoire"), h(Help, { text: HELP.field_required })) : null,
                  h("span", { className: "flex-1" }),
                  h(Btn, { help: T("Monter ce champ."), disabled: i === 0, onClick: function () { move(i, -1); } }, "↑"),
                  h(Btn, { help: T("Descendre ce champ."), disabled: i === rows.length - 1, onClick: function () { move(i, 1); } }, "↓"),
                  h(Btn, { help: T("Retirer ce champ."), onClick: function () { remove(r.id); } }, T("Retirer"))));
            })),
        h("div", { className: "flex flex-wrap items-center gap-2" },
          props.json === null || props.json === undefined
            ? h(Btn, { help: T("Ajouter un champ à la fin de la liste."), onClick: function () { onRows(rows.concat([newRow()])); } }, T("+ Ajouter un champ"))
            : null,
          h(Btn, { help: HELP.schema_reset, onClick: function () { setJsonError(""); props.onChange({ rows: props.defaults(), json: null }); } },
            T("Revenir au schéma proposé")),
          props.json === null || props.json === undefined
            ? h(Btn, { help: HELP.schema_json, onClick: openJson }, T("Mode avancé (JSON)"))
            : h(Btn, { help: T("Revenir à l'éditeur, avec les champs du JSON."), onClick: closeJson }, T("Revenir à l'éditeur"))),
        props.hint ? h("div", { className: "text-xs text-muted-foreground" }, props.hint) : null));
  }

  // Point de départ du schéma : schéma proposé, galerie du plugin ou modèle enregistré.
  function TemplatePicker(props) {
    var list = (props.templates || []).filter(function (t) { return t.kind === props.kind; });
    var current = list.filter(function (t) { return t.id === props.value; })[0] || null;
    function label(t) {
      if (t.source !== "user") return t.title;
      return t.scope === "shared" ? T("Modèle partagé : {0}", t.title) : T("Mon modèle : {0}", t.title);
    }
    return h(Field, { label: T("Partir d'un modèle"), help: HELP.template,
      hint: current && current.description ? current.description : null },
      h("div", { className: "flex flex-wrap items-center gap-2" },
        h("div", { className: "flex-1" },
          h("select", { className: inputCls, value: current ? current.id : "", "aria-label": T("Partir d'un modèle"),
            onChange: function (e) {
              var t = list.filter(function (x) { return x.id === e.target.value; })[0];
              if (t) props.onPick(t);
            } },
            list.map(function (t) { return h("option", { key: t.id, value: t.id }, label(t)); }))),
        current && current.source === "user"
          ? h(Btn, { help: HELP.template_delete, onClick: function () { props.onDelete(current); } }, T("Supprimer ce modèle"))
          : null));
  }

  function SaveTemplate(props) {
    var _o = useState(false), open = _o[0], setOpen = _o[1];
    var _t = useState(""), title = _t[0], setTitle = _t[1];
    var _d = useState(""), desc = _d[0], setDesc = _d[1];
    var _b = useState(false), busy = _b[0], setBusy = _b[1];
    var _s = useState(false), shared = _s[0], setShared = _s[1];
    if (!open) {
      return h("div", null, h(Btn, { help: HELP.template_save, onClick: function () { setOpen(true); } },
        T("Enregistrer comme modèle…")));
    }
    function save() {
      setBusy(true);
      props.onSave(title, desc, shared ? "shared" : "profile").then(function (ok) {
        setBusy(false);
        if (ok) { setOpen(false); setTitle(""); setDesc(""); }
      });
    }
    return h("div", { className: "flex flex-col gap-2 rounded-md border border-border p-3" },
      h("div", { className: "grid gap-2 md:grid-cols-2" },
        h(Field, { label: T("Titre du modèle") },
          h("input", { className: inputCls, value: title, placeholder: T("ex. Ma bibliothèque"),
            onChange: function (e) { setTitle(e.target.value); } })),
        h(Field, { label: T("Description du modèle (facultatif)") },
          h("input", { className: inputCls, value: desc, placeholder: T("à quoi il sert"),
            onChange: function (e) { setDesc(e.target.value); } }))),
      props.canShare ? h("label", { className: "flex items-center gap-2 text-sm" },
        h("input", { type: "checkbox", checked: shared, onChange: function (e) { setShared(e.target.checked); } }),
        T("Partager avec tous les agents de l'installation")) : null,
      h("div", { className: "flex justify-end gap-2" },
        h(Btn, { help: T("Ne pas enregistrer de modèle."), onClick: function () { setOpen(false); } }, T("Annuler")),
        h(Btn, { help: HELP.template_save, disabled: busy || !title.trim(), onClick: save },
          busy ? "…" : T("Enregistrer le modèle"))));
  }

  function CollectionForm(props) {
    var f = props.form, set = props.setForm;
    var _b = useState(false), browsing = _b[0], setBrowsing = _b[1];
    var _s = useState(false), busy = _s[0], setBusy = _s[1];
    var edit = f.mode === "edit";

    function upd(key) {
      return function (e) {
        var v = e && e.target ? (e.target.type === "checkbox" ? e.target.checked : e.target.value) : e;
        var next = Object.assign({}, f); next[key] = v; set(next);
      };
    }
    function addPath(p) {
      if (f.paths.indexOf(p) < 0) set(Object.assign({}, f, { paths: f.paths.concat([p]) }));
      setBrowsing(false);
    }
    function removePath(p) {
      set(Object.assign({}, f, { paths: f.paths.filter(function (x) { return x !== p; }) }));
    }

    var noSource = f.kind === "veille" || f.kind === "records";

    function setKind(e) {
      var kind = e.target.value;
      set(Object.assign({}, f, { kind: kind, rows: defaultRows(props.types, kind), json: null, touched: false,
        template: "builtin:default-" + kind }));
    }

    function submit() {
      var rows = f.rows;
      if (f.json !== null && f.json !== undefined) {
        try { rows = rowsFromJson(JSON.parse(f.json)); } catch (e) {
          props.onError(T("Champs : JSON invalide ({0})", e.message)); return;
        }
      }
      var schema = fromRows(rows);
      if (f.kind === "photos" && !schema.fields.length) {
        props.onError(T("Une collection de photos demande au moins un champ.")); return;
      }
      var schemaChanged = JSON.stringify(schema) !== f.rowsOrig;
      setBusy(true);
      var exts = f.extensions ? f.extensions.split(/[,\s]+/).filter(Boolean) : null;
      var req;
      if (edit) {
        var body = {
          description: f.description,
          add_paths: f.paths.filter(function (p) { return f.sourcesOrig.indexOf(p) < 0; }),
          remove_paths: f.sourcesOrig.filter(function (p) { return f.paths.indexOf(p) < 0; }),
          private: f.private
        };
        if (exts) body.extensions = exts;
        if (f.kind === "photos") {
          body.prompt = f.prompt;
          body.prompt_mode = f.prompt_mode;
          body.media = f.media;
          body.vision_tool = f.vision_tool;
        }
        if (noSource) {
          body = { description: f.description, private: f.private };
          if (f.kind === "veille") body.settings = f.settings;
        }
        body.synonyms = f.synonyms;
        body.query_bridge = f.query_bridge;
        if (schemaChanged) body.schema = schema;
        req = api("/collections/" + encodeURIComponent(f.name), "PATCH", body);
      } else {
        req = api("/collections", "POST", {
          name: f.name, description: f.description, kind: f.kind,
          paths: noSource ? [] : f.paths,
          extensions: noSource ? null : exts, schema: schema.fields.length ? schema : null,
          prompt: f.prompt, prompt_mode: f.prompt_mode, private: f.private,
          synonyms: f.synonyms, query_bridge: f.query_bridge,
          media: f.kind === "photos" ? f.media : null, vision_tool: f.kind === "photos" ? f.vision_tool : null,
          settings: f.kind === "veille" ? f.settings : null
        }).then(function () {
          if (noSource) return null;
          return api("/collections/" + encodeURIComponent(f.name.trim().toLowerCase()) + "/index", "POST",
            { limit: f.limit === "" ? null : Number(f.limit) });
        });
      }
      req.then(function () {
        props.onDone(edit ? T("Collection mise à jour.") : f.kind === "veille" ? T("Collection de veille créée.")
          : f.kind === "records" ? T("Collection de fiches créée.") : T("Collection créée, indexation lancée."));
      })
        .catch(function (e) { props.onError(errText(e)); })
        .then(function () { setBusy(false); });
    }

    return h(Card, null,
      h(CardHeader, null, h(CardTitle, null, edit ? T("Modifier « {0} »", f.name) : T("Nouvelle collection"))),
      h(CardContent, { className: "flex flex-col gap-4" },
        h("div", { className: "grid gap-4 md:grid-cols-3" },
          h(Field, { label: T("Nom"), hint: T("minuscules, chiffres, - ou _"), help: HELP.name },
            h("input", { className: inputCls, value: f.name, disabled: edit, onChange: upd("name"),
              placeholder: ({ photos: "photos-vacances", files: "documents", veille: "veille-techno",
                records: "lectures" })[f.kind] || "ma-collection" })),
          h(Field, { label: T("Type"), help: HELP.kind },
            h("select", { className: inputCls, value: f.kind, disabled: edit, onChange: setKind },
              h("option", { value: "photos" }, T("Photos décrites par le modèle de vision")),
              h("option", { value: "files" }, T("Fichiers (PDF, DOCX, Markdown, texte)")),
              h("option", { value: "veille" }, T("Veille (sources web enregistrées par l'agent)")),
              h("option", { value: "records" }, T("Fiches remplies par l'agent (contacts, lectures, recettes…)")))),
          h(Field, { label: T("Visibilité"), help: HELP.private },
            h("label", { className: "flex items-center gap-2 py-2 text-sm" },
              h("input", { type: "checkbox", checked: f.private, onChange: upd("private") }),
              T("Privée (admins et agents autorisés)")))),
        h(Field, { label: T("Description"), hint: T("dit à l'agent quand chercher ici"), help: HELP.description },
          h("input", { className: inputCls, value: f.description, onChange: upd("description"),
            placeholder: ({
              photos: T("Photos de vacances : lieux, personnes, activités"),
              files: T("Documents administratifs : factures, contrats, notices"),
              veille: T("Veille technologique : articles et annonces sur l'IA"),
              records: T("Livres lus : titre, auteur, avis") })[f.kind] || "" })),
        f.kind === "veille" ? h(React.Fragment, null,
          h("div", { className: "text-xs text-muted-foreground" },
            T("Pas de dossier : l'agent (souvent une tâche cron) y enregistre ses sources avec whoosh_veille_add.")),
          h(VeilleSettings, { settings: f.settings, onChange: upd("settings") }),
          h(VeilleSchema, { fields: props.veilleFields })) : null,
        f.kind === "records" ? h("div", { className: "text-xs text-muted-foreground" },
          T("Pas de dossier : l'agent y dépose des fiches avec whoosh_collection_add, selon les champs ci-dessous.")) : null,
        !noSource ? h(Field, { label: T("Dossiers"), help: HELP.paths },
          h("div", { className: "flex flex-wrap items-center gap-2" },
            f.paths.map(function (p) {
              return h("span", { key: p, className: "flex items-center gap-1 rounded bg-muted px-2 py-1 font-mono text-xs" },
                p, h("button", { type: "button", className: "ml-1", onClick: function () { removePath(p); } }, "✕"));
            }),
            h(Btn, { help: HELP.browse_open, onClick: function () { setBrowsing(!browsing); } },
              browsing ? T("Fermer le navigateur") : T("Parcourir le serveur…")))) : null,
        browsing ? h(FolderBrowser, { start: f.paths[f.paths.length - 1] || "", onPick: addPath,
          onClose: function () { setBrowsing(false); } }) : null,
        !noSource ? h(Field, { label: T("Extensions (facultatif)"), help: HELP.extensions,
          hint: f.kind === "photos" ? (f.media === "videos" ? T("défaut : gif mp4 webm mov mkv m4v")
            : T("défaut : jpg jpeg png webp gif bmp tif tiff heic")) : T("ex. .pdf .docx .md") },
          h("input", { className: inputCls, value: f.extensions, onChange: upd("extensions") })) : null,
        !edit ? h(TemplatePicker, {
          kind: f.kind, value: f.template, templates: props.templates,
          onPick: function (t) {
            var patch = { template: t.id, rows: toRows(t.schema && t.schema.fields), json: null, touched: true };
            if (t.prompt && !f.prompt) patch.prompt = t.prompt;
            set(Object.assign({}, f, patch));
          },
          onDelete: function (t) {
            if (!env.confirm(T("Supprimer le modèle « {0} » ? Les collections déjà créées ne changent pas.", t.title))) return;
            api("/templates/" + encodeURIComponent(t.id), "DELETE")
              .then(function () {
                set(Object.assign({}, f, { template: "builtin:default-" + f.kind }));
                props.onMessage(T("Modèle supprimé."));
              })
              .catch(function (e) { props.onError(errText(e)); });
          }
        }) : null,
        h(SchemaEditor, {
          kind: f.kind, rows: f.rows, json: f.json, locked: f.lockedNames,
          baseFields: (kindInfo(props.types, f.kind) || {}).base_fields,
          defaults: function () { return defaultRows(props.types, f.kind); },
          onChange: function (patch) { set(Object.assign({}, f, patch, { touched: true })); },
          hint: edit ? (f.kind === "photos"
            ? T("Les champs existants gardent leur nom et leur type. Modifier les champs relance la description des photos au prochain passage.")
            : f.kind === "files" ? T("Les champs existants gardent leur nom et leur type. Les métadonnées sont relues au prochain « Indexer ».")
              : T("Les champs existants gardent leur nom et leur type ; un champ ajouté s'applique aux prochains enregistrements."))
            : T("Ajouter un champ est possible ensuite ; changer le type d'un champ existant ne l'est pas.")
        }),
        h(SaveTemplate, { canShare: props.templatesShared, onSave: function (title, desc, scope) {
          var rows = f.rows;
          if (f.json !== null && f.json !== undefined) {
            try { rows = rowsFromJson(JSON.parse(f.json)); } catch (e) {
              props.onError(T("Champs : JSON invalide ({0})", e.message)); return Promise.resolve(false);
            }
          }
          return api("/templates", "POST", { title: title, description: desc, kind: f.kind, schema: fromRows(rows),
            prompt: f.kind === "photos" ? f.prompt : "", scope: scope })
            .then(function (t) {
              set(Object.assign({}, f, { template: t.id }));
              props.onMessage(t.scope === "shared"
                ? T("Modèle « {0} » enregistré : il est proposé à tous les agents qui partagent les modèles.", t.title)
                : T("Modèle « {0} » enregistré : il est proposé pour les prochaines collections de cet agent.", t.title));
              return true;
            })
            .catch(function (e) { props.onError(errText(e)); return false; });
        } }),
        f.kind === "photos" ? h(React.Fragment, null,
          h("div", { className: "grid gap-4 md:grid-cols-2" },
            h(Field, { label: T("Fichiers à décrire"), help: HELP.media },
              h("select", { className: inputCls, value: f.media || "images", onChange: upd("media") },
                h("option", { value: "images" }, T("Images (photos)")),
                h("option", { value: "videos" }, T("Vidéos et GIF animés")))),
            h(CollectionToolField, { value: f.vision_tool || "", media: f.media,
              onChange: function (val) { set(Object.assign({}, f, { vision_tool: val })); } })),
          h(Field, { label: T("Consigne pour le modèle de vision (facultatif)"), help: HELP.prompt,
            hint: T("Contexte ou style attendu. {champs} est remplacé par la liste des champs. Changer la consigne relance les descriptions.") },
            h("textarea", { className: inputCls, rows: 4, value: f.prompt, onChange: upd("prompt"),
              placeholder: T("Photos de famille prises en extérieur. Décris en français, de façon neutre et factuelle.") })),
          h("div", { className: "grid gap-4 md:grid-cols-2" },
            h(Field, { label: T("Utilisation de la consigne"), help: HELP.prompt_mode },
              h("select", { className: inputCls, value: f.prompt_mode, onChange: upd("prompt_mode") },
                h("option", { value: "complete" }, T("Ajoutée avant les consignes des champs (modèle qui répond en JSON)")),
                h("option", { value: "replace" }, T("Envoyée seule (petit modèle type moondream, texte libre)")))),
            !edit ? h(Field, { label: T("Images à décrire au premier passage"), hint: T("vide : réglage photos_batch_size"), help: HELP.limit },
              h("input", { className: inputCls, type: "number", min: 0, value: f.limit, onChange: upd("limit") })) : null))
          : null,
        h(Field, { label: T("Synonymes (facultatif)"), help: HELP.synonyms,
          hint: T("une ligne par mot : mot: synonyme1, synonyme2") },
          h("textarea", { className: inputCls, rows: 3, value: f.synonyms, onChange: upd("synonyms"),
            placeholder: T("facture: note, reçu\ncheveux foncés: noirs, bruns") })),
        f.kind === "photos" ? h("label", { className: "flex items-center gap-2 text-sm" },
          h("input", { type: "checkbox", checked: f.query_bridge === "fr-en",
            onChange: function (e) { set(Object.assign({}, f, { query_bridge: e.target.checked ? "fr-en" : "" })); } }),
          T("Chercher aussi en anglais (légendes en anglais, recherche en français)"), h(Help, { text: HELP.query_bridge })) : null,
        h("div", { className: "flex justify-end gap-2" },
          edit ? h(Btn, { help: T("Abandonner les modifications."), onClick: props.onCancel }, T("Annuler")) : null,
          h(Btn, { help: edit ? HELP.save : HELP.create, disabled: busy, onClick: submit },
            busy ? "…" : edit ? T("Enregistrer") : noSource ? T("Créer") : T("Créer et indexer")))));
  }

  // -- avancement des indexations -------------------------------------------

  function duration(sec) {
    sec = Math.max(0, Math.round(sec));
    if (sec < 60) return T("{0} s", sec);
    if (sec < 3600) return T("{0} min {1} s", Math.floor(sec / 60), sec % 60);
    return T("{0} h {1} min", Math.floor(sec / 3600), Math.floor((sec % 3600) / 60));
  }

  function resultText(job) {
    var r = job.result || {};
    var parts = [];
    ["indexed", "described", "cached", "pending", "removed", "errors"].forEach(function (k) {
      if (r[k]) parts.push(T(({ indexed: "{0} indexé(s)", described: "{0} décrite(s)", cached: "{0} en cache",
        pending: "{0} en attente", removed: "{0} retiré(s)", errors: "{0} erreur(s)" })[k], r[k]));
    });
    return parts.length ? parts.join(", ") : T("rien à faire");
  }

  function ProgressRow(props) {
    var j = props.job;
    var now = Date.now() / 1000;
    var total = j.total || 0, done = Math.min(j.done || 0, total || j.done || 0);
    var pct = total ? Math.round((done / total) * 100) : (j.state === "done" ? 100 : 0);
    var elapsed = (j.updated_at || now) - (j.started_at || now);
    var eta = j.state === "running" && done > 0 && total > done ? (elapsed / done) * (total - done) : null;
    var color = j.state === "error" || j.state === "stale" ? "bg-destructive"
      : j.state === "done" ? "bg-emerald-500" : "bg-primary";
    var status = j.state === "running" ? done + " / " + total + " " + T(j.unit || "") +
        (eta !== null ? " · " + T("reste ≈ {0}", duration(eta)) : "") +
        (j.current ? " · " + j.current : "")
      : j.state === "done" ? T("terminé il y a {0}", duration(now - (j.updated_at || now))) + " · " + resultText(j) +
        " · " + T("durée {0}", duration(elapsed))
      : j.state === "stale" ? T("interrompu (plus de nouvelles depuis {0}) à {1} / {2}",
        duration(now - (j.updated_at || now)), done, total)
      : T("erreur : {0}", j.error || T("inconnue"));
    return h("div", { className: "flex flex-col gap-1", title: HELP.progress_row },
      h("div", { className: "flex items-center justify-between gap-2 text-sm" },
        h("span", { className: "font-medium" }, j.job === "skills" ? T("Index des skills")
          : j.job.indexOf("collection-") === 0 ? T("Collection {0}", j.job.slice("collection-".length))
          : T(j.label || j.job)),
        h("span", { className: "text-xs text-muted-foreground" }, j.state === "running" ? pct + " %" : "")),
      h("div", {
        className: "h-2 w-full overflow-hidden rounded-full bg-muted", role: "progressbar",
        "aria-valuemin": 0, "aria-valuemax": total || 100, "aria-valuenow": total ? done : pct,
        "aria-label": j.label || j.job
      }, h("div", {
        className: color + " h-full transition-all duration-500" + (j.state === "running" && !total ? " animate-pulse w-1/3" : ""),
        style: total || j.state !== "running" ? { width: pct + "%" } : undefined
      })),
      h("div", { className: "truncate text-xs text-muted-foreground" }, status));
  }

  // État des index (/status), relu régulièrement (plus souvent pendant un passage).
  function useStatus() {
    var lang = useLang();
    var _s = useState(null), data = _s[0], setData = _s[1];
    var _e = useState(""), error = _e[0], setError = _e[1];
    var load = useCallback(function () {
      return api("/status").then(function (d) { setData(d); setError(""); })
        .catch(function (e) { setError(errText(e)); });
    }, [lang]);
    var active = data && data.jobs.some(function (j) { return j.state === "running"; });
    useEffect(function () {
      load();
      var t = setInterval(load, active ? env.pollActive : env.pollIdle);
      return function () { clearInterval(t); };
    }, [load, active]);
    useEffect(function () { return env.onProgress(load); }, [load]);
    return { data: data, error: error, load: load };
  }

  function IndexingPanel() {
    var st = useStatus(), data = st.data, error = st.error, load = st.load;
    var recent = data ? data.jobs.filter(function (j) {
      return j.state !== "done" || Date.now() / 1000 - (j.updated_at || 0) < 86400;
    }) : [];
    function count(v) { return v === null || v === undefined ? "—" : String(v); }
    var _k = useState(""), skillsMsg = _k[0], setSkillsMsg = _k[1];
    function indexSkills(full) {
      setSkillsMsg("");
      api("/skills/index", "POST", { full: !!full })
        .then(function (r) { setSkillsMsg(r.running ? T("Un passage est déjà en cours.") : ""); load(); })
        .catch(function (e) { setSkillsMsg(errText(e)); });
    }
    return h(Card, null,
      h(CardHeader, null, h("div", { className: "flex flex-wrap items-center justify-between gap-2" },
        h(CardTitle, { className: "flex items-center" }, T("Indexations"), h(Help, { text: HELP.indexing })),
        h("div", { className: "flex flex-wrap items-center gap-2" },
          h(Btn, { help: HELP.skills_update, onClick: function () { indexSkills(false); } }, T("Mettre à jour les skills")),
          h(Btn, { help: HELP.skills_rebuild, onClick: function () { indexSkills(true); } }, T("Reconstruire")))),
        skillsMsg ? h("div", { className: "text-xs text-muted-foreground" }, skillsMsg) : null),
      h(CardContent, { className: "flex flex-col gap-4" },
        error ? h("div", { className: "text-sm text-destructive" }, error) : null,
        // whoosh-ng absent de l'environnement de Hermes : message du serveur (déjà traduit).
        data && data.versions ? h("div", { className: "flex flex-wrap items-center gap-2 text-xs text-muted-foreground" },
          h("span", null, "whoosh-memory v" + (data.versions.plugin || "?")),
          data.versions.whoosh_ng ? h("span", null, "· whoosh-ng " + data.versions.whoosh_ng) : null,
          data.versions.restart_needed ? h("span", { className: "font-medium text-destructive", role: "alert" },
            T("· v{0} installée : redémarre Hermes pour l'utiliser", data.versions.installed)) : null) : null,
        data && data.vectors && data.vectors.enabled ? h("div", { className: "text-xs " +
          (data.vectors.error ? "text-destructive" : "text-muted-foreground"), title: HELP.vectors },
          data.vectors.error ? T("Recherche par le sens indisponible : {0}", data.vectors.error)
            : data.vectors.ready ? T("Recherche par le sens active ({0}, {1} souvenirs)", data.vectors.model, count(data.vectors.done))
              : T("Recherche par le sens : calcul des vecteurs {0} / {1} ; recherche par mots en attendant", count(data.vectors.done), count(data.vectors.total))) : null,
        data && data.facts && data.facts.enabled ? h("div", { className: "text-xs text-muted-foreground", title: HELP.facts },
          T("Faits tirés des conversations : {0} actuels, {1} remplacés, {2} retirés ({3} conversations lues)",
            count(data.facts.active || 0), count(data.facts.superseded || 0), count(data.facts.retracted || 0), count(data.facts.sessions || 0)) +
            (data.facts.to_review ? " · " + T("{0} à revoir", data.facts.to_review) : "") +
            (data.facts.summaries ? " · " + T("{0} résumé(s)", data.facts.summaries) : "") +
            (data.facts.entities != null ? " · " + T("{0} entité(s), {1} relation(s)", data.facts.entities, data.facts.relations || 0) : "") +
            (data.facts.last_consolidation ? " · " + T("consolidé le {0}", new Date(data.facts.last_consolidation * 1000).toLocaleString()) : "")) : null,
        data && data.dependencies && data.dependencies.ok === false
          ? h("div", { className: "rounded-md border border-destructive p-3 text-sm text-destructive", role: "alert" },
            h("div", { className: "font-medium" }, T("Dépendance manquante : whoosh-ng")),
            h("div", null, data.dependencies.message))
          : null,
        data ? h("div", { className: "grid grid-cols-3 gap-2 text-center" },
          [[T("Mémoire"), data.indexes.memory, HELP.idx_memory], [T("Skills"), data.indexes.skills, HELP.idx_skills],
            [T("Veille"), data.indexes.veille, HELP.idx_veille]].map(function (x) {
            return h("div", { key: x[0], className: "rounded-md border border-border p-2", title: x[2] },
              h("div", { className: "text-lg font-semibold" }, count(x[1])),
              h("div", { className: "text-xs text-muted-foreground" }, T("{0} (documents)", x[0])));
          })) : h("div", { className: "text-sm" }, T("Chargement…")),
        data && data.memory ? h(MemoryDetail, { detail: data.memory, onChange: load }) : null,
        data ? h(RecallTest, null) : null,
        data ? h(MemoryExplorer, null) : null,
        data ? h(MemoryGraph, null) : null,
        data ? h(SessionsPanel, null) : null,
        data ? h(AccessLogPanel, null) : null,
        data ? h(WorkNotesPanel, null) : null,
        data && data.facts && data.facts.enabled ? h(ConsolidationPanel, null) : null,
        recent.length ? recent.map(function (j) { return h(ProgressRow, { key: j.job, job: j }); })
          : data ? h("div", { className: "text-xs text-muted-foreground" }, T("Aucune indexation récente.")) : null,
        data && data.codemode ? h(CodemodeLine, { status: data.codemode, onChange: load }) : null));
  }

  function fmtBytes(n) {
    if (n === null || n === undefined) return "—";
    if (n < 1024) return T("{0} o", n);
    if (n < 1024 * 1024) return T("{0} Ko", (n / 1024).toFixed(1));
    if (n < 1024 * 1024 * 1024) return T("{0} Mo", (n / 1024 / 1024).toFixed(1));
    return T("{0} Go", (n / 1024 / 1024 / 1024).toFixed(2));
  }

  // Notes envoyées pendant le travail des agents (façon Hindsight Thoughts).
  function WorkNotesPanel() {
    var _d = useState(null), data = _d[0], setData = _d[1];
    useEffect(function () { api("/notes?limit=50").then(setData).catch(function () {}); }, []);
    if (!data || (!data.enabled && !data.notes.length)) return null;
    var v = data.verdicts || {};
    function label(k) {
      return T(({ used: "utilisée", known: "déjà connue", clear: "rien à changer", outdated: "périmée",
        none: "sans réponse" })[k] || k);
    }
    return h("div", { className: "flex flex-col gap-2 rounded-md border border-border p-3" },
      h("div", { className: "flex items-center text-sm font-medium" }, T("Notes en cours de travail"), h(Help, { text: HELP.work_notes })),
      h("div", { className: "text-xs text-muted-foreground" },
        (data.enabled ? T("Activées") : T("Désactivées")) + " · " +
        Object.keys(v).map(function (k) { return label(k) + " : " + v[k]; }).join(" · ")),
      data.notes.length ? h("table", { className: "w-full text-xs" },
        h("thead", null, h("tr", { className: "text-left text-muted-foreground" },
          [T("Date"), T("Session"), T("Source"), T("Note"), T("Verdict")].map(function (c) {
            return h("th", { key: c, className: "pr-2 font-normal" }, c);
          }))),
        h("tbody", null, data.notes.map(function (n) {
          return h("tr", { key: n.session + ":" + n.n, className: "align-top" },
            h("td", { className: "pr-2 whitespace-nowrap" }, new Date(n.at * 1000).toLocaleString()),
            h("td", { className: "pr-2" }, n.session + " #" + n.n),
            h("td", { className: "pr-2" }, n.source),
            h("td", { className: "pr-2" }, h("div", null, "« " + n.quote + " »"),
              h("div", { className: "font-mono text-muted-foreground" }, n.id)),
            h("td", null, label(n.verdict || "none")));
        }))) : h("div", { className: "text-xs text-muted-foreground" }, T("Aucune note pour l'instant.")));
  }

  // Rangement des faits : plan en attente (mode plan) et derniers passages, chacun annulable.
  function ConsolidationPanel() {
    var _d = useState(null), data = _d[0], setData = _d[1];
    var _m = useState(""), msg = _m[0], setMsg = _m[1];
    function load() { api("/memory/consolidation").then(setData).catch(function () {}); }
    useEffect(load, []);
    function act(path, body, done) {
      api(path, "POST", body || {}).then(function (r) { setMsg(done(r)); load(); })
        .catch(function (e) { setMsg(errText(e)); });
    }
    if (!data || (!data.plan.length && !data.batches.length && data.mode !== "plan")) return null;
    function opLine(op) {
      if (op.op === "supersede") return T("remplace « {0} » par « {1} »", op.old, op["new"]);
      if (op.op === "review") return T("signale à revoir : {0}", op.facts.join(" / "));
      return T("résumé de « {0} »", op.subject);
    }
    return h("div", { className: "flex flex-col gap-2 rounded-md border border-border p-3" },
      h("div", { className: "text-sm font-medium" }, T("Rangement des faits")),
      msg ? h("div", { className: "text-xs", role: "status" }, msg) : null,
      data.plan.length ? h("div", { className: "flex flex-col gap-1" },
        h("div", { className: "text-xs text-muted-foreground" },
          T("{0} rangement(s) proposé(s), rien n'est appliqué avant votre accord", data.plan.length)),
        h("ul", { className: "list-disc pl-4 text-xs" }, data.plan.map(function (op, i) {
          return h("li", { key: i }, opLine(op));
        })),
        h("div", { className: "flex gap-2" },
          h("button", { type: "button", className: "rounded-md border border-border px-2 py-1 text-xs",
            onClick: function () { act("/memory/consolidation/apply", {}, function (r) {
              return T("{0} appliqué(s), {1} ignoré(s)", r.applied, r.skipped); }); } }, T("Appliquer le plan")),
          h("button", { type: "button", className: "rounded-md border border-border px-2 py-1 text-xs",
            onClick: function () { act("/memory/consolidation/discard", {}, function () {
              return T("Plan écarté"); }); } }, T("Écarter le plan")))) : null,
      data.batches.length ? h("table", { className: "w-full text-xs" },
        h("tbody", null, data.batches.map(function (b) {
          var left = b.ops - b.undone;
          return h("tr", { key: b.batch, className: "align-top" },
            h("td", { className: "pr-2 whitespace-nowrap" }, new Date(b.ts * 1000).toLocaleString()),
            h("td", { className: "pr-2" }, T("{0} opération(s)", b.ops) + (b.undone ? " · " + T("{0} annulée(s)", b.undone) : "")),
            h("td", null, left > 0 ? h("button", { type: "button",
              className: "rounded-md border border-border px-2 py-1",
              onClick: function () { act("/memory/consolidation/undo", { batch: b.batch }, function (r) {
                return T("{0} annulée(s), {1} laissée(s) telle(s) quelle(s)", r.undone, r.skipped); }); } },
              T("Annuler")) : null));
        }))) : h("div", { className: "text-xs text-muted-foreground" }, T("Aucun rangement pour l'instant.")));
  }

  // Partage entre agents : une seule grille « quoi × à qui » (réglage shares).
  function SharingPanel(props) {
    var _d = useState(null), data = _d[0], setData = _d[1];
    var _m = useState(""), msg = _m[0], setMsg = _m[1];
    function load() { api("/sharing").then(setData).catch(function (e) { setMsg(errText(e)); }); }
    useEffect(load, [props.version]);
    function toggle(agent, item) {
      var shares = {};
      Object.keys(data.shares).forEach(function (a) { shares[a] = data.shares[a].slice(); });
      var list = shares[agent] || [];
      shares[agent] = list.indexOf(item) >= 0 ? list.filter(function (i) { return i !== item; }) : list.concat([item]);
      if (!shares[agent].length) delete shares[agent];
      api("/sharing", "PUT", { shares: shares }).then(function () { setMsg(""); load(); })
        .catch(function (e) { setMsg(errText(e)); });
    }
    if (!data) return msg ? h("div", { className: "text-xs text-destructive" }, msg) : null;
    var rows = data.collections.map(function (c) {
      return { item: "coll:" + c.name, label: c.name, locked: c.private,
        sub: c.private ? T("collection privée : jamais partagée") : T("collection") };
    }).concat([
      { item: "facts", label: T("Faits"), sub: T("faits tirés des conversations") },
      { item: "entities", label: T("Entités et relations"), sub: T("personnes, projets, lieux et leurs liens") }]);
    function has(agent, item) { return (data.shares[agent] || []).indexOf(item) >= 0; }
    return h(Card, null,
      h(CardHeader, null, h("div", { className: "flex items-center" },
        h(CardTitle, null, T("Ce que {0} partage, et avec qui", data.profile)), h(Help, { text: HELP.sharing }))),
      h(CardContent, { className: "flex flex-col gap-3 text-sm" },
        msg ? h("div", { className: "text-xs text-destructive" }, msg) : null,
        h("div", { className: "text-xs text-muted-foreground" }, T("Le seul endroit où se règle le partage. Lecture seule pour les autres agents ; faits et entités filtrés par leurs propres règles de visibilité (conversation, auteur).")),
        data.profiles.length ? h("div", { className: "overflow-x-auto" }, h("table", { className: "w-full text-sm" },
          h("thead", null, h("tr", { className: "text-left text-xs text-muted-foreground" },
            h("th", { className: "py-1 pr-2 font-medium" }, T("Contenu")),
            data.profiles.map(function (a) { return h("th", { key: a, className: "py-1 px-2 text-center font-medium" }, a); }))),
          h("tbody", null, rows.map(function (r) {
            return h("tr", { key: r.item, className: "border-t border-border" },
              h("td", { className: "py-2 pr-2" }, h("div", { className: "font-medium" }, r.label),
                h("div", { className: "text-xs text-muted-foreground" }, r.sub)),
              data.profiles.map(function (a) {
                return h("td", { key: a, className: "py-2 px-2 text-center" },
                  h("input", { type: "checkbox", checked: !r.locked && has(a, r.item), disabled: !!r.locked,
                    "aria-label": T("{0} avec {1}", r.label, a), onChange: function () { toggle(a, r.item); } }));
              }));
          }))))
          : h("div", { className: "text-xs text-muted-foreground" }, T("Aucun autre agent (profil Hermes).")),
        h("div", { className: "flex flex-col gap-1 border-t border-border pt-3" },
          h("div", { className: "font-medium" }, T("Partagé avec {0}", data.profile)),
          data.incoming.length ? data.incoming.map(function (s) {
            return h("div", { key: s.agent, className: "text-xs" },
              h("strong", null, s.agent), " : " + s.collections.map(function (n) { return s.agent + "/" + n; })
                .concat(s.facts ? [T("faits")] : []).concat(s.entities ? [T("entités")] : []).join(", "));
          }) : h("div", { className: "text-xs text-muted-foreground" }, T("Rien pour l'instant.")))));
  }

  // Vue par conversation : échanges, rappels et outils, notes, actions, faits, médias.
  function SessionsPanel() {
    var _l = useState(null), list = _l[0], setList = _l[1];
    var _q = useState(""), q = _q[0], setQ = _q[1];
    var _s = useState(null), detail = _s[0], setDetail = _s[1];
    var _e = useState(""), err = _e[0], setErr = _e[1];
    function load() { api("/memory/sessions?q=" + encodeURIComponent(q)).then(function (r) { setList(r.sessions); }).catch(function (e) { setErr(errText(e)); }); }
    useEffect(load, []);
    function open(sid) { api("/memory/session?id=" + encodeURIComponent(sid)).then(setDetail).catch(function (e) { setErr(errText(e)); }); }
    function when(ts) { return ts ? new Date(ts * 1000).toLocaleString() : ""; }
    if (!list || !list.length) return null;
    var events = [];
    if (detail) {
      detail.turns.forEach(function (t) { events.push({ at: t.created_at, kind: T("échange"), text: t.text, who: t.author }); });
      detail.actions.forEach(function (a) { events.push({ at: a.created_at, kind: a.title.indexOf("Échec") === 0 ? T("échec d'outil") : T("actions"), text: a.text }); });
      detail.media.forEach(function (m) { events.push({ at: m.created_at, kind: T("média reçu"), text: m.text }); });
      detail.others.forEach(function (o) { events.push({ at: o.created_at, kind: o.type, text: o.title + " — " + o.text }); });
      detail.accesses.forEach(function (a) { events.push({ at: a.at, kind: a.action === "recall" ? T("rappel automatique") : a.action, text: (a.query || "") + (a.count != null ? " → " + T("{0} résultat(s)", a.count) : "") }); });
      detail.notes.forEach(function (n) { events.push({ at: n.at, kind: n.type === "verdict" ? T("verdict de note") : T("note envoyée"), text: n.type === "verdict" ? "#" + n.n + " : " + n.verdict : "#" + n.n + " " + (n.quote || n.id) }); });
      events.sort(function (a, b) { return (a.at || 0) - (b.at || 0); });
    }
    return h("div", { className: "flex flex-col gap-2 rounded-md border border-border p-3" },
      h("div", { className: "flex items-center text-sm font-medium" }, T("Conversations"), h(Help, { text: HELP.sessions })),
      err ? h("div", { className: "text-xs text-destructive" }, err) : null,
      h("div", { className: "flex gap-2" },
        h("input", { className: inputCls, style: { maxWidth: "16rem" }, value: q, placeholder: T("mots à chercher"), onChange: function (e) { setQ(e.target.value); }, onKeyDown: function (e) { if (e.key === "Enter") load(); } }),
        h(Btn, { onClick: load }, T("Chercher"))),
      h("div", { className: "flex flex-wrap gap-3" },
        h("div", { className: "flex flex-col gap-1 text-xs", style: { flex: "0 1 280px", maxHeight: 420, overflowY: "auto" } },
          list.map(function (s) {
            return h("button", { key: s.session_id, className: "text-left rounded border border-border p-2" + (detail && detail.session_id === s.session_id ? " bg-muted" : ""), onClick: function () { open(s.session_id); } },
              h("div", { className: "font-medium" }, (s.chat || s.platform || s.session_id) + " · " + when(s.last)),
              h("div", { className: "text-muted-foreground" }, T("{0} échange(s)", s.turns) +
                (s.failures ? " · " + T("{0} échec(s)", s.failures) : "") + (s.media ? " · " + T("{0} média(s)", s.media) : "") +
                (s.authors.length ? " · " + s.authors.join(", ") : "")));
          })),
        detail ? h("div", { className: "flex flex-col gap-1 text-xs", style: { flex: "1 1 420px", maxHeight: 420, overflowY: "auto" } },
          detail.facts.length ? h("div", { className: "rounded bg-muted p-2" }, h("div", { className: "font-medium" }, T("Faits tirés de cette conversation")),
            detail.facts.map(function (f) { return h("div", { key: f.id }, "• " + f.text); })) : null,
          events.map(function (ev, i) {
            return h("div", { key: i, className: "border-b border-border py-1" },
              h("span", { className: "text-muted-foreground" }, when(ev.at) + " · " + ev.kind + (ev.who ? " · " + ev.who : "") + " — "),
              String(ev.text || "").slice(0, 400));
          })) : h("div", { className: "text-xs text-muted-foreground" }, T("Choisissez une conversation."))));
  }

  // Graphe de la mémoire, façon Obsidian : disposition par forces, zoom, survol, vue locale.
  var GRAPH_COLORS = { session: "#94a3b8", explicit: "#2563eb", fact: "#16a34a", summary: "#15803d",
    entity: "#9333ea", media: "#ea580c", delegation: "#0891b2", action: "#dc2626", memory: "#ca8a04",
    user: "#a16207", memory_archive: "#d6d3d1", user_archive: "#d6d3d1", note: "#64748b" };

  function graphTypeLabel(t) {
    var labels = { session: T("conversations"), explicit: T("notes"), fact: T("faits"), summary: T("résumés"),
      entity: T("entités"), media: T("médias reçus"), delegation: T("sous-agents"), action: T("échecs d'outils"),
      memory: "MEMORY.md", user: "USER.md", memory_archive: T("MEMORY.md (archives)"), user_archive: T("USER.md (archives)") };
    return labels[t] || t;
  }

  function layoutGraph(nodes, edges, W, H) {
    var n = nodes.length, pos = {};
    nodes.forEach(function (nd, i) {
      var a = i * 2.399963, r = Math.min(W, H) * 0.42 * Math.sqrt((i + 0.5) / Math.max(1, n));
      pos[nd.id] = { x: W / 2 + r * Math.cos(a), y: H / 2 + r * Math.sin(a), vx: 0, vy: 0 };
    });
    var k = Math.sqrt((W * H) / Math.max(1, n)) * 0.55, iters = n > 400 ? 120 : 220;
    for (var it = 0; it < iters; it++) {
      var t = 1 - it / iters;
      for (var i = 0; i < n; i++) {
        var pa = pos[nodes[i].id];
        for (var j = i + 1; j < n; j++) {
          var pb = pos[nodes[j].id], dx = pa.x - pb.x, dy = pa.y - pb.y, d2 = dx * dx + dy * dy + 0.01;
          if (d2 > 9 * k * k) continue;
          var f = (k * k) / d2;
          pa.vx += dx * f; pa.vy += dy * f; pb.vx -= dx * f; pb.vy -= dy * f;
        }
      }
      edges.forEach(function (e) {
        var p1 = pos[e.source], p2 = pos[e.target];
        if (!p1 || !p2) return;
        var dx = p2.x - p1.x, dy = p2.y - p1.y, d = Math.sqrt(dx * dx + dy * dy) + 0.01, f = d / k;
        p1.vx += dx * f * 0.5; p1.vy += dy * f * 0.5; p2.vx -= dx * f * 0.5; p2.vy -= dy * f * 0.5;
      });
      nodes.forEach(function (nd) {
        var p = pos[nd.id];
        p.vx += (W / 2 - p.x) * 0.02; p.vy += (H / 2 - p.y) * 0.02;
        var v = Math.sqrt(p.vx * p.vx + p.vy * p.vy) + 0.01, step = Math.min(v, 12 * t + 0.5);
        p.x += p.vx / v * step; p.y += p.vy / v * step; p.vx = 0; p.vy = 0;
      });
    }
    // Ramène le dessin dans le cadre (marges pour les libellés).
    var all = Object.keys(pos).map(function (id) { return pos[id]; });
    if (all.length) {
      var x0 = Math.min.apply(null, all.map(function (a) { return a.x; })), x1 = Math.max.apply(null, all.map(function (a) { return a.x; }));
      var y0 = Math.min.apply(null, all.map(function (a) { return a.y; })), y1 = Math.max.apply(null, all.map(function (a) { return a.y; }));
      var sc = Math.min((W - 120) / Math.max(1, x1 - x0), (H - 70) / Math.max(1, y1 - y0), 1.6);
      all.forEach(function (a) { a.x = W / 2 + (a.x - (x0 + x1) / 2) * sc; a.y = H / 2 + (a.y - (y0 + y1) / 2) * sc; });
    }
    return pos;
  }

  function MemoryGraph() {
    var _d = useState(null), data = _d[0], setData = _d[1];
    var _s = useState(null), sel = _s[0], setSel = _s[1];
    var _h = useState(null), hover = _h[0], setHover = _h[1];
    var _q = useState(""), q = _q[0], setQ = _q[1];
    var _f = useState({ focus: "", depth: 1 }), focus = _f[0], setFocus = _f[1];
    var _x = useState({}), hidden = _x[0], setHidden = _x[1];
    var _v = useState({ x: 0, y: 0, k: 1 }), view = _v[0], setView = _v[1];
    var _doc = useState(null), doc = _doc[0], setDoc = _doc[1];
    var _e = useState(""), err = _e[0], setErr = _e[1];
    var _g = useState(null), dragState = _g[0], setDrag = _g[1];
    var W = 900, H = 600;
    function load() {
      api("/memory/map?limit=300" + (focus.focus ? "&focus=" + encodeURIComponent(focus.focus) + "&depth=" + focus.depth : ""))
        .then(function (g) { setData(g); setErr(""); }).catch(function (e2) { setErr(errText(e2)); });
    }
    useEffect(load, [focus.focus, focus.depth]);
    var nodes = data ? data.nodes.filter(function (nd) { return !hidden[nd.type]; }) : [];
    var ids = {};
    nodes.forEach(function (nd) { ids[nd.id] = nd; });
    var edges = data ? data.edges.filter(function (e2) { return ids[e2.source] && ids[e2.target]; }) : [];
    var hiddenKey = Object.keys(hidden).filter(function (t) { return hidden[t]; }).join(",");
    var pos = React.useMemo(function () { return layoutGraph(nodes, edges, W, H); }, [data, hiddenKey]);
    if (!data || !data.total) return null;
    var neigh = {};
    edges.forEach(function (e2) {
      (neigh[e2.source] = neigh[e2.source] || []).push(e2.target);
      (neigh[e2.target] = neigh[e2.target] || []).push(e2.source);
    });
    var lit = hover || sel;
    var words = q.toLowerCase().split(/\s+/).filter(Boolean);
    function matches(nd) { return words.length > 0 && words.every(function (w) { return nd.label.toLowerCase().indexOf(w) >= 0; }); }
    function isNeighbour(a, b) { return (neigh[a] || []).indexOf(b) >= 0; }
    function pick(nd) {
      setSel(nd.id); setDoc(null);
      if (nd.type !== "session") api("/memory/doc?id=" + encodeURIComponent(nd.id)).then(setDoc).catch(function () { setDoc(null); });
    }
    function onWheel(ev) {
      var k = Math.max(0.3, Math.min(5, view.k * (ev.deltaY < 0 ? 1.15 : 1 / 1.15)));
      setView({ x: view.x, y: view.y, k: k });
    }
    function down(ev) { setDrag({ x: ev.clientX, y: ev.clientY, vx: view.x, vy: view.y }); }
    function move(ev) {
      if (!dragState) return;
      setView({ x: dragState.vx + (ev.clientX - dragState.x) / view.k, y: dragState.vy + (ev.clientY - dragState.y) / view.k, k: view.k });
    }
    function up() { setDrag(null); }
    function act(path, body, then) {
      api(path, "POST", body).then(function () { if (then) then(); load(); }).catch(function (e2) { setErr(errText(e2)); });
    }
    var selNode = sel ? ids[sel] : null;
    var types = Object.keys(data.types).sort();
    return h("div", { className: "flex flex-col gap-2 rounded-md border border-border p-3" },
      h("div", { className: "flex items-center text-sm font-medium" }, T("Graphe de la mémoire"), h(Help, { text: HELP.memory_graph })),
      err ? h("div", { className: "text-xs text-destructive" }, err) : null,
      h("div", { className: "flex flex-wrap items-center gap-3 text-xs" },
        types.map(function (t) {
          return h("label", { key: t, className: "flex items-center gap-1" },
            h("input", { type: "checkbox", checked: !hidden[t], onChange: function () { var n2 = Object.assign({}, hidden); n2[t] = !n2[t]; setHidden(n2); } }),
            h("span", { style: { display: "inline-block", width: 9, height: 9, borderRadius: 9, background: GRAPH_COLORS[t] || "#64748b" } }),
            graphTypeLabel(t) + " (" + data.types[t] + ")");
        })),
      h("div", { className: "flex flex-wrap items-center gap-2" },
        h("input", { className: inputCls, style: { maxWidth: "16rem" }, value: q, placeholder: T("mots à mettre en évidence"), onChange: function (ev) { setQ(ev.target.value); } }),
        focus.focus ? h(Btn, { onClick: function () { setFocus({ focus: "", depth: 1 }); } }, T("Tout le graphe")) : null,
        focus.focus ? h("select", { className: inputCls, style: { maxWidth: "8rem" }, value: focus.depth, onChange: function (ev) { setFocus({ focus: focus.focus, depth: +ev.target.value }); } },
          [1, 2, 3].map(function (d) { return h("option", { key: d, value: d }, T("{0} lien(s)", d)); })) : null,
        h(Btn, { onClick: function () { setView({ x: 0, y: 0, k: 1 }); } }, T("Recentrer")),
        h("span", { className: "text-xs text-muted-foreground" }, T("{0} nœuds affichés sur {1}", nodes.length, data.total))),
      h("div", { className: "flex flex-wrap gap-3" },
        h("svg", { viewBox: "0 0 " + W + " " + H, onWheel: onWheel, onMouseDown: down, onMouseMove: move, onMouseUp: up, onMouseLeave: up,
          style: { width: "100%", maxWidth: W + "px", height: "auto", flex: "1 1 600px", background: "#f8fafc", borderRadius: 8, cursor: dragState ? "grabbing" : "grab" } },
          h("g", { transform: "translate(" + (W / 2) + "," + (H / 2) + ") scale(" + view.k + ") translate(" + (view.x - W / 2) + "," + (view.y - H / 2) + ")" },
            edges.map(function (e2, i) {
              var a = pos[e2.source], b = pos[e2.target], on = lit && (e2.source === lit || e2.target === lit);
              return h("line", { key: i, x1: a.x, y1: a.y, x2: b.x, y2: b.y, stroke: on ? "#334155" : "#cbd5e1",
                strokeOpacity: lit && !on ? 0.25 : 0.8, strokeWidth: (on ? 1.6 : 0.7) / view.k });
            }),
            nodes.map(function (nd) {
              var p = pos[nd.id], r = 3 + Math.min(9, Math.sqrt(nd.degree || 0) * 1.6);
              var dim = (lit && lit !== nd.id && !isNeighbour(lit, nd.id)) || (words.length > 0 && !matches(nd));
              var label = nodes.length <= 40 || view.k > 1.4 || nd.id === lit || (lit && isNeighbour(lit, nd.id)) || matches(nd) || (nd.degree || 0) >= 6;
              return h("g", { key: nd.id, style: { cursor: "pointer" }, opacity: dim ? 0.18 : 1,
                  onMouseEnter: function () { setHover(nd.id); }, onMouseLeave: function () { setHover(null); },
                  onMouseDown: function (ev) { ev.stopPropagation(); },
                  onClick: function (ev) { ev.stopPropagation(); pick(nd); } },
                h("circle", { cx: p.x, cy: p.y, r: r / Math.sqrt(view.k), fill: GRAPH_COLORS[nd.type] || "#64748b",
                  stroke: nd.pinned ? "#111827" : "none", strokeWidth: 1.5 / view.k }),
                label ? h("text", { x: p.x, y: p.y - r - 3, fontSize: 10 / view.k, textAnchor: "middle", fill: "#1f2937" }, nd.label.slice(0, 40)) : null);
            }))),
        selNode ? h("div", { className: "flex flex-col gap-2 text-xs", style: { flex: "0 1 260px", minWidth: 220 } },
          h("div", { className: "font-medium" }, selNode.label),
          h("div", { className: "text-muted-foreground" }, graphTypeLabel(selNode.type) +
            (selNode.created_at ? " · " + new Date(selNode.created_at * 1000).toLocaleString() : "")),
          doc ? h("pre", { className: "max-h-48 overflow-auto whitespace-pre-wrap rounded bg-muted p-2" }, doc.content || "") : null,
          h("div", { className: "font-medium" }, T("Liens ({0})", (neigh[sel] || []).length)),
          (neigh[sel] || []).slice(0, 30).map(function (o) {
            var other = ids[o];
            return h("button", { key: o, className: "text-left underline", onClick: function () { pick(other); } },
              graphTypeLabel(other.type) + " · " + other.label.slice(0, 60));
          }),
          h("div", { className: "flex flex-wrap gap-2" },
            h(Btn, { onClick: function () { setFocus({ focus: sel, depth: focus.depth || 1 }); } }, T("Vue locale")),
            selNode.type !== "session" ? h(Btn, { onClick: function () { act("/memory/pin", { id: sel, pinned: !selNode.pinned }); } },
              selNode.pinned ? T("Désépingler") : T("Épingler")) : null,
            selNode.type !== "session" ? h(Btn, { onClick: function () {
              if (window.confirm(T("Oublier ce souvenir ?"))) act("/memory/forget", { id: sel }, function () { setSel(null); });
            } }, T("Oublier")) : null)) : null));
  }

  // Journal des accès à la mémoire (étape 6).
  function AccessLogPanel() {
    var _d = useState(null), data = _d[0], setData = _d[1];
    var _f = useState({ agent: "", action: "", direction: "", q: "" }), f = _f[0], setF = _f[1];
    var _o = useState(0), offset = _o[0], setOffset = _o[1];
    var _e = useState(""), err = _e[0], setErr = _e[1];
    var PAGE = 50;
    function load(off) {
      var o = off === undefined ? offset : off;
      setOffset(o);
      api("/access-log?limit=" + PAGE + "&offset=" + o + "&agent=" + encodeURIComponent(f.agent) +
        "&action=" + encodeURIComponent(f.action) + "&direction=" + encodeURIComponent(f.direction) +
        "&q=" + encodeURIComponent(f.q)).then(setData).catch(function (e) { setErr(errText(e)); });
    }
    useEffect(function () { load(0); }, [f.agent, f.action, f.direction]);
    function set(k) { return function (e) { var n = Object.assign({}, f); n[k] = e.target.value; setF(n); }; }
    return h("div", { className: "flex flex-col gap-2 rounded-md border border-border p-3" },
      h("div", { className: "flex items-center text-sm font-medium" }, T("Journal des accès"), h(Help, { text: HELP.access_log })),
      err ? h("div", { className: "text-xs text-destructive" }, err) : null,
      h("div", { className: "flex flex-wrap items-center gap-2" },
        h("select", { className: inputCls, style: { maxWidth: "10rem" }, value: f.agent, onChange: set("agent") },
          h("option", { value: "" }, T("tous les agents")),
          (data ? data.agents : []).map(function (a) { return h("option", { key: a, value: a }, a); })),
        h("select", { className: inputCls, style: { maxWidth: "14rem" }, value: f.action, onChange: set("action") },
          h("option", { value: "" }, T("toutes les actions")),
          (data ? data.actions : []).map(function (a) { return h("option", { key: a, value: a }, a === "recall" ? T("rappel automatique") : a); })),
        h("select", { className: inputCls, style: { maxWidth: "12rem" }, value: f.direction, onChange: set("direction") },
          h("option", { value: "" }, T("tous les accès")),
          h("option", { value: "local" }, T("cet agent")),
          h("option", { value: "in" }, T("autres agents (partage)"))),
        h("input", { className: inputCls, style: { maxWidth: "14rem" }, value: f.q, placeholder: T("mots à chercher"),
          onChange: set("q"), onKeyDown: function (e) { if (e.key === "Enter") load(0); } }),
        h(Btn, { onClick: function () { load(0); } }, T("Actualiser"))),
      data ? h("div", { className: "text-xs text-muted-foreground" }, T("{0} accès", data.total)) : null,
      data && data.entries.length ? h("div", { style: { overflowX: "auto" } }, h("table", { className: "w-full text-xs" },
        h("thead", null, h("tr", { className: "text-left text-muted-foreground" },
          [T("Date"), T("Agent"), T("Action"), T("Cible"), T("Requête"), T("Résultats"), T("Qui")].map(function (c) {
            return h("th", { key: c, className: "pr-2 font-normal" }, c);
          }))),
        h("tbody", null, data.entries.map(function (r, i) {
          return h("tr", { key: offset + i, className: "align-top" },
            h("td", { className: "pr-2 whitespace-nowrap" }, new Date(r.at * 1000).toLocaleString()),
            h("td", { className: "pr-2" }, (r.direction === "in" ? "↘ " : "") + (r.agent || "—")),
            h("td", { className: "pr-2" }, r.action === "recall" ? T("rappel automatique") : r.action),
            h("td", { className: "pr-2" }, r.target || T("mémoire")),
            h("td", { className: "pr-2", style: { wordBreak: "break-word" } }, r.query || ""),
            h("td", { className: "pr-2" }, r.error ? T("erreur") : r.count == null ? "—" : String(r.count)),
            h("td", null, [r.user, r.chat, r.platform].filter(Boolean).join(" · ")));
        })))) : data ? h("div", { className: "text-xs text-muted-foreground" }, T("Aucun accès enregistré.")) : null,
      data && data.total > PAGE ? h("div", { className: "flex items-center gap-2 text-xs" },
        h(Btn, { disabled: offset <= 0, onClick: function () { load(Math.max(0, offset - PAGE)); } }, "‹"),
        h("span", null, T("{0}–{1} sur {2}", offset + 1, Math.min(offset + PAGE, data.total), data.total)),
        h(Btn, { disabled: offset + PAGE >= data.total, onClick: function () { load(offset + PAGE); } }, "›")) : null);
  }

  // Explorateur de la mémoire (étape 3) : parcourir, épingler, oublier, exporter, importer.
  function MemoryExplorer() {
    var _q = useState(""), q = _q[0], setQ = _q[1];
    var _t = useState(""), type = _t[0], setType = _t[1];
    var _o = useState(0), offset = _o[0], setOffset = _o[1];
    var _d = useState(null), data = _d[0], setData = _d[1];
    var _m = useState(""), msg = _m[0], setMsg = _m[1];
    var _b = useState(false), busy = _b[0], setBusy = _b[1];
    var PAGE = 25;
    function load(off) {
      var o = off === undefined ? offset : off;
      setOffset(o);
      api("/memory/docs?q=" + encodeURIComponent(q) + "&type=" + encodeURIComponent(type) +
        "&offset=" + o + "&limit=" + PAGE).then(setData).catch(function (e) { setMsg(errText(e)); });
    }
    useEffect(function () { load(0); }, [type]);
    function pin(d) {
      api("/memory/pin", "POST", { id: d.id, pinned: !d.pinned }).then(function () { load(); })
        .catch(function (e) { setMsg(errText(e)); });
    }
    function forget(d) {
      if (!window.confirm(T("Oublier ce souvenir ? Les faits qui n'ont que lui pour source seront retirés aussi."))) return;
      api("/memory/forget", "POST", { id: d.id }).then(function (r) {
        setMsg(T("Oublié : {0} document(s), {1} fait(s) retiré(s)", r.removed, (r.facts_retracted || []).length));
        load();
      }).catch(function (e) { setMsg(errText(e)); });
    }
    function exportAll() {
      setBusy(true); setMsg("");
      api("/memory/export").then(function (r) {
        var blob = new Blob([r.content], { type: "application/x-ndjson" });
        var a = document.createElement("a");
        a.href = URL.createObjectURL(blob); a.download = r.filename;
        document.body.appendChild(a); a.click(); a.remove();
        setMsg(T("Export : {0} lignes", r.lines));
      }).catch(function (e) { setMsg(errText(e)); }).then(function () { setBusy(false); });
    }
    function importFile(ev) {
      var file = ev.target.files && ev.target.files[0];
      if (!file) return;
      var reader = new FileReader();
      reader.onload = function () {
        setBusy(true);
        api("/memory/import", "POST", { content: String(reader.result || "") }).then(function (r) {
          setMsg(T("Import : {0} souvenirs, {1} faits, {2} réglages ({3} lignes ignorées)", r.docs, r.facts, r.feedback, r.skipped));
          load(0);
        }).catch(function (e) { setMsg(errText(e)); }).then(function () { setBusy(false); });
      };
      reader.readAsText(file);
      ev.target.value = "";
    }
    var types = data ? Object.keys(data.types || {}) : [];
    var labels = { session_turn: T("tours"), fact: T("faits"), summary: T("résumés"), entity: T("entités"), media: T("médias reçus"), action: T("actions"), delegation: T("sous-agents"), explicit: T("notes"), memory: "MEMORY.md", memory_archive: T("MEMORY.md (archives)") };
    return h("div", { className: "flex flex-col gap-2 rounded-md border border-border p-3" },
      h("div", { className: "flex flex-wrap items-center justify-between gap-2" },
        h("div", { className: "flex items-center text-sm font-medium" }, T("Explorer la mémoire"), h(Help, { text: HELP.memory_explorer })),
        h("div", { className: "flex items-center gap-2" },
          h(Btn, { onClick: exportAll, disabled: busy, help: T("Télécharger toute la mémoire (souvenirs, faits, épinglages) au format JSONL.") }, T("Exporter")),
          h("label", { className: "cursor-pointer text-xs underline", title: T("Ajouter un export JSONL de whoosh-memory à cette mémoire.") },
            T("Importer"), h("input", { type: "file", accept: ".jsonl,.json,.txt", style: { display: "none" }, onChange: importFile })))),
      h("div", { className: "flex flex-wrap items-center gap-2" },
        h("input", { className: inputCls, style: { maxWidth: "18rem" }, value: q, placeholder: T("mots à chercher"),
          onChange: function (e) { setQ(e.target.value); },
          onKeyDown: function (e) { if (e.key === "Enter") load(0); } }),
        h("select", { className: inputCls, style: { maxWidth: "12rem" }, value: type, onChange: function (e) { setType(e.target.value); } },
          h("option", { value: "" }, T("tous les types")),
          types.map(function (t) { return h("option", { key: t, value: t }, (labels[t] || t || "—") + " (" + data.types[t] + ")"); })),
        h(Btn, { onClick: function () { load(0); } }, T("Chercher"))),
      msg ? h("div", { className: "text-xs text-muted-foreground" }, msg) : null,
      data ? h("div", { className: "text-xs text-muted-foreground" }, T("{0} souvenir(s)", data.total)) : null,
      data ? h("div", { className: "flex flex-col gap-1" }, data.docs.map(function (d) {
        return h("div", { key: d.id, className: "rounded border border-border p-2 text-xs" },
          h("div", { className: "flex flex-wrap items-center justify-between gap-2" },
            h("span", { className: "font-medium" }, (d.pinned ? "📌 " : "") + (labels[d.type] || d.type) + " · " +
              (d.created_at ? new Date(d.created_at * 1000).toLocaleString() : "") +
              (d.platform ? " · " + d.platform : "") + (d.author ? " · " + d.author : "")),
            h("span", { className: "flex gap-2" },
              h(Btn, { onClick: function () { pin(d); } }, d.pinned ? T("Désépingler") : T("Épingler")),
              h(Btn, { onClick: function () { forget(d); } }, T("Oublier")))),
          d.title ? h("div", { className: "text-muted-foreground" }, d.title) : null,
          h("div", { style: { whiteSpace: "pre-wrap" } }, d.text + (d.length > d.text.length ? "…" : "")),
          h("div", { className: "font-mono text-muted-foreground" }, d.id));
      })) : h("div", { className: "text-sm" }, T("Chargement…")),
      data && data.total > PAGE ? h("div", { className: "flex items-center gap-2 text-xs" },
        h(Btn, { disabled: offset <= 0, onClick: function () { load(Math.max(0, offset - PAGE)); } }, "‹"),
        h("span", null, T("{0}–{1} sur {2}", offset + 1, Math.min(offset + PAGE, data.total), data.total)),
        h(Btn, { disabled: offset + PAGE >= data.total, onClick: function () { load(offset + PAGE); } }, "›")) : null);
  }

  // Ce que le rappel automatique injecterait pour une requête (SPEC v0.17, phase C).
  function RecallTest() {
    var _q = useState(""), q = _q[0], setQ = _q[1];
    var _r = useState(null), res = _r[0], setRes = _r[1];
    var _e = useState(""), err = _e[0], setErr = _e[1];
    var _b = useState(false), busy = _b[0], setBusy = _b[1];
    function run() {
      if (!q.trim()) return;
      setBusy(true); setErr("");
      api("/recall/test", "POST", { query: q })
        .then(setRes).catch(function (e) { setErr(errText(e)); })
        .then(function () { setBusy(false); });
    }
    var lines = res ? res.unified.lines : [];
    return h("div", { className: "flex flex-col gap-2 rounded-md border border-border p-3" },
      h("div", { className: "flex items-center text-sm font-medium" }, T("Tester le rappel"), h(Help, { text: HELP.recall_test })),
      h("div", { className: "flex gap-2" },
        h("input", { className: inputCls, value: q, placeholder: T("Un message comme ceux envoyés à l'agent"),
          onChange: function (e) { setQ(e.target.value); },
          onKeyDown: function (e) { if (e.key === "Enter") run(); } }),
        h(Btn, { onClick: run, disabled: busy || !q.trim() }, busy ? "…" : T("Tester"))),
      err ? h("div", { className: "text-xs text-destructive" }, err) : null,
      res ? h("div", { className: "flex flex-col gap-2" },
        h("div", { className: "text-xs text-muted-foreground" },
          T("Mode : {0}", res.mode) + " · " + T("vu depuis une session locale (admin)") +
          (res.expanded_terms.length ? " · " + T("synonymes : {0}", res.expanded_terms.map(function (t) { return t.term; }).join(", ")) : "")),
        h("div", { className: "text-xs font-medium" }, T("Bloc injecté avant le message")),
        h("pre", { className: "max-h-64 overflow-auto whitespace-pre-wrap rounded bg-muted p-2 text-xs" },
          res.block || T("(rien : aucun résultat, ou message trop court)")),
        lines.length ? h("div", { className: "text-xs font-medium" }, T("Classement unifié")) : null,
        lines.length ? h("table", { className: "w-full text-xs" },
          h("thead", null, h("tr", { className: "text-left text-muted-foreground" },
            [T("Source"), T("Rang dans la source"), T("Poids"), T("Score fusionné"), T("Score dans la source"), T("Pourquoi"), T("Texte")]
              .map(function (c) { return h("th", { key: c, className: "pr-2 font-normal" }, c); }))),
          h("tbody", null, lines.map(function (l, i) {
            return h("tr", { key: i, className: "align-top" },
              h("td", { className: "pr-2" }, l.source),
              h("td", { className: "pr-2" }, l.rank_in_source),
              h("td", { className: "pr-2" }, l.weight),
              h("td", { className: "pr-2" }, l.score),
              h("td", { className: "pr-2" }, l.raw_score),
              h("td", { className: "pr-2 text-muted-foreground" }, whyText(l.why)),
              h("td", null, l.text));
          }))) : null) : null);
  }

  // « Pourquoi ce souvenir » : raisons du classement, en clair.
  function whyText(w) {
    if (!w) return "";
    var out = [];
    if (w.coverage != null) out.push(T("{0} % des mots", Math.round(w.coverage * 100)));
    if (w.similarity != null) out.push(T("sens {0}", w.similarity));
    if (w.pinned) out.push(T("épinglé"));
    if (w.trust != null) out.push(T("confiance ×{0}", w.trust));
    if (w.archive != null) out.push(T("archive ×{0}", w.archive));
    if (w.recency != null && w.recency > 1.005) out.push(T("récent ({0} j) ×{1}", w.age_days, w.recency));
    if (w.importance != null) out.push(T("confirmé {0} fois ×{1}", w.confirmed_in, w.importance));
    return out.join(" · ");
  }

  // Détail de l'index « mémoire » et état de MEMORY.md / USER.md (mémoire intégrée de Hermes).
  function MemoryDetail(props) {
    var d = props.detail, ix = d.index || {}, files = d.files || {};
    function cnt(v) { return v === null || v === undefined ? "—" : String(v); }
    var _m = useState(""), msg = _m[0], setMsg = _m[1];
    var _b = useState(false), busy = _b[0], setBusy = _b[1];
    function resync() {
      setBusy(true); setMsg("");
      api("/memory/sync", "POST", {})
        .then(function (r) {
          setMsg(T("{0} ajoutée(s), {1} archivée(s), {2} inchangée(s).", r.added, r.archived + (r.removed || 0), r.unchanged));
          props.onChange();
        })
        .catch(function (e) { setMsg(errText(e)); })
        .then(function () { setBusy(false); });
    }
    function fileLine(target) {
      var f = files[target];
      if (!f) return "—";
      if (!f.exists) return T("absent");
      var pct = f.limit ? Math.round(100 * f.chars / f.limit) : 0;
      return T("{0} entrée(s) · {1} / {2} caractères ({3} %)", f.entries, f.chars, f.limit, pct);
    }
    var mem = ix.memory || {}, arch = ix.archives || {};
    var rows = [
      [files.memory ? files.memory.file : "MEMORY.md", fileLine("memory"), null],
      [files.user ? files.user.file : "USER.md", fileLine("user"), null],
      [T("Dans l'index : entrées actives"), T("{0} (MEMORY.md) · {1} (USER.md)", cnt(mem.memory), cnt(mem.user)), null],
      [T("Entrées archivées"), d.archive ? T("{0} (MEMORY.md) · {1} (USER.md)", cnt(arch.memory), cnt(arch.user)) : T("désactivé (effacées)"), HELP.memory_archives],
      [T("Tours de conversation"), cnt(ix.conversations), null],
      [T("Notes de l'agent"), cnt(ix.notes), null],
      [T("Total de l'index"), T("{0} documents · {1} sur le disque", cnt(ix.documents), fmtBytes(ix.disk_bytes)), null]
    ];
    return h("div", { className: "flex flex-col gap-2 rounded-md border border-border p-3" },
      h("div", { className: "flex flex-wrap items-center justify-between gap-2" },
        h("div", { className: "flex items-center text-sm font-medium" }, T("Mémoire Hermes et index de mémoire"), h(Help, { text: HELP.memory_detail })),
        h(Btn, { help: HELP.memory_sync, onClick: resync, disabled: busy }, busy ? T("Synchronisation…") : T("Resynchroniser MEMORY.md / USER.md"))),
      h("div", { className: "grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm" },
        rows.map(function (r) {
          return [
            h("div", { key: r[0] + ":l", className: "flex items-center text-muted-foreground" }, r[0], r[2] ? h(Help, { text: r[2] }) : null),
            h("div", { key: r[0] + ":v" }, r[1])
          ];
        })),
      msg ? h("div", { className: "text-xs text-muted-foreground" }, msg) : null);
  }

  function CodemodeLine(props) {
    var s = props.status;
    var _b = useState(""), msg = _b[0], setMsg = _b[1];
    function connect() {
      api("/codemode/connect", "POST", {})
        .then(function () { setMsg(T("Outils ajoutés à codemode.")); props.onChange(); })
        .catch(function (e) { setMsg(errText(e)); });
    }
    var text, action = null;
    if (s.enabled && s.restart_required) {
      text = T("Code mode : activé dans la configuration, redémarrage nécessaire.") + " " + (s.hint || "");
    } else if (s.enabled && (!s.missing || s.missing.length === 0)) {
      text = T("Code mode : activé, outils whoosh-memory disponibles dans les scripts ({0}).", s.tools.join(", "));
    } else if (s.enabled) {
      text = T("Code mode : activé, mais il manque {0} dans extra_tools.", s.missing.join(", "));
      action = h(Btn, { help: HELP.codemode_connect, onClick: connect }, T("Ajouter les outils"));
    } else {
      text = T(s.installed ? T("Code mode : installé mais désactivé — mode normal.") : T("Code mode : non installé — mode normal.")) +
        " " + (s.hint || "");
    }
    return h("div", { className: "flex flex-col gap-1 rounded-md border border-border p-2 text-xs" },
      h("div", { className: "flex flex-wrap items-center gap-2" },
        h("span", { className: "font-medium" }, T("Économie de tokens")), h(Help, { text: HELP.codemode }), action),
      h("div", { className: "text-muted-foreground" }, text),
      msg ? h("div", null, msg) : null);
  }

  // -- réglages (modèle de vision, collections) -------------------------------

  function valueOf(field, values) {
    var v = values[field.key];
    return v === undefined || v === null ? field.default : v;
  }

  // when : toutes les clés valent la valeur (ou une des valeurs d'une liste) ;
  // show_if : liste de conditions when, une seule suffit.
  function condMatches(cond, values, byKey) {
    return Object.keys(cond).every(function (k) {
      var want = cond[k];
      var got = String(byKey[k] ? valueOf(byKey[k], values) : values[k]);
      return Array.isArray(want) ? want.map(String).indexOf(got) >= 0 : String(want) === got;
    });
  }

  function fieldVisible(field, values, byKey) {
    if (field.when && !condMatches(field.when, values, byKey)) return false;
    if (field.show_if && !field.show_if.some(function (c) { return condMatches(c, values, byKey); })) return false;
    return true;
  }

  function choiceLabel(f, c) {
    var labels = f.choice_labels || {};
    return labels[c] !== undefined ? labels[c] : String(c);
  }

  // Serveur MCP déclaré dans Hermes : ce qui en est repris, pour ne rien ressaisir.
  function serverHint(f, value) {
    var servers = f.servers || [];
    var chosen = servers.filter(function (x) { return x.name === value; })[0];
    if (chosen) {
      var where = T("transport {0}", chosen.transport);
      return T("Repris de Hermes : {0}. Rien à ressaisir ici.", where) + " " +
        (chosen.live ? T("Connexion de Hermes active : elle est réutilisée.")
          : chosen.oauth ? T("OAuth : utilisable quand Hermes a connecté ce serveur (après une conversation).")
          : T("Le plugin s'y connecte lui-même."));
    }
    var unusable = servers.filter(function (x) { return !x.usable; });
    if (!unusable.length) return servers.length ? null : T("Aucun serveur MCP déclaré dans Hermes (mcp_servers).");
    return T("Non proposés : {0}.", unusable.map(function (x) { return x.name + " (" + x.reason + ")"; }).join(", "));
  }

  // Interrupteur (réglages oui / non). Styles en ligne : la page de réglages de Hermes n'a pas
  // toutes les classes utilitaires du plugin.
  function Switch(props) {
    var on = !!props.checked;
    return h("label", { style: { display: "inline-flex", alignItems: "center", gap: "0.5rem", cursor: "pointer" },
      className: "py-2 text-sm" },
      h("button", { type: "button", role: "switch", "aria-checked": on, "aria-label": props.label,
        onClick: function () { props.onChange(!on); },
        style: { position: "relative", width: "40px", height: "22px", borderRadius: "999px", border: "0",
          padding: 0, flex: "none", cursor: "pointer", background: on ? "#3b5bdb" : "#a8a8a3" } },
        h("span", { "aria-hidden": "true", style: { position: "absolute", top: "3px", left: on ? "21px" : "3px",
          width: "16px", height: "16px", borderRadius: "999px", background: "#fff", transition: "left .15s" } })),
      h("span", null, on ? T("activé") : T("désactivé")));
  }

  function settingControl(f, v, props) {
    if (f.secret) {
      return h("div", { className: "flex items-center gap-2" },
        h("input", { className: inputCls, type: "password", autoComplete: "new-password", value: v || "",
          placeholder: props.secretSet ? "••••••••" : "", "aria-label": f.label || f.key,
          onChange: function (e) { props.onChange(e.target.value); } }),
        props.secretSet ? h(Btn, { help: HELP.secret_clear, onClick: props.onClear }, T("Effacer")) : null);
    }
    if (f.choices) {
      return h("select", { className: inputCls, value: v === undefined || v === null ? "" : String(v),
        "aria-label": f.label || f.key, onChange: function (e) { props.onChange(e.target.value); } },
        withMissing(f.choices.map(function (c) { return { value: String(c), label: choiceLabel(f, c) }; }), v)
          .map(function (o) { return h("option", { key: o.value, value: o.value }, o.label); }));
    }
    if (f.type === "boolean") return h(Switch, { checked: !!v, label: f.label || f.key, onChange: props.onChange });
    if (f.type === "integer" || f.type === "number") {
      return h("input", { className: inputCls, type: "number", min: f.minimum, max: f.maximum,
        value: v === undefined || v === null ? "" : v, "aria-label": f.label || f.key,
        onChange: function (e) { props.onChange(e.target.value === "" ? "" : Number(e.target.value)); } });
    }
    if (f.multiline) {
      return h("textarea", { className: inputCls, rows: 3, value: v === undefined || v === null ? "" : v,
        placeholder: f.placeholder || "", "aria-label": f.label || f.key,
        onChange: function (e) { props.onChange(e.target.value); } });
    }
    return h("input", { className: inputCls, value: v === undefined || v === null ? "" : v,
      placeholder: f.placeholder || "", "aria-label": f.label || f.key,
      onChange: function (e) { props.onChange(e.target.value); } });
  }

  // Outil MCP : liste des outils réellement proposés par le serveur choisi.
  // Liste des outils du serveur MCP de vision (réglages et collections de photos). Appelée comme
  // une fonction depuis un composant (hooks) : renvoie {control, hint, backend}.
  // opts : value, onChange, values (réglages en cours de saisie), label, emptyLabel (option
  // vide « outil des réglages » pour une collection).
  function McpToolPicker(opts) {
    var v = opts.value || "";
    var vals = opts.values || {};
    var _t = useState(null), tools = _t[0], setTools = _t[1];
    var _e = useState(""), err = _e[0], setErr = _e[1];
    var _b = useState(false), busy = _b[0], setBusy = _b[1];
    var _m = useState(false), manual = _m[0], setManual = _m[1];
    var _k = useState(""), backend = _k[0], setBackend = _k[1];
    var _d = useState(""), defTool = _d[0], setDefTool = _d[1];
    var key = [vals.vision_mcp_server, vals.vision_mcp_url, vals.vision_mcp_transport].join("|");
    function load(force) {
      setBusy(true); setErr("");
      mcpTools(vals, force === true)
        .then(function (r) {
          setTools(r.tools || []); setErr(r.error || "");
          setBackend(r.backend || ""); setDefTool(r.default_tool || "");
        })
        .catch(function (e) { setTools([]); setErr(errText(e)); })
        .then(function () { setBusy(false); });
    }
    useEffect(function () {
      var timer = setTimeout(load, 400);  // pas un appel par lettre tapée dans l'URL
      return function () { clearTimeout(timer); };
    }, [key]);
    var list = tools || [];
    var shown = v || (opts.emptyLabel !== undefined && !opts.emptyText ? defTool : "");
    var chosen = list.filter(function (t) { return t.name === shown; })[0];
    // Styles en ligne : la page de réglages de Hermes n'a pas toutes les classes utilitaires du
    // plugin ; sans largeur bornée, la liste s'étalait par-dessus le libellé.
    var row = { display: "flex", alignItems: "center", gap: "0.5rem", width: "100%", maxWidth: "22rem" };
    var grow = { flex: "1 1 auto", minWidth: 0, width: "100%" };
    var control;
    if (list.length && !manual) {
      var names = list.map(function (t) { return t.name; });
      if (v && names.indexOf(v) < 0) names.unshift(v);  // valeur enregistrée absente du serveur
      var options = names.map(function (n) {
        var t = list.filter(function (x) { return x.name === n; })[0];
        return h("option", { key: n, value: n, title: t ? t.description : "" },
          t ? n : T("{0} (absent du serveur)", n));
      });
      if (opts.emptyLabel !== undefined) {
        options.unshift(h("option", { key: "", value: "" }, opts.emptyText || T("Outil des réglages ({0})", defTool || "—")));
      }
      control = h("div", { style: row },
        h("select", { className: inputCls, style: grow, value: v, "aria-label": opts.label,
          onChange: function (e) { opts.onChange(e.target.value); } }, options),
        h(Btn, { onClick: function () { load(true); }, disabled: busy, help: T("Relire la liste des outils du serveur.") }, busy ? "…" : "↻"),
        h(Btn, { onClick: function () { setManual(true); }, help: T("Saisir le nom de l'outil à la main.") }, T("Saisir")));
    } else {
      control = h("div", { style: row },
        h("input", { className: inputCls, style: grow, value: v, "aria-label": opts.label,
          placeholder: opts.emptyLabel !== undefined ? T("vide : outil des réglages") : "",
          onChange: function (e) { opts.onChange(e.target.value); } }),
        h(Btn, { onClick: function () { setManual(false); load(true); }, disabled: busy,
          help: T("Lister les outils du serveur MCP choisi.") }, busy ? T("Lecture…") : T("Lister les outils")));
    }
    var hint = err ? T("Outils indisponibles : {0}", err)
      : busy && !tools ? T("Lecture des outils du serveur…")
      : chosen ? (chosen.description ? chosen.description.slice(0, 160) + (chosen.description.length > 160 ? "…" : "") + " · " : "")
        + T("Paramètres : {0}", chosen.params.map(function (p) {
          return p.name + (p.type ? " (" + p.type + ")" : "") + (p.required ? " *" : "");
        }).join(", ") || "—") + (chosen.image_arg_guess ? " · " + T("argument image détecté : {0}", chosen.image_arg_guess) : "")
      : tools && !list.length ? T("Le serveur ne propose aucun outil.") : null;
    return { control: control, hint: hint, backend: backend };
  }

  // Outil MCP propre à une collection de photos ; masqué si le modèle de vision n'est pas un
  // serveur MCP (les vidéos le demandent : message à la place).
  function CollectionToolField(props) {
    var picked = McpToolPicker({ value: props.value, onChange: props.onChange, emptyLabel: "",
      label: T("Outil MCP de la collection") });
    if (!picked.backend) return null;  // pas encore lu
    if (picked.backend !== "mcp") {
      return props.media === "videos"
        ? h("div", { className: "text-sm text-destructive" },
          T("Les vidéos ne sont décrites que par un serveur MCP : choisis « Serveur MCP » comme modèle de vision dans les réglages."))
        : null;
    }
    return h(Field, { label: T("Outil MCP de la collection"), help: HELP.vision_tool, hint: picked.hint }, picked.control);
  }

  // Outils du serveur MCP de vision, partagés par les champs qui en ont besoin (outil, arguments) :
  // un seul appel par serveur, gardé une minute.
  var _mcpCache = {};
  function mcpTools(vals, force) {
    var values = { vision_mcp_server: vals.vision_mcp_server, vision_mcp_url: vals.vision_mcp_url,
      vision_mcp_transport: vals.vision_mcp_transport, vision_mcp_headers: vals.vision_mcp_headers };
    var key = JSON.stringify(values), hit = _mcpCache[key];
    if (!force && hit && Date.now() - hit.at < 60000) return hit.promise;
    var promise = api("/vision/mcp/tools", "POST", { values: values });
    _mcpCache[key] = { at: Date.now(), promise: promise };
    promise.catch(function () { delete _mcpCache[key]; });
    return promise;
  }

  // Une valeur enregistrée absente de la liste reste affichée, marquée, jamais effacée.
  function withMissing(options, v) {
    if (v === undefined || v === null || v === "") return options;
    var known = options.some(function (o) { return String(o.value) === String(v); });
    return known ? options : [{ value: String(v), label: T("{0} (introuvable)", v) }].concat(options);
  }

  // Choix lus sur ce qui est disponible (modèles du fournisseur, rerankers, modèles d'une API).
  function DynamicChoice(props) {
    var _o = useState(null), res = _o[0], setRes = _o[1];
    var _b = useState(false), busy = _b[0], setBusy = _b[1];
    var vals = props.values || {};
    var deps = props.optionKey === "embedding_model" ? [vals.embedding_provider, vals.ollama_host]
      : props.optionKey === "vision_openai_model" ? [vals.vision_openai_base_url, vals.vision_auth]
      : [];
    function load() {
      setBusy(true);
      api("/settings/options", "POST", { key: props.optionKey, values: vals })
        .then(setRes).catch(function (e) { setRes({ options: [], error: errText(e) }); })
        .then(function () { setBusy(false); });
    }
    useEffect(function () { var t = setTimeout(load, 300); return function () { clearTimeout(t); }; }, deps);
    var v = props.value === undefined || props.value === null ? "" : String(props.value);
    var options = withMissing((res && res.options) || [], v);
    if (!options.length) options = [{ value: "", label: busy ? T("Lecture…") : T("aucun choix disponible") }];
    var row = { display: "flex", alignItems: "center", gap: "0.5rem", width: "100%", maxWidth: "26rem" };
    var control = h("div", { style: row },
      h("select", { className: inputCls, style: { flex: "1 1 auto", minWidth: 0 }, value: v, "aria-label": props.label,
        onChange: function (e) { props.onChange(e.target.value); } },
        options.map(function (o) { return h("option", { key: o.value, value: o.value }, o.value === "" && res && !res.error ? T("aucun") : o.label); })),
      h(Btn, { onClick: load, disabled: busy, help: T("Relire la liste.") }, busy ? "…" : "↻"));
    var hint = !res ? null : res.error ? T("Liste indisponible : {0}", res.error)
      : T("{0} choix · {1}", res.options.length, res.source) +
        (res.options.some(function (o) { return o.installed; }) && props.optionKey !== "vision_openai_model"
          ? " · " + T("● déjà téléchargé") : "");
    return { control: control, hint: hint };
  }

  // Argument d'un outil MCP : les paramètres de l'outil choisi.
  function ToolParamPicker(props) {
    var _t = useState(null), tools = _t[0], setTools = _t[1];
    var vals = props.values || {};
    var key = [vals.vision_mcp_server, vals.vision_mcp_url, vals.vision_mcp_transport].join("|");
    useEffect(function () {
      mcpTools(vals, false).then(function (r) { setTools(r.tools || []); }).catch(function () { setTools([]); });
    }, [key]);
    var tool = (tools || []).filter(function (t) { return t.name === (vals.vision_mcp_tool || "caption"); })[0];
    var v = props.value === undefined || props.value === null ? "" : String(props.value);
    var options = [{ value: "", label: props.fieldKey === "vision_mcp_prompt_arg" ? T("aucun") : T("détection automatique") }];
    if (props.fieldKey === "vision_mcp_schema_arg") options.push({ value: "none", label: T("jamais envoyé (none)") });
    (tool ? tool.params : []).forEach(function (p) {
      options.push({ value: p.name, label: p.name + (p.type ? " (" + p.type + ")" : "") + (p.required ? " *" : "") });
    });
    var control = h("select", { className: inputCls, value: v, "aria-label": props.label,
      onChange: function (e) { props.onChange(e.target.value); } },
      withMissing(options, v).map(function (o) { return h("option", { key: o.value, value: o.value }, o.label); }));
    var hint = tools === null ? T("Lecture des outils du serveur…")
      : tool ? T("Paramètres de l'outil {0}", tool.name) : T("Outil {0} introuvable sur le serveur.", vals.vision_mcp_tool || "caption");
    return { control: control, hint: hint };
  }

  function csvList(v) {
    return String(v || "").split(",").map(function (x) { return x.trim(); }).filter(Boolean);
  }

  // Plusieurs choix dans une liste fermée (valeur enregistrée : « a,b,c »).
  function MultiChoice(props) {
    var chosen = csvList(props.value);
    var all = props.choices.slice();
    chosen.forEach(function (c) { if (all.indexOf(c) < 0) all.push(c); });
    function toggle(c) {
      var next = chosen.indexOf(c) >= 0 ? chosen.filter(function (x) { return x !== c; }) : chosen.concat([c]);
      props.onChange(next.join(","));
    }
    return h("div", { className: "flex flex-wrap gap-2" }, all.map(function (c) {
      var known = props.choices.indexOf(c) >= 0;
      return h("label", { key: c, className: "flex items-center gap-1 rounded-full border border-border px-2 py-1 text-xs" },
        h("input", { type: "checkbox", checked: chosen.indexOf(c) >= 0, onChange: function () { toggle(c); } }),
        known ? choiceLabel(props.field, c) : T("{0} (introuvable)", c));
    }));
  }

  // Dossiers choisis en naviguant (valeur enregistrée : « /a,/b »).
  function FolderList(props) {
    var folders = csvList(props.value);
    var _o = useState(false), open = _o[0], setOpen = _o[1];
    var _d = useState(null), dir = _d[0], setDir = _d[1];
    var _e = useState(""), err = _e[0], setErr = _e[1];
    function go(path) {
      setErr("");
      api("/dirs?path=" + encodeURIComponent(path || "")).then(setDir).catch(function (e) { setErr(errText(e)); });
    }
    function add(path) {
      if (folders.indexOf(path) < 0) props.onChange(folders.concat([path]).join(","));
      setOpen(false);
    }
    return h("div", { className: "flex flex-col gap-2", style: { width: "100%", maxWidth: "36rem" } },
      folders.length ? folders.map(function (f) {
        return h("div", { key: f, className: "flex items-center gap-2 rounded border border-border px-2 py-1 font-mono text-xs" },
          h("span", { className: "flex-1 break-all" }, f),
          h(Btn, { onClick: function () { props.onChange(folders.filter(function (x) { return x !== f; }).join(",")); },
            help: T("Retirer ce dossier.") }, "✕"));
      }) : h("div", { className: "text-xs text-muted-foreground" }, T("Aucun dossier en plus de HERMES_HOME.")),
      h("div", null, h(Btn, { onClick: function () { setOpen(!open); if (!dir) go(""); } }, open ? T("Fermer") : T("Parcourir…"))),
      open ? h("div", { className: "flex flex-col gap-2 rounded border border-border p-2" },
        err ? h("div", { className: "text-xs text-destructive" }, err) : null,
        dir ? h("div", { className: "flex flex-wrap items-center gap-1 text-xs" }, dir.crumbs.map(function (c, i) {
          return h("span", { key: c.path, className: "flex items-center gap-1" },
            i > 1 ? h("span", { className: "text-muted-foreground" }, "/") : null,
            h("button", { type: "button", className: "underline", onClick: function () { go(c.path); } }, c.name));
        }), h("button", { type: "button", className: "ml-2 underline", onClick: function () { go(dir.home); } }, T("Accueil"))) : null,
        dir ? h("div", { className: "flex flex-wrap gap-1" }, dir.dirs.length ? dir.dirs.map(function (d) {
          return h(Btn, { key: d.path, onClick: function () { go(d.path); } }, "📁 " + d.name);
        }) : h("div", { className: "text-xs text-muted-foreground" }, T("Aucun sous-dossier."))) : T("Chargement…"),
        dir ? h("div", { className: "flex flex-wrap items-center justify-between gap-2 border-t border-border pt-2" },
          h("span", { className: "text-xs text-muted-foreground" }, T("Dossiers seulement ; dossiers cachés et d'identifiants masqués.")),
          h(Btn, { onClick: function () { add(dir.path); } }, T("Ajouter {0}", dir.path))) : null) : null);
  }

  function SettingField(props) {
    var f = props.field, v = props.value;
    var hint = null;
    if (f.secret) hint = props.secretSet ? T("défini (laisser vide pour le garder)") : T("non défini");
    if (f.key === "vision_mcp_server") hint = serverHint(f, v === undefined || v === null ? f.default : v);
    var control = null, picked = null;
    var cur = v === undefined || v === null ? f.default : v;
    if (f.key === "vision_mcp_tool" || f.mcp_tool) {
      picked = McpToolPicker({ value: cur, onChange: props.onChange, values: props.values,
        label: f.label || f.key, emptyLabel: f.mcp_tool ? "" : undefined,
        emptyText: f.mcp_tool ? T("aucun (vidéos gardées sans description)") : undefined });
    } else if (f.options) {
      picked = DynamicChoice({ optionKey: f.options, value: cur, onChange: props.onChange,
        values: Object.assign({}, props.values || {}), label: f.label || f.key });
    } else if (f.tool_param) {
      picked = ToolParamPicker({ fieldKey: f.key, value: cur, onChange: props.onChange,
        values: props.values, label: f.label || f.key });
    } else if (f.multi_choices) {
      control = h(MultiChoice, { field: f, choices: f.multi_choices, value: cur, onChange: props.onChange });
    } else if (f.folders) {
      control = h(FolderList, { value: cur, onChange: props.onChange });
    }
    if (picked) { control = picked.control; hint = picked.hint || hint; }
    var row = { label: f.label || f.key, help: f.description || (f.secret ? HELP.secret : null), hint: hint,
      wide: !!f.multiline, control: control || settingControl(f, v, props) };
    if (env.SettingRow) return h(env.SettingRow, row);
    return h(Field, { label: row.label, help: row.help, hint: row.hint }, row.control);
  }

  function SettingsPanel(props) {
    useLang();
    var _d = useState(null), data = _d[0], setData = _d[1];
    var _v = useState({}), values = _v[0], setValues = _v[1];
    var _s = useState({}), secrets = _s[0], setSecrets = _s[1];
    var _t = useState(""), tab = _t[0], setTab = _t[1];
    var _m = useState(""), msg = _m[0], setMsg = _m[1];
    var _b = useState(false), busy = _b[0], setBusy = _b[1];
    var _q = useState(""), query = _q[0], setQuery = _q[1];
    // view : « groups » (onglet Réglages) ou « vision » (onglet Vision) ; sans view, page de
    // réglages du plugin. Page de réglages Webapp / Desktop : sections les unes sous les autres.
    var view = props.view || "";
    var stacked = !view && !!env.SettingRow;

    var load = useCallback(function () {
      return api(view ? "/settings?view=all" : "/settings").then(function (d) {
        if (view) {
          var area = view === "vision" ? "vision" : "settings";
          d = Object.assign({}, d, { sections: d.sections.filter(function (x) { return x.area === area; }) });
        }
        setData(d); setValues(Object.assign({}, d.values)); setSecrets({});
        setTab(function (cur) { return cur || (d.sections[0] && d.sections[0].id) || ""; });
      }).catch(function (e) { setMsg(errText(e)); });
    }, [LANG]);
    useEffect(function () { load(); }, [load]);
    useEffect(function () { if (props.requestTab) setTab(props.requestTab.id); }, [props.requestTab]);
    if (!data) return h(Card, null, h(CardHeader, null, h(CardTitle, null, T("Réglages"))),
      h(CardContent, null, msg || T("Chargement…")));
    var q = query.trim().toLowerCase();
    var shown = stacked ? data.sections
      : view === "groups" && q ? [{ id: "search", title: T("Résultats pour « {0} »", query), description: "",
        fields: [].concat.apply([], data.sections.map(function (x) {
          return x.fields.filter(function (f) {
            return [f.key, f.label || "", f.description || ""].join(" ").toLowerCase().indexOf(q) >= 0;
          });
        })) }]
      : data.sections.filter(function (s) { return s.id === tab; }).slice(0, 1);
    if (!shown.length && !(props.extraTab && tab === props.extraTab.id)) shown = data.sections.slice(0, 1);
    var byKey = {};
    data.sections.forEach(function (s) { s.fields.forEach(function (f) { byKey[f.key] = f; }); });

    function save(clear) {
      var body = { values: {}, secrets: {}, clear_secrets: clear ? [clear] : [] };
      shown.forEach(function (section) {
        section.fields.forEach(function (f) {
          if (f.secret) { if (secrets[f.key]) body.secrets[f.key] = secrets[f.key]; }
          else if (values[f.key] !== data.values[f.key]) body.values[f.key] = values[f.key];
        });
      });
      setBusy(true);
      api("/settings", "PUT", body)
        .then(function (r) {
          setMsg((r.saved.length || r.secrets.length) ? T("Enregistré.") + " " + r.note : T("Rien à enregistrer."));
          if (props.onSaved) props.onSaved();
          return load();
        })
        .catch(function (e) { setMsg(errText(e)); })
        .then(function () { setBusy(false); });
    }

    function fieldsOf(section) {
      return section.fields
        .filter(function (f) { return fieldVisible(f, values, byKey); })
        .map(function (f) {
          return h(SettingField, {
            key: f.key, field: f,
            value: f.secret ? secrets[f.key] : values[f.key],
            values: values,
            secretSet: !!data.secrets[f.key],
            onChange: function (v) {
              if (f.secret) { var s2 = Object.assign({}, secrets); s2[f.key] = v; setSecrets(s2); }
              else { var v2 = Object.assign({}, values); v2[f.key] = v; setValues(v2); }
              setMsg("");
            },
            onClear: function () { save(f.key); }
          });
        });
    }

    // Modifications en cours : Annuler et Enregistrer ne servent qu'à ce moment-là.
    var dirty = shown.some(function (section) {
      return section.fields.some(function (f) {
        return f.secret ? !!secrets[f.key] : values[f.key] !== data.values[f.key];
      });
    });
    var status = msg || (dirty ? T("Modifications non enregistrées.") : "");
    var actions = h("div", { className: "flex items-center justify-end gap-2" },
      status ? h("span", { className: "flex-1 text-sm text-muted-foreground" }, status) : null,
      h(Btn, { help: T("Revenir aux valeurs enregistrées."), disabled: !dirty || busy, onClick: function () {
        setValues(Object.assign({}, data.values)); setSecrets({}); setMsg(T("Modifications annulées.")); } }, T("Annuler")),
      h(Btn, { help: stacked ? T("Enregistrer les réglages.") : T("Enregistrer les réglages de cette section."),
        disabled: !dirty || busy, onClick: function () { save(null); } }, busy ? "…" : T("Enregistrer")));

    var profileLine = data.profile ? h("div", { className: "text-sm" },
      T("Profil : {0} — réglages et serveurs MCP de ce profil (agent sélectionné).", data.profile)) : null;
    if (view === "groups") {
      var current = shown[0];
      return h("div", { className: "flex flex-wrap items-start gap-4" },
        h("nav", { "aria-label": T("Groupes de réglages"), className: "flex flex-col gap-1 rounded-md border border-border p-2",
          style: { flex: "1 1 220px", minWidth: 0 } },
          h("input", { className: inputCls, value: query, placeholder: T("Chercher un réglage…"),
            "aria-label": T("Chercher un réglage"), onChange: function (e) { setQuery(e.target.value); } }),
          data.sections.map(function (x) {
            return h(Btn, { key: x.id, active: !q && x.id === current.id,
              onClick: function () { setTab(x.id); setQuery(""); setMsg(""); } },
              x.title + " (" + x.fields.length + ")");
          })),
        h("div", { className: "flex flex-col gap-3 rounded-md border border-border p-4", style: { flex: "999 1 560px", minWidth: 0 } },
          h("div", null, h("div", { className: "text-base font-semibold" }, current.title),
            current.description ? h("div", { className: "text-sm text-muted-foreground" }, current.description) : null),
          profileLine,
          current.fields.length ? h("div", { className: "grid gap-4 md:grid-cols-2" }, fieldsOf(current))
            : h("div", { className: "text-sm text-muted-foreground" }, T("Aucun réglage ne correspond.")),
          actions));
    }
    if (view === "vision") {
      var extra = props.extraTab;
      var onExtra = extra && tab === extra.id;
      return h("div", { className: "flex flex-col gap-3" },
        h("div", { role: "tablist", "aria-label": T("Réglages de vision"), className: "flex flex-wrap gap-2 border-b border-border pb-2" },
          data.sections.map(function (x) {
            return h(Btn, { key: x.id, active: !onExtra && x.id === (shown[0] && shown[0].id),
              onClick: function () { setTab(x.id); setMsg(""); } }, x.title);
          }).concat(extra ? [h(Btn, { key: extra.id, active: onExtra, onClick: function () { setTab(extra.id); } }, extra.title)] : [])),
        onExtra ? extra.render() : h("div", { className: "flex flex-col gap-3 rounded-md border border-border p-4" },
          profileLine,
          h("div", { className: "grid gap-4 md:grid-cols-2" }, fieldsOf(shown[0])),
          actions));
    }
    if (stacked) {
      return h("div", { className: "flex flex-col gap-6" },
        h("div", { className: "text-sm text-muted-foreground" }, HELP.settings),
        profileLine,
        shown.map(function (section) {
          return h("section", { key: section.id, className: "flex flex-col" },
            h("h3", { className: "border-b pb-2 text-sm font-semibold" }, section.title),
            h("div", { className: "flex flex-col" }, fieldsOf(section)));
        }),
        actions);
    }
    return h(Card, null,
      h(CardHeader, null, h(CardTitle, { className: "flex items-center" }, T("Réglages"), h(Help, { text: HELP.settings }))),
      h(CardContent, { className: "flex flex-col gap-4" },
        profileLine,
        h("div", { className: "flex flex-wrap gap-2" }, data.sections.map(function (s) {
          return h(Btn, { key: s.id, onClick: function () { setTab(s.id); setMsg(""); },
            active: s.id === shown[0].id }, s.title);
        })),
        h("div", { className: "grid gap-4 md:grid-cols-2" }, fieldsOf(shown[0])),
        actions));
  }

  // -- page -------------------------------------------------------------------

  // -- aperçu : ce que l'index contient réellement ----------------------------------

  function issueLabel(k) {
    return T(({ required: "obligatoire vide", empty: "vide", choice: "hors des choix",
      undetermined: "indéterminé" })[k] || k);
  }

  function fmtValue(v) {
    if (v === null || v === undefined || v === "") return "—";
    if (Array.isArray(v)) return v.length ? v.join(", ") : "—";
    return String(v);
  }

  function ValuesList(props) {
    var bad = {};
    (props.problems || []).forEach(function (p) { bad[p.field] = p.issue; });
    var fields = props.fields || [];
    if (!fields.length) return null;
    return h("dl", { className: "grid grid-cols-[auto_1fr] gap-x-2 gap-y-0.5 text-xs" },
      fields.map(function (f) {
        var issue = bad[f.name];
        return [
          h("dt", { key: f.name + ":k", className: "text-muted-foreground" }, f.name),
          h("dd", { key: f.name + ":v", className: issue ? "text-destructive" : "" },
            fmtValue(props.values[f.name]) + (issue ? " (" + issueLabel(issue) + ")" : ""))
        ];
      }));
  }

  function Chip(props) {
    return h("button", {
      type: "button", onClick: props.onClick, title: props.title,
      className: "rounded-full border px-2 py-0.5 text-xs " +
        (props.active ? "border-primary bg-primary text-primary-foreground" : "border-border hover:bg-muted") +
        (props.warn && !props.active ? " text-destructive" : "")
    }, props.children);
  }

  function FieldStats(props) {
    var d = props.data, filter = props.filter;
    if (!d.fields.length) return h("div", { className: "text-xs text-muted-foreground" },
      T("Pas de schéma : seuls le titre et le texte sont indexés."));
    return h("div", { className: "flex flex-col gap-2" },
      d.fields.map(function (f) {
        var counts = d.distribution[f.name] || {};
        var empty = d.empty[f.name] || 0;
        var pct = d.total ? Math.round(100 * empty / d.total) : 0;
        var undetermined = {};
        if (f.type === "choice") Object.keys(counts).forEach(function (v) {
          if (/^(ind[ée]termin[ée]|inconnu|unknown|undetermined|n\/a)$/i.test(v)) undetermined[v] = true;
        });
        var allowed = (f.values || []).map(function (v) { return v.toLowerCase(); });
        return h("div", { key: f.name, className: "flex flex-col gap-1" },
          h("div", { className: "text-xs" }, h("strong", null, f.name), " · " + T(typeLabel(f.type)) +
            (f.required ? " · " + T("obligatoire") : "")),
          h("div", { className: "flex flex-wrap gap-1" },
            Object.keys(counts).map(function (v) {
              var off = f.type === "choice" && allowed.length && allowed.indexOf(v.toLowerCase()) < 0;
              return h(Chip, {
                key: v, active: filter.field === f.name && filter.value === v,
                warn: undetermined[v] || off, title: off ? T("hors des choix") : undefined,
                onClick: function () { props.onFilter(f.name, v); }
              }, v + " · " + counts[v]);
            }),
            empty === 0 ? null : h(Chip, {
              active: filter.field === f.name && filter.value === "", warn: true,
              onClick: function () { props.onFilter(f.name, ""); }
            }, T("vide") + " · " + empty + (empty ? " (" + pct + " %)" : ""))));
      }));
  }

  function PreviewItem(props) {
    var it = props.item, d = props.data, photos = d.kind === "photos";
    var _o = useState(null), detail = _o[0], setDetail = _o[1];
    function toggle() {
      if (detail) { setDetail(null); return; }
      api("/collections/" + encodeURIComponent(d.name) + "/item?path=" + encodeURIComponent(it.path))
        .then(setDetail).catch(function (e) { props.onError(errText(e)); });
    }
    return h("div", { className: "flex flex-col gap-2 rounded-md border p-2 " + (it.problems.length ? "border-destructive" : "border-border") },
      h("div", { className: "flex gap-2" },
        photos ? h(Thumb, { path: it.path, sensitive: it.sensitive, display: d.sensitive_display }) : null,
        h("div", { className: "flex min-w-0 flex-1 flex-col gap-1" },
          h("div", { className: "truncate text-sm font-medium", title: it.path }, it.title || it.path),
          !photos && it.chunks ? h("div", { className: "text-xs text-muted-foreground" }, T("{0} extrait(s) indexé(s)", it.chunks)) : null,
          it.snippet ? h("div", { className: "line-clamp-3 text-xs text-muted-foreground" }, it.snippet) : null,
          h(ValuesList, { fields: d.fields, values: it.values, problems: it.problems }),
          it.model ? h("div", { className: "text-xs text-muted-foreground" }, T("décrite par {0}", it.model)) : null)),
      h("div", { className: "flex flex-wrap gap-2" },
        h(Btn, { onClick: toggle, help: HELP.preview_detail }, detail ? T("Masquer") : photos ? T("Réponse du modèle") : T("Texte indexé")),
        photos ? h(Btn, { onClick: function () { props.onRedescribe(it); }, help: HELP.redescribe }, T("Redécrire")) : null),
      detail ? h("div", { className: "flex flex-col gap-1" },
        photos && detail.model_problems && detail.model_problems.length ? h("div", { className: "text-xs text-destructive" },
          T("Écarts relevés à la description : {0}", detail.model_problems.join(" ; "))) : null,
        detail.described_at ? h("div", { className: "text-xs text-muted-foreground" },
          T("Décrite le {0}", new Date(detail.described_at * 1000).toLocaleString())) : null,
        h("pre", { className: "max-h-64 overflow-auto whitespace-pre-wrap rounded bg-muted p-2 text-xs" },
          photos ? (detail.raw || T("(réponse non conservée : décrite avant cette version, utilise « Redécrire »)"))
            : (detail.text || "") + (detail.truncated ? "\n…" : ""))) : null);
  }

  function DescribeTest(props) {
    var d = props.data;
    var _p = useState(props.initialPath || ""), path = _p[0], setPath = _p[1];
    var _r = useState(null), res = _r[0], setRes = _r[1];
    var _b = useState(false), busy = _b[0], setBusy = _b[1];
    useEffect(function () { if (!path && props.initialPath) setPath(props.initialPath); }, [props.initialPath]);
    function run() {
      setBusy(true); setRes(null);
      api("/collections/" + encodeURIComponent(d.name) + "/test", "POST", { path: path })
        .then(setRes).catch(function (e) { props.onError(errText(e)); })
        .then(function () { setBusy(false); });
    }
    return h("div", { className: "flex flex-col gap-2 rounded-md border border-border p-2" },
      h(Field, { label: T("Tester la consigne et le schéma sur une image"), help: HELP.describe_test },
        h("div", { className: "flex gap-2" },
          h("input", { className: inputCls, value: path, placeholder: T("Chemin de l'image"),
            onChange: function (e) { setPath(e.target.value); } }),
          h(Btn, { onClick: run, disabled: busy || !path }, busy ? T("Description…") : T("Tester")))),
      res ? h("div", { className: "flex gap-2" },
        h(Thumb, { path: res.path, sensitive: res.sensitive, display: res.sensitive_display }),
        h("div", { className: "flex min-w-0 flex-1 flex-col gap-1" },
          h("div", { className: "text-xs text-muted-foreground" }, T("{0} · {1} ms · rien n'est indexé", res.model || "?", res.elapsed_ms)),
          h(ValuesList, { fields: d.fields, values: res.values, problems: res.problems }),
          res.model_problems && res.model_problems.length ? h("div", { className: "text-xs text-destructive" },
            T("Écarts relevés à la description : {0}", res.model_problems.join(" ; "))) : null,
          h("pre", { className: "max-h-48 overflow-auto whitespace-pre-wrap rounded bg-muted p-2 text-xs" }, res.raw))) : null);
  }

  // Rapport de qualité d'une collection de photos (contrat du schéma, SPEC v0.17 phase E).
  function QualityReport(props) {
    var q = props.quality, c = props.collection;
    if (!q) return null;
    function addChoice(field, value) {
      if (!env.confirm(T("Ajouter « {0} » aux choix de « {1} » ? Changer le schéma fait redécrire toutes les photos de la collection au prochain passage.", value, field))) return;
      var fields = (c.fields || []).map(function (f) {
        if (f.name !== field) return f;
        return Object.assign({}, f, { values: (f.values || []).concat([value]) });
      });
      api("/collections/" + encodeURIComponent(c.name), "PATCH", { schema: { fields: fields } })
        .then(function () { props.onMessage(T("« {0} » ajouté aux choix de « {1} ».", value, field)); props.onChange(); })
        .catch(function (e) { props.onError(errText(e)); });
    }
    var unknown = Object.keys(q.unknown_values || {});
    return h("div", { className: "flex flex-col gap-1 rounded-md border border-border p-2 text-xs" },
      h("div", { className: "flex items-center gap-1" }, h("strong", null, T("Qualité des descriptions")), h(Help, { text: HELP.quality })),
      h("div", null,
        T("{0} valide(s)", q.valid) + " · " + T("{0} corrigée(s) (valeur hors liste → indéterminé)", q.corrected) + " · " +
        T("{0} écartée(s) après {1} essais", q.rejected, q.max_tries) + " · " + T("{0} à réessayer", q.retrying)),
      q.drift ? h("div", { className: "text-destructive" },
        T("{0} photo(s) décrite(s) avec un ancien schéma ou une ancienne consigne : redécrites au prochain passage.", q.drift)) : null,
      unknown.length ? h("div", { className: "flex flex-col gap-1" },
        h("div", { className: "text-muted-foreground" }, T("Valeurs inconnues les plus fréquentes :")),
        unknown.map(function (field) {
          var values = q.unknown_values[field];
          return h("div", { key: field, className: "flex flex-wrap items-center gap-1" },
            h("span", { className: "font-medium" }, field + " :"),
            Object.keys(values).map(function (v) {
              return h(Chip, { key: v, title: T("Ajouter aux choix"), onClick: function () { addChoice(field, v); } },
                v + " · " + values[v] + " +");
            }));
        })) : null);
  }

  var PAGE = 24;

  function CollectionPreview(props) {
    var c = props.collection;
    var _d = useState(null), data = _d[0], setData = _d[1];
    var _f = useState({ problems: false, field: "", value: null, query: "" }), filter = _f[0], setFilter = _f[1];
    var _o = useState(0), offset = _o[0], setOffset = _o[1];
    var _q = useState(""), q = _q[0], setQ = _q[1];
    var _s = useState(false), showFail = _s[0], setShowFail = _s[1];

    var load = useCallback(function () {
      var params = ["offset=" + offset, "limit=" + PAGE];
      if (filter.problems) params.push("problems=true");
      if (filter.field) { params.push("field=" + encodeURIComponent(filter.field)); params.push("value=" + encodeURIComponent(filter.value || "")); }
      if (filter.query) params.push("query=" + encodeURIComponent(filter.query));
      return api("/collections/" + encodeURIComponent(c.name) + "/preview?" + params.join("&"))
        .then(setData).catch(function (e) { props.onError(errText(e)); });
    }, [c.name, offset, filter]);
    useEffect(function () { load(); }, [load, c.documents, c.running]);

    function setF(patch) { setOffset(0); setFilter(Object.assign({}, filter, patch)); }
    function onFilter(field, value) {
      if (filter.field === field && filter.value === value) setF({ field: "", value: null });
      else setF({ field: field, value: value });
    }
    function redescribe(it) {
      api("/collections/" + encodeURIComponent(c.name) + "/redescribe", "POST", { path: it.path })
        .then(function (r) {
          props.onMessage(r.running ? T("Un passage est déjà en cours.") : T("Nouvelle description de {0} lancée.", it.title || it.path));
        })
        .catch(function (e) { props.onError(errText(e)); });
    }
    if (!data) return h("div", { className: "text-sm" }, T("Chargement…"));
    var issueText = Object.keys(data.issues || {}).map(function (k) { return T("{0} : {1}", issueLabel(k), data.issues[k]); }).join(" · ");
    return h("div", { className: "flex flex-col gap-3 rounded-md bg-muted/40 p-3" },
      h("div", { className: "flex flex-wrap items-center gap-2 text-sm" },
        h("strong", null, T("Aperçu de l'index")), h(Help, { text: HELP.preview }),
        h("span", { className: "text-xs text-muted-foreground" },
          T("{0} élément(s) indexé(s)", data.total) + " · " + T("{0} hors schéma", data.with_problems) +
          (data.failure_count !== undefined ? " · " + T("{0} échec(s) de description", data.failure_count) : "") +
          (issueText ? " — " + issueText : ""))),
      data.quality ? h(QualityReport, { quality: data.quality, collection: c, onMessage: props.onMessage,
        onError: props.onError, onChange: load }) : null,
      h(FieldStats, { data: data, filter: filter, onFilter: onFilter }),
      data.failures && data.failures.length ? h("div", { className: "flex flex-col gap-1" },
        h("button", { type: "button", className: "self-start text-xs text-destructive underline", onClick: function () { setShowFail(!showFail); } },
          showFail ? T("Masquer les échecs") : T("Voir les échecs ({0})", data.failure_count)),
        showFail ? h("ul", { className: "flex flex-col gap-0.5 text-xs" }, data.failures.map(function (f) {
          return h("li", { key: f.path }, h("span", { className: "font-mono" }, f.path), " — ", f.error);
        })) : null) : null,
      data.kind === "photos" ? h(DescribeTest, { data: data, onError: props.onError,
        initialPath: data.items[0] ? data.items[0].path : "" }) : null,
      h("div", { className: "flex flex-wrap items-center gap-2" },
        h("label", { className: "flex items-center gap-1 text-xs" },
          h("input", { type: "checkbox", checked: filter.problems, onChange: function (e) { setF({ problems: e.target.checked }); } }),
          T("Seulement les éléments hors schéma")),
        h("input", { className: inputCls + " w-56", value: q, placeholder: T("Filtrer par titre ou texte"),
          onChange: function (e) { setQ(e.target.value); },
          onKeyDown: function (e) { if (e.key === "Enter") setF({ query: q }); },
          onBlur: function () { if (q !== filter.query) setF({ query: q }); } }),
        filter.field ? h(Chip, { active: true, onClick: function () { setF({ field: "", value: null }); } },
          filter.field + " = " + (filter.value === "" ? T("vide") : filter.value) + " ×") : null,
        h("span", { className: "text-xs text-muted-foreground" }, T("{0} résultat(s)", data.matched))),
      data.items.length === 0 ? h("div", { className: "text-sm text-muted-foreground" }, T("Aucun élément.")) :
        h("div", { className: "grid gap-2 md:grid-cols-2" }, data.items.map(function (it) {
          return h(PreviewItem, { key: it.path || it.id, item: it, data: data, onError: props.onError, onRedescribe: redescribe });
        })),
      data.matched > PAGE ? h("div", { className: "flex items-center gap-2" },
        h(Btn, { disabled: offset === 0, onClick: function () { setOffset(Math.max(0, offset - PAGE)); } }, T("Précédent")),
        h("span", { className: "text-xs text-muted-foreground" }, T("{0}–{1} sur {2}", offset + 1, Math.min(offset + PAGE, data.matched), data.matched)),
        h(Btn, { disabled: offset + PAGE >= data.matched, onClick: function () { setOffset(offset + PAGE); } }, T("Suivant"))) : null);
  }

  function WhooshMemoryPage() {
    var lang = useLang();
    var _l = useState(null), data = _l[0], setData = _l[1];
    var _m = useState(""), message = _m[0], setMessage = _m[1];
    var _e = useState(""), error = _e[0], setError = _e[1];
    var _f = useState(emptyForm()), form = _f[0], setForm = _f[1];
    var types = data && data.types;
    // Schéma proposé dès que la liste des types arrive (formulaire de création encore intact).
    useEffect(function () {
      if (!types) return;
      setForm(function (f) {
        return f.mode === "create" && !f.touched ? Object.assign({}, f, { rows: defaultRows(types, f.kind) }) : f;
      });
    }, [types]);
    var _x = useState({}), limits = _x[0], setLimits = _x[1];
    var _v = useState(""), previewed = _v[0], setPreviewed = _v[1];
    var formRef = useRef(null);
    var _t = useState(_lastTab), tab = _t[0], setTabState = _t[1];
    function setTab(id) { _lastTab = id; setTabState(id); }
    var _o = useState(false), formOpen = _o[0], setFormOpen = _o[1];
    var _q = useState(""), filter = _q[0], setFilter = _q[1];
    var status = useStatus();

    var refresh = useCallback(function () {
      return api("/collections").then(setData).catch(function (e) { setError(errText(e)); });
    }, [lang]);
    useEffect(function () { refresh(); }, [refresh]);
    var running = data && data.collections.some(function (c) { return c.running; });
    useEffect(function () {
      if (!running) return undefined;
      var t = setInterval(refresh, env.pollActive * 2);
      return function () { clearInterval(t); };
    }, [running, refresh]);
    useEffect(function () { return env.onProgress(refresh); }, [refresh]);

    function flash(msg) { setError(""); setMessage(msg); refresh(); }
    function fail(msg) { setMessage(""); setError(msg); }

    function index(c, full) {
      var lim = limits[c.name];
      api("/collections/" + encodeURIComponent(c.name) + "/index", "POST",
        { full: !!full, limit: lim === undefined || lim === "" ? null : Number(lim) })
        .then(function (r) {
          flash(r.running ? T("Un passage est déjà en cours.") : T("Indexation lancée.") +
            (r.notes && r.notes.length ? " " + r.notes.join(" ") : ""));
        })
        .catch(function (e) { fail(errText(e)); });
    }
    function drop(c) {
      if (!env.confirm(T("Supprimer la collection « {0} » et son index ? Les fichiers ne sont pas touchés.", c.name))) return;
      api("/collections/" + encodeURIComponent(c.name) + "?confirm=" + encodeURIComponent(c.name), "DELETE")
        .then(function () { flash(T("Collection supprimée.")); })
        .catch(function (e) { fail(errText(e)); });
    }
    function edit(c) {
      var rows = toRows(c.fields);
      setForm({
        mode: "edit", name: c.name, description: c.description || "", kind: c.kind || "files",
        paths: (c.sources || []).slice(), sourcesOrig: (c.sources || []).slice(),
        extensions: (c.extensions || []).join(" "), rows: rows, json: null, touched: false,
        rowsOrig: JSON.stringify(fromRows(rows)),
        lockedNames: (c.fields || []).map(function (x) { return x.name; }),
        prompt: c.prompt || "", prompt_mode: c.prompt_mode || "complete",
        media: c.media || "images", vision_tool: c.vision_tool || "",
        synonyms: Object.keys(c.synonyms || {}).map(function (k) { return k + ": " + c.synonyms[k].join(", "); }).join("\n"),
        query_bridge: c.query_bridge || "",
        private: !!c.private, limit: "",
        settings: Object.assign({}, VEILLE_DEFAULTS, c.settings || {})
      });
      setFormOpen(true); setTab("overview");
      env.later(function () {
        if (formRef.current && formRef.current.scrollIntoView) {
          formRef.current.scrollIntoView({ behavior: "smooth", block: "start" });
        }
      });
    }

    var list = data ? data.collections : [];
    var st = status.data;
    function count(v) { return v === null || v === undefined ? "—" : String(v); }
    function openNew() {
      setForm(emptyForm(types)); setFormOpen(true);
      env.later(function () { if (formRef.current && formRef.current.scrollIntoView) formRef.current.scrollIntoView({ behavior: "smooth", block: "start" }); });
    }
    var tabs = [["overview", T("Vue d'ensemble")], ["memory", T("Mémoire")], ["sharing", T("Partage & journal")],
      ["settings", T("Réglages")], ["vision", T("Vision")]];
    var nav = h("div", { role: "tablist", "aria-label": T("Vues"), className: "flex flex-wrap gap-2 rounded-md border border-border p-1" },
      tabs.map(function (t) {
        return h(Btn, { key: t[0], role: "tab", "aria-selected": tab === t[0], active: tab === t[0],
          onClick: function () { setTab(t[0]); } }, t[1]);
      }));
    var header = h("div", { className: "flex flex-wrap items-center justify-between gap-2" },
      h("div", null, h("div", { className: "text-lg font-semibold" }, "Whoosh Memory"),
        st && st.versions ? h("div", { className: "flex flex-wrap gap-2 text-xs text-muted-foreground" },
          h("span", null, "whoosh-memory v" + (st.versions.plugin || "?")),
          st.versions.whoosh_ng ? h("span", null, "· whoosh-ng " + st.versions.whoosh_ng) : null,
          st.versions.restart_needed ? h("span", { className: "font-medium text-destructive", role: "alert" },
            T("· v{0} installée : redémarre Hermes pour l'utiliser", st.versions.installed)) : null) : null),
      st && st.vectors && st.vectors.enabled ? h("span", { className: "rounded-full border border-border px-3 py-1 text-xs " +
        (st.vectors.error ? "text-destructive" : "text-muted-foreground"), title: HELP.vectors },
        st.vectors.error ? T("Recherche par le sens indisponible : {0}", st.vectors.error)
          : st.vectors.ready ? T("Recherche par le sens active ({0}, {1} souvenirs)", st.vectors.model, count(st.vectors.done))
            : T("Recherche par le sens : calcul des vecteurs {0} / {1} ; recherche par mots en attendant", count(st.vectors.done), count(st.vectors.total)))
        : null);
    var banners = [
      message ? h("div", { key: "m", className: "rounded bg-muted px-3 py-2 text-sm" }, message) : null,
      error ? h("div", { key: "e", className: "rounded border border-destructive px-3 py-2 text-sm text-destructive" }, error) : null,
      status.error ? h("div", { key: "s", className: "text-sm text-destructive" }, status.error) : null,
      st && st.dependencies && st.dependencies.ok === false
        ? h("div", { key: "d", className: "rounded-md border border-destructive p-3 text-sm text-destructive", role: "alert" },
          h("div", { className: "font-medium" }, T("Dépendance manquante : whoosh-ng")), h("div", null, st.dependencies.message)) : null];

    var content;
    if (tab === "memory") content = h(MemoryTab, { status: status });
    else if (tab === "sharing") {
      content = h("div", { className: "flex flex-wrap items-start gap-4" },
        h("div", { style: { flex: "1 1 420px", minWidth: 0 } }, h(SharingPanel, { version: list.length })),
        h("div", { style: { flex: "2 1 520px", minWidth: 0 } }, h(AccessLogPanel, null)));
    } else if (tab === "settings") content = h(SettingsPanel, { view: "groups", onSaved: refresh });
    else if (tab === "vision") content = h(VisionTab, { collections: list, data: data, onSaved: refresh, onMessage: flash, onError: fail });
    else content = overview();

    function overview() {
      var f = filter.trim().toLowerCase();
      var shownList = list.filter(function (c) {
        return !f || (c.name + " " + (c.description || "")).toLowerCase().indexOf(f) >= 0;
      });
      var docs = list.reduce(function (n, c) { return n + (c.documents || 0); }, 0);
      var facts = st && st.facts;
      var stats = [
        [T("Mémoire"), st ? count(st.indexes.memory) : "…", T("souvenirs"), HELP.idx_memory],
        [T("Faits"), facts && facts.enabled ? count(facts.active || 0) : "—",
          facts && facts.enabled ? T("{0} remplacés · {1} à revoir", facts.superseded || 0, facts.to_review || 0) : T("extraction désactivée"), HELP.facts],
        [T("Entités"), facts && facts.entities != null ? count(facts.entities) : "—",
          facts && facts.entities != null ? T("{0} relation(s)", facts.relations || 0) : T("extraction désactivée"), null],
        [T("Collections"), data ? String(list.length) : "…", T("{0} document(s)", docs), null],
        [T("Skills"), st ? count(st.indexes.skills) : "…", T("documents"), HELP.idx_skills]];
      var recent = st ? st.jobs.filter(function (j) {
        return j.state !== "done" || Date.now() / 1000 - (j.updated_at || 0) < 86400;
      }) : [];
      var cards = shownList.map(function (c) {
        return h("div", { key: c.name, className: "flex flex-col gap-2 rounded-md border border-border p-3" },
          h("div", { className: "flex flex-wrap items-center gap-2" },
            h("strong", null, c.name),
            h(Badge, null, c.kind === "photos" ? T("photos") : c.kind === "veille" ? T("veille")
              : c.kind === "records" ? T("fiches") : T("fichiers")),
            c.private ? h(Badge, null, T("privée")) : null,
            c.running ? h("span", { className: "text-xs font-medium" }, T("en cours")) : null),
          h("div", { className: "text-sm text-muted-foreground" }, c.description),
          h("div", { className: "text-xs text-muted-foreground" }, T("{0} document(s)", c.documents) + " · " + scanText(c)),
          h("div", { className: "break-all font-mono text-xs text-muted-foreground" }, (c.sources || []).join(" · ")),
          c.kind === "veille" && c.top_topics ? h("div", { className: "text-xs" },
            T("Thèmes : {0}", Object.keys(c.top_topics).slice(0, 10).join(", "))) : null,
          c.fields && c.fields.length ? h("div", { className: "text-xs" },
            T("Champs : {0}", c.fields.map(function (x) { return x.name + " (" + T(typeLabel(x.type)) + ")"; }).join(", "))) : null,
          c.semantic_search ? h("div", { className: "text-xs text-muted-foreground" },
            T("Recherche par le sens : enregistrée, active quand whoosh-ng la proposera.")) : null,
          h("div", { className: "flex flex-wrap items-center gap-2" },
            c.kind === "photos" ? h("input", {
              className: inputCls + " w-28", type: "number", min: 0, placeholder: "lot", title: HELP.lot,
              value: limits[c.name] || "",
              onChange: function (e) { var n = Object.assign({}, limits); n[c.name] = e.target.value; setLimits(n); }
            }) : null,
            c.kind === "records" ? null : c.kind === "veille"
              ? h(Btn, { help: HELP.purge, disabled: c.running, onClick: function () { index(c, false); } }, T("Purger les anciennes"))
              : h(Btn, { help: HELP.index, disabled: c.running, onClick: function () { index(c, false); } }, T("Indexer")),
            c.kind !== "veille" && c.kind !== "records" ? h(Btn, { help: HELP.rebuild, disabled: c.running, onClick: function () { index(c, true); } }, T("Tout reconstruire")) : null,
            h(Btn, { help: HELP.preview, active: previewed === c.name,
              onClick: function () { setPreviewed(previewed === c.name ? "" : c.name); } }, T("Aperçu")),
            h(Btn, { help: HELP.edit, onClick: function () { edit(c); } }, T("Modifier")),
            h(Btn, { help: HELP.drop, onClick: function () { drop(c); } }, T("Supprimer"))));
      });
      var previewC = list.filter(function (c) { return c.name === previewed; })[0];
      return h("div", { className: "flex flex-col gap-4" },
        h("div", { className: "grid gap-2", style: { gridTemplateColumns: "repeat(auto-fit, minmax(170px, 1fr))" } },
          stats.map(function (x) {
            return h("div", { key: x[0], className: "rounded-md border border-border p-3", title: x[3] || undefined },
              h("div", { className: "text-xs text-muted-foreground" }, x[0]),
              h("div", { className: "text-2xl font-semibold" }, x[1]),
              h("div", { className: "text-xs text-muted-foreground" }, x[2]));
          })),
        h("div", { className: "flex flex-wrap items-start gap-4" },
          h("div", { className: "flex flex-col gap-3", style: { flex: "999 1 620px", minWidth: 0 } },
            h("div", { className: "flex flex-wrap items-center justify-between gap-2" },
              h("div", { className: "text-base font-semibold" }, T("Collections") + (data ? " · " + list.length : "")),
              h("div", { className: "flex flex-wrap items-center gap-2" },
                list.length > 3 ? h("input", { className: inputCls + " w-44", value: filter, placeholder: T("Filtrer…"),
                  "aria-label": T("Filtrer les collections"), onChange: function (e) { setFilter(e.target.value); } }) : null,
                h(Btn, { onClick: openNew, active: formOpen && form.mode === "create" }, T("+ Nouvelle collection")))),
            formOpen ? h("div", { ref: formRef, className: "flex flex-col gap-2" },
              h(CollectionForm, {
                // Remonté seulement quand on change de collection modifiée : une clé qui suit la
                // saisie du nom remonterait le champ à chaque lettre (perte du focus).
                key: form.mode === "edit" ? "edit:" + form.name : "create",
                form: form, setForm: setForm,
                veilleFields: data && data.veille_fields, types: types, templates: data && data.templates, templatesShared: !!(data && data.templates_shared),
                onMessage: flash,
                onDone: function (msg) { setForm(emptyForm(types)); setFormOpen(false); flash(msg); },
                onError: fail,
                onCancel: function () { setForm(emptyForm(types)); setFormOpen(false); }
              })) : null,
            !data ? h("div", { className: "text-sm" }, T("Chargement…"))
              : !list.length ? h("div", { className: "text-sm text-muted-foreground" }, T("Aucune collection pour l'instant."))
              : h("div", { className: "grid gap-3", style: { gridTemplateColumns: "repeat(auto-fill, minmax(300px, 1fr))" } }, cards),
            previewC ? h("div", { className: "flex flex-col gap-2 rounded-md border border-border p-3" },
              h("div", { className: "flex items-center justify-between gap-2" },
                h("div", { className: "font-medium" }, T("Aperçu de {0}", previewC.name)),
                h(Btn, { onClick: function () { setPreviewed(""); } }, T("Fermer"))),
              h(CollectionPreview, { collection: previewC, onMessage: flash, onError: fail })) : null),
          h("div", { className: "flex flex-col gap-3", style: { flex: "1 1 300px", minWidth: 0 } },
            h(IndexSummary, { status: status }),
            h("div", { className: "flex flex-col gap-2 rounded-md border border-border p-3" },
              h("div", { className: "font-medium" }, T("Activité récente")),
              recent.length ? recent.map(function (j) { return h(ProgressRow, { key: j.job, job: j }); })
                : h("div", { className: "text-xs text-muted-foreground" }, T("Aucune indexation récente."))),
            st && st.codemode ? h(CodemodeLine, { status: st.codemode, onChange: status.load }) : null)));
    }

    return h("div", { className: "flex flex-col gap-4" }, header, nav, banners, content);
  }

  var _lastTab = "overview";  // onglet gardé quand on change d'agent (la page est remontée)

  // Index internes : nombre de documents, vecteurs, faits, skills (colonne de la vue d'ensemble).
  function IndexSummary(props) {
    var st = props.status.data, load = props.status.load;
    var _k = useState(""), skillsMsg = _k[0], setSkillsMsg = _k[1];
    function count(v) { return v === null || v === undefined ? "—" : String(v); }
    function indexSkills(full) {
      setSkillsMsg("");
      api("/skills/index", "POST", { full: !!full })
        .then(function (r) { setSkillsMsg(r.running ? T("Un passage est déjà en cours.") : ""); load(); })
        .catch(function (e) { setSkillsMsg(errText(e)); });
    }
    if (!st) return h("div", { className: "rounded-md border border-border p-3 text-sm" }, T("Chargement…"));
    function docs(v) { return v === null || v === undefined ? "—" : T("{0} documents", v); }
    var rows = [[T("Mémoire"), docs(st.indexes.memory), HELP.idx_memory],
      [T("Skills"), docs(st.indexes.skills), HELP.idx_skills],
      [T("Veille"), docs(st.indexes.veille), HELP.idx_veille]];
    if (st.vectors && st.vectors.enabled) {
      rows.push([T("Vecteurs"), st.vectors.error ? T("indisponibles") : (st.vectors.model || "") + " · " + count(st.vectors.done) + " / " + count(st.vectors.total), HELP.vectors]);
    }
    if (st.facts && st.facts.last_consolidation) {
      rows.push([T("Dernière consolidation"), new Date(st.facts.last_consolidation * 1000).toLocaleString(), HELP.facts]);
    }
    var ix = st.memory && st.memory.index;
    if (ix && ix.disk_bytes !== undefined) rows.push([T("Taille de l'index"), fmtBytes(ix.disk_bytes), null]);
    return h("div", { className: "flex flex-col gap-2 rounded-md border border-border p-3" },
      h("div", { className: "flex items-center font-medium" }, T("Index internes"), h(Help, { text: HELP.indexing })),
      rows.map(function (r) {
        return h("div", { key: r[0], className: "flex justify-between gap-2 border-b border-border py-1 text-sm", title: r[2] || undefined },
          h("span", null, r[0]), h("span", { className: "text-muted-foreground" }, r[1]));
      }),
      h("div", { className: "flex flex-wrap gap-2" },
        h(Btn, { help: HELP.skills_update, onClick: function () { indexSkills(false); } }, T("Mettre à jour les skills")),
        h(Btn, { help: HELP.skills_rebuild, onClick: function () { indexSkills(true); } }, T("Reconstruire"))),
      skillsMsg ? h("div", { className: "text-xs text-muted-foreground" }, skillsMsg) : null);
  }

  // Onglet Mémoire : un panneau à la fois.
  function MemoryTab(props) {
    var st = props.status.data;
    var _p = useState("explorer"), pane = _p[0], setPane = _p[1];
    var panes = [["explorer", T("Explorateur")], ["graph", T("Graphe")], ["sessions", T("Conversations")],
      ["recall", T("Tester le rappel")], ["notes", T("Notes de travail")], ["hermes", T("Mémoire de Hermes")]];
    var body = pane === "graph" ? h(MemoryGraph, null) : pane === "sessions" ? h(SessionsPanel, null)
      : pane === "recall" ? h(RecallTest, null) : pane === "notes" ? h(WorkNotesPanel, null)
      : pane === "hermes" ? (st && st.memory ? h(MemoryDetail, { detail: st.memory, onChange: props.status.load }) : T("Chargement…"))
      : h(MemoryExplorer, null);
    return h("div", { className: "flex flex-col gap-3" },
      h("div", { className: "flex flex-wrap gap-2" }, panes.map(function (x) {
        return h(Btn, { key: x[0], active: pane === x[0], onClick: function () { setPane(x[0]); } }, x[1]);
      })),
      body);
  }

  // Onglet Vision : état du modèle, réglages en sous-onglets, test sur une image.
  function VisionTab(props) {
    var data = props.data;
    var photos = (props.collections || []).filter(function (c) { return c.kind === "photos"; });
    var _c = useState(""), chosen = _c[0], setChosen = _c[1];
    var _r = useState(null), request = _r[0], setRequest = _r[1];
    var coll = photos.filter(function (c) { return c.name === chosen; })[0] || photos[0];
    var backendLabel = { none: T("aucun"), hermes: T("vision de Hermes"), mcp: T("serveur MCP"), openai: T("API compatible OpenAI") };
    var extra = { id: "test", title: T("Tester"), render: function () {
      if (!coll) return h("div", { className: "rounded-md border border-border p-4 text-sm text-muted-foreground" },
        T("Crée d'abord une collection de photos : le test utilise sa consigne et ses champs."));
      return h("div", { className: "flex flex-col gap-2 rounded-md border border-border p-4" },
        h(Field, { label: T("Collection de photos"), help: HELP.describe_test },
          h("select", { className: inputCls, value: coll.name, onChange: function (e) { setChosen(e.target.value); } },
            photos.map(function (c) { return h("option", { key: c.name, value: c.name }, c.name); }))),
        h(DescribeTest, { key: coll.name, data: coll, onError: props.onError }));
    } };
    return h("div", { className: "flex flex-col gap-3" },
      data ? h("div", { className: "flex flex-wrap items-center justify-between gap-2 rounded-md border border-border p-3" },
        h("div", null,
          h("div", { className: "font-medium" }, T("Modèle de vision : {0}", backendLabel[data.vision_backend] || data.vision_backend)),
          h("div", { className: "text-xs text-muted-foreground" },
            T("lot par défaut : {0} images", data.photos_batch_size) + " · " + T("{0} collection(s) de photos", photos.length))),
        h(Btn, { onClick: function () { setRequest({ id: "test", n: Date.now() }); } }, T("Tester sur une image"))) : null,
      h(SettingsPanel, { view: "vision", onSaved: props.onSaved, extraTab: extra, requestTab: request }));
  }

  // -- agent (profil Hermes) dont la page montre les données ---------------------
  // env.profiles (Webapp / Desktop) : list() -> Promise<[{name, label}]>, useCurrent() (hook),
  // set(name). Le contenu est remonté à chaque changement d'agent (clé = profil).
  function AgentPicker() {
    var p = env.profiles;
    var current = p.useCurrent();
    var _l = useState([]), list = _l[0], setList = _l[1];
    useEffect(function () { p.list().then(setList).catch(function () {}); }, []);
    var options = list.slice();
    if (current && !options.some(function (o) { return o.name === current; })) {
      options.unshift({ name: current, label: current });
    }
    return h("div", { className: "flex flex-wrap items-center gap-2 text-sm" },
      h("span", { className: "font-medium" }, T("Agent")), h(Help, { text: HELP.agent }),
      h("div", { className: "w-72" },
        h("select", { className: inputCls, value: current, "aria-label": T("Agent"),
          onChange: function (e) { p.set(e.target.value); } },
          options.map(function (o) { return h("option", { key: o.name, value: o.name }, o.label || o.name); }))));
  }

  function withAgent(Inner) {
    return function AgentScoped(props) {
      useLang();
      if (!env.profiles) return h(Inner, props);
      var current = env.profiles.useCurrent();
      return h("div", { className: "flex flex-col gap-4" },
        h(AgentPicker, null),
        h(Inner, Object.assign({ key: current || "-" }, props)));
    };
  }

  return { Page: withAgent(WhooshMemoryPage), Indexing: IndexingPanel };
}

// -- agent choisi --------------------------------------------------------------------
// La page n'est pas une conversation : sans chat au premier plan, ctx.rest viserait l'agent
// « général » de la fenêtre. L'agent est donc choisi sur la page (par défaut celui de la
// conversation en cours, choix retenu) et envoyé explicitement : un ?profile= déjà présent
// dans le chemin l'emporte sur la portée ambiante (Desktop comme Webapp).
const PROFILE_KEY = 'whoosh-memory.profile'
const profileListeners = new Set()
let chosenProfile = readStoredProfile()

function readStoredProfile() {
  try {
    return window.localStorage.getItem(PROFILE_KEY) || ''
  } catch {
    return ''
  }
}

function focusedProfile() {
  try {
    return (host.state && host.state.profile && host.state.profile.get()) || ''
  } catch {
    return ''
  }
}

function currentProfile() {
  return chosenProfile || focusedProfile()
}

function setProfile(name) {
  chosenProfile = name || ''
  try {
    window.localStorage.setItem(PROFILE_KEY, chosenProfile)
  } catch {
    // stockage indisponible : le choix vaut pour cette session
  }
  profileListeners.forEach(fn => fn())
}

function useCurrentProfile() {
  const [, bump] = React.useState(0)
  React.useEffect(() => {
    const fn = () => bump(n => n + 1)
    profileListeners.add(fn)
    return () => profileListeners.delete(fn)
  }, [])
  return currentProfile()
}

function withProfile(path) {
  const profile = currentProfile()
  if (!profile) return path
  return path + (path.includes('?') ? '&' : '?') + 'profile=' + encodeURIComponent(profile)
}

const profiles = {
  list() {
    return Promise.resolve(host.profiles.list()).then(rows =>
      (Array.isArray(rows) ? rows : (rows && rows.profiles) || []).map(p => ({
        name: p.name,
        label: p.display_name || p.bot_title || p.name
      }))
    )
  },
  useCurrent: useCurrentProfile,
  set: setProfile
}

function makeUI(ctx) {
  return createWhooshMemoryUI({
    React,
    h,
    components: { Card, CardHeader, CardTitle, CardContent, Badge: SmallBadge },
    messages: WM_EN,
    useLang,
    button(props, active, children) {
      const p = { ...props, size: 'sm', variant: active ? 'secondary' : 'outline' }
      delete p.className
      return React.createElement(Button, p, children)
    },
    api(path, method, body) {
      const opts = { method: method || 'GET' }
      if (body !== undefined) opts.body = body
      return ctx.rest(withProfile(path), opts)
    },
    profiles,
    thumb(path) {
      return ctx
        .rest(withProfile('/thumb.json?path=' + encodeURIComponent(path)))
        .then(r => (r && r.data_url ? { url: r.data_url } : null))
    },
    confirm: text => window.confirm(text),
    later: fn => ctx.setTimeout(fn, 50),
    onProgress(fn) {
      let timer = null
      const off = ctx.onEvent('plugin.' + PLUGIN_ID + '.progress', () => {
        if (timer) return
        timer = ctx.setTimeout(() => {
          timer = null
          fn()
        }, 400)
      })
      return () => {
        if (timer) timer()
        off()
      }
    },
    pollActive: 3000,
    pollIdle: 15000,
    liveText: 'Mise à jour en direct pendant un travail (relevé toutes les 3 s en secours).',
    // Tous les réglages sont dans les onglets Réglages et Vision de la page.
    settingsWhere: "l’onglet « Réglages » de la page Whoosh Memory"
  })
}

function Shell(props) {
  return h('div', {
    style: { height: '100%', overflow: 'auto', boxSizing: 'border-box', padding: '1rem 1.25rem' }
  }, h('div', { style: { maxWidth: '64rem', margin: '0 auto' } }, props.children))
}

export default {
  id: PLUGIN_ID,
  name: 'Whoosh Memory',
  register(ctx) {
    const pageUI = makeUI(ctx)

    ctx.registerMany([
      {
        id: 'page',
        area: ROUTES_AREA,
        data: { path: PAGE },
        render: () => h(Shell, null, h(pageUI.Page, null))
      },
      {
        id: 'nav',
        area: SIDEBAR_NAV_AREA,
        data: { path: PAGE, label: 'Whoosh Memory', codicon: 'database' }
      }
    ])
  }
}
