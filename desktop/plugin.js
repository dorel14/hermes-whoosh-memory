// Page « Whoosh Memory » du Webapp et de Hermes Desktop (Desktop Plugin SDK).
// Module chargé tel quel par Hermes : pas de JSX, seuls @hermes/plugin-sdk et react/jsx-runtime
// sont importés. Fichier généré par scripts/build_ui.py à partir de ui/desktop.js et ui/core.js :
// ne pas l'éditer.
//
// - page /whoosh-memory et bouton dans la barre latérale : indexations, collections, navigateur
//   de dossiers du serveur ;
// - Paramètres › Plugins › Whoosh Memory : modèle de vision et règles des collections ;
// - les données viennent de dashboard/plugin_api.py par ctx.rest (profil de l'agent actif) ;
// - l'avancement arrive par l'évènement plugin.whoosh-memory.progress, avec un relevé régulier
//   en secours.
import { Badge, Button, ROUTES_AREA, SIDEBAR_NAV_AREA, host, pluginSettingsHref } from '@hermes/plugin-sdk'
import * as React from 'react'

const PLUGIN_ID = 'whoosh-memory'
const PAGE = '/whoosh-memory'
const SETTINGS_PAGE = 'settings'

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

const FIELD = {
  width: '100%',
  boxSizing: 'border-box',
  border: '1px solid ' + STROKE,
  borderRadius: '4px',
  background: 'var(--ui-bg-input, transparent)',
  color: 'var(--ui-text-primary)',
  padding: '0.375rem 0.5rem',
  fontSize: '0.8125rem'
}

function h(type, props, ...children) {
  if (typeof type === 'string' && props) {
    const next = { ...props }
    let style = props.className ? toStyle(props.className) : {}
    if (type === 'input' || type === 'select' || type === 'textarea') {
      if (props.type !== 'checkbox') style = { ...FIELD, ...style }
    }
    if (type === 'button' && !props.style) style = { cursor: 'pointer', background: 'transparent', color: 'inherit', ...style }
    delete next.className
    next.style = { ...style, ...(props.style || {}) }
    return React.createElement(type, next, ...children)
  }
  return React.createElement(type, props, ...children)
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

// Interface whoosh-memory partagée entre l'onglet de l'ancien dashboard (dashboard/dist/index.js)
// et la page du Webapp / Hermes Desktop (desktop/plugin.js). Source unique : scripts/build_ui.py
// insère ce fichier dans les deux enveloppes (ui/dashboard.js, ui/desktop.js). Ne pas éditer les
// fichiers générés.
//
// env : React, h (createElement), components {Card, CardHeader, CardTitle, CardContent, Badge},
// button(props, active, children), api(path, method, body) -> Promise<JSON>,
// thumb(path) -> Promise<{url, release?} | null>, confirm(text), later(fn), onProgress(fn) -> dispose,
// pollActive / pollIdle (ms), liveText, settingsWhere, inlineSettings, openSettings?.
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

  var EXAMPLE_SCHEMA = JSON.stringify({
    contexte: "cabine / extérieur / lit / etc.",
    tenue: "description de la tenue",
    niveau: "soft / suggestif / sensuel / nsfw",
    pose: "assise, debout, allongée…",
    details: "accessoires, lumière, couleurs",
    mots_cles: ["hiver", "selfie"],
    description_courte: "une phrase"
  }, null, 2);

  var inputCls = "w-full rounded-md border border-border bg-background px-3 py-2 text-sm";
  var labelCls = "text-xs font-medium text-muted-foreground";

  var api = env.api;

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
        type: "button", "aria-label": "Aide", "aria-expanded": open,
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

  var HELP = {
    name: "Identifiant de la collection, utilisé par l'agent (whoosh_collection_search, collections=[...]). Ne peut plus être changé ensuite.",
    kind: "Photos : chaque image est envoyée au modèle de vision, qui remplit les champs ci-dessous ; la fiche est ensuite indexée. Fichiers : le texte des documents est indexé tel quel.",
    private: "Une collection privée n'est visible que des admins et des agents autorisés (cron, sous-agents). Les autres utilisateurs ne la voient pas et ne peuvent pas y chercher.",
    description: "Affichée à l'agent dans son prompt : c'est elle qui lui dit quand chercher dans cette collection. Dis quoi et quand.",
    paths: "Dossiers du serveur à indexer, sous-dossiers compris. Seuls HERMES_HOME et les racines de collections_allowed_roots sont accessibles ; en Docker, le dossier de l'hôte doit être monté dans le conteneur.",
    extensions: "Limite l'indexation à ces extensions. Vide : toutes les images (photos) ou tous les formats lisibles (fichiers). Les fichiers sensibles (.env, clés…) ne sont jamais indexés.",
    schema: "Les informations que le modèle doit relever sur chaque photo. Donne une fiche d'exemple : « a / b / c » devient une liste de choix (filtrable exactement), une liste devient des mots-clés, un autre texte devient un champ libre et sert d'indication au modèle. filename et path sont remplis automatiquement.",
    prompt: "Texte ajouté à la consigne envoyée au modèle de vision : qui est sur les photos, langue, style, ce qu'il faut ignorer. Pour un serveur MCP, il faut aussi régler « Argument consigne » dans la configuration, sinon la consigne n'est pas transmise.",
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
    indexing: "Avancement des indexations en arrière-plan : index des skills (au démarrage et quand un skill change), scans des collections et descriptions de photos, qu'ils soient lancés ici, par l'agent ou par une tâche cron. " + env.liveText,
    progress_row: "Barre : éléments traités sur le total de ce passage. « reste ≈ » est une estimation d'après la vitesse actuelle. « interrompu » : la tâche ne donne plus de nouvelles (redémarrage de la passerelle…) ; relance l'indexation, le travail déjà fait est conservé.",
    idx_memory: "Conversations et entrées MEMORY.md / USER.md indexées (morceaux de texte).",
    idx_skills: "Morceaux de skills indexés (SKILL.md et annexes), utilisés par whoosh_skill_search.",
    idx_veille: "Articles de veille enregistrés par l'agent (whoosh_veille_add).",
    backend: "Le modèle de vision se règle dans " + env.settingsWhere + " : Hermes, serveur MCP (ex. moondream) ou API compatible OpenAI.",
    purge: "Supprime les fiches plus anciennes que l'âge maximal de la collection (fait aussi au démarrage de l'agent).",
    settings: "Réglages propres à whoosh-memory : modèle de vision des photos et règles des collections. Les réglages de la mémoire elle-même (rappel, skills, admins) restent dans Configuration › Mémoire. Les scans lancés ici les appliquent tout de suite ; l'agent les prend à sa prochaine session.",
    secret_clear: "Supprime le secret du .env du profil."
  };

  function scanText(c) {
    var s = c.last_scan;
    if (c.running) return "indexation en cours…";
    if (!s && c.kind === "veille") return "dernière fiche : " + (c.last_collected || "—");
    if (!s) return "jamais indexée";
    if (s.error) return "erreur : " + s.error;
    if (c.kind === "veille") {
      return "dernière fiche : " + (c.last_collected || "—") + (s.purged ? " · " + s.purged + " purgée(s)" : "");
    }
    if (c.kind === "photos") {
      return (s.described || 0) + " décrites, " + (s.cached || 0) + " en cache, " +
        (s.pending || 0) + " en attente, " + (s.errors || 0) + " erreurs";
    }
    return (s.indexed || 0) + " indexés, " + (s.errors || 0) + " erreurs";
  }

  // -- parcours des dossiers --------------------------------------------------

  function Thumb(props) {
    var _s = useState(null), url = _s[0], setUrl = _s[1];
    useEffect(function () {
      var live = true, release = null;
      env.thumb(props.path).then(function (r) {
        if (!r) return;
        if (!live) { if (r.release) r.release(); return; }
        release = r.release || null;
        setUrl(r.url);
      }).catch(function () {});
      return function () { live = false; if (release) release(); };
    }, [props.path]);
    return h("div", { className: "h-24 w-24 overflow-hidden rounded border border-border bg-muted" },
      url ? h("img", { src: url, className: "h-full w-full object-cover", alt: "" }) : null);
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

    if (!data) return h("div", { className: "text-sm" }, error || "Chargement…");
    var atRoots = !data.path;
    return h("div", { className: "flex flex-col gap-3 rounded-md border border-border p-3" },
      h("div", { className: "flex flex-wrap items-center gap-2" },
        h(Btn, { help: HELP.browse_roots, onClick: function () { load(""); } }, "Racines"),
        data.parent ? h(Btn, { help: HELP.browse_parent, onClick: function () { load(data.parent); } }, "↑ Parent") : null,
        h("input", {
          className: inputCls + " flex-1 font-mono", value: typed,
          placeholder: "Chemin du dossier",
          onChange: function (e) { setTyped(e.target.value); },
          onKeyDown: function (e) { if (e.key === "Enter") load(typed); }
        }),
        h(Btn, { help: HELP.browse_go, onClick: function () { load(typed); } }, "Aller")),
      error ? h("div", { className: "text-sm text-destructive" }, error) : null,
      !atRoots ? h("div", { className: "flex flex-wrap items-center gap-2 text-sm" },
        h("span", null, data.images + " image(s) dans ce dossier"),
        data.images ? h(Btn, { help: HELP.browse_preview, onClick: function () { setPreview(!preview); } },
          preview ? "Masquer l'aperçu" : "Aperçu") : null,
        h(Btn, { help: HELP.browse_pick, onClick: function () { props.onPick(data.path); } },
          "Choisir ce dossier")) : h("div", { className: "text-xs text-muted-foreground" },
        "Racines autorisées (HERMES_HOME et collections_allowed_roots)."),
      preview ? h("div", { className: "flex flex-wrap gap-2" }, data.sample.slice(0, 8).map(function (n) {
        return h(Thumb, { key: n, path: data.path + "/" + n });
      })) : null,
      h("div", { className: "max-h-72 overflow-auto rounded border border-border" },
        data.dirs.length === 0 ? h("div", { className: "p-2 text-sm text-muted-foreground" }, "Aucun sous-dossier") : null,
        data.dirs.map(function (d) {
          return h("button", {
            type: "button", key: d.path,
            className: "flex w-full items-center gap-2 border-b border-border px-3 py-1.5 text-left text-sm hover:bg-muted",
            onClick: function () { load(d.path); }
          }, "📁 ", d.name);
        })),
      h("div", { className: "flex justify-end" },
        h(Btn, { help: "Fermer le navigateur de dossiers.", onClick: props.onClose }, "Fermer")));
  }

  // -- formulaire -------------------------------------------------------------

  function schemaToText(fields) {
    var out = {};
    (fields || []).forEach(function (f) {
      var spec = { type: f.type };
      if (f.values) spec.values = f.values;
      if (f.description) spec.description = f.description;
      out[f.name] = spec;
    });
    return JSON.stringify(out, null, 2);
  }

  function emptyForm() {
    return {
      mode: "create", name: "", description: "", kind: "photos", paths: [], extensions: "",
      schema: EXAMPLE_SCHEMA, schemaOrig: "", prompt: "", prompt_mode: "complete",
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
      return h(Field, { key: f.key, label: f.label, help: f.help },
        f.type === "boolean"
          ? h("label", { className: "flex items-center gap-2 py-2 text-sm" },
              h("input", { type: "checkbox", checked: !!s[f.key], onChange: function (e) { set(f.key, e.target.checked); } }),
              s[f.key] ? "activé" : "désactivé")
          : h("input", { className: inputCls, type: "number", min: 0, value: s[f.key],
              onChange: function (e) { set(f.key, e.target.value === "" ? "" : Number(e.target.value)); } }));
    }));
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

    function submit() {
      var schema = null;
      if (f.kind === "photos") {
        try { schema = JSON.parse(f.schema); } catch (e) {
          props.onError("Champs : JSON invalide (" + e.message + ")"); return;
        }
      }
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
          if (f.schema !== f.schemaOrig) body.photo_schema = schema;
        }
        if (f.kind === "veille") {
          body = { description: f.description, private: f.private, settings: f.settings };
        }
        req = api("/collections/" + encodeURIComponent(f.name), "PATCH", body);
      } else {
        req = api("/collections", "POST", {
          name: f.name, description: f.description, kind: f.kind,
          paths: f.kind === "veille" ? [] : f.paths,
          extensions: f.kind === "veille" ? null : exts, photo_schema: schema, prompt: f.prompt,
          prompt_mode: f.prompt_mode, private: f.private,
          settings: f.kind === "veille" ? f.settings : null
        }).then(function () {
          if (f.kind === "veille") return null;
          return api("/collections/" + encodeURIComponent(f.name.trim().toLowerCase()) + "/index", "POST",
            { limit: f.limit === "" ? null : Number(f.limit) });
        });
      }
      req.then(function () {
        props.onDone(edit ? "Collection mise à jour." : f.kind === "veille" ? "Collection de veille créée."
          : "Collection créée, indexation lancée.");
      })
        .catch(function (e) { props.onError(errText(e)); })
        .then(function () { setBusy(false); });
    }

    return h(Card, null,
      h(CardHeader, null, h(CardTitle, null, edit ? "Modifier « " + f.name + " »" : "Nouvelle collection")),
      h(CardContent, { className: "flex flex-col gap-4" },
        h("div", { className: "grid gap-4 md:grid-cols-3" },
          h(Field, { label: "Nom", hint: "minuscules, chiffres, - ou _", help: HELP.name },
            h("input", { className: inputCls, value: f.name, disabled: edit, onChange: upd("name"),
              placeholder: "photos-lina" })),
          h(Field, { label: "Type", help: HELP.kind },
            h("select", { className: inputCls, value: f.kind, disabled: edit, onChange: upd("kind") },
              h("option", { value: "photos" }, "Photos décrites par le modèle de vision"),
              h("option", { value: "files" }, "Fichiers (PDF, DOCX, Markdown, texte)"),
              h("option", { value: "veille" }, "Veille (sources web enregistrées par l'agent)"))),
          h(Field, { label: "Visibilité", help: HELP.private },
            h("label", { className: "flex items-center gap-2 py-2 text-sm" },
              h("input", { type: "checkbox", checked: f.private, onChange: upd("private") }),
              "Privée (admins et agents autorisés)"))),
        h(Field, { label: "Description", hint: "dit à l'agent quand chercher ici", help: HELP.description },
          h("input", { className: inputCls, value: f.description, onChange: upd("description"),
            placeholder: "Photos de Lina (agent IA) : tenues, lieux, ambiance" })),
        f.kind === "veille" ? h(React.Fragment, null,
          h("div", { className: "text-xs text-muted-foreground" },
            "Pas de dossier : l'agent (souvent une tâche cron) y enregistre ses sources avec whoosh_veille_add."),
          h(VeilleSettings, { settings: f.settings, onChange: upd("settings") })) : null,
        f.kind !== "veille" ? h(Field, { label: "Dossiers", help: HELP.paths },
          h("div", { className: "flex flex-wrap items-center gap-2" },
            f.paths.map(function (p) {
              return h("span", { key: p, className: "flex items-center gap-1 rounded bg-muted px-2 py-1 font-mono text-xs" },
                p, h("button", { type: "button", className: "ml-1", onClick: function () { removePath(p); } }, "✕"));
            }),
            h(Btn, { help: HELP.browse_open, onClick: function () { setBrowsing(!browsing); } },
              browsing ? "Fermer le navigateur" : "Parcourir le serveur…"))) : null,
        browsing ? h(FolderBrowser, { start: f.paths[f.paths.length - 1] || "", onPick: addPath,
          onClose: function () { setBrowsing(false); } }) : null,
        f.kind !== "veille" ? h(Field, { label: "Extensions (facultatif)", help: HELP.extensions,
          hint: f.kind === "photos" ? "défaut : jpg jpeg png webp gif bmp tif tiff heic" : "ex. .pdf .docx .md" },
          h("input", { className: inputCls, value: f.extensions, onChange: upd("extensions") })) : null,
        f.kind === "photos" ? h(React.Fragment, null,
          h(Field, { label: "Champs à remplir pour chaque photo (JSON)", help: HELP.schema,
            hint: "« a / b / c » = liste de choix ; liste = mots-clés ; autre texte = champ libre (« etc. » garde la liste ouverte). Ajouter un champ est possible ensuite, changer son type non." },
            h("textarea", { className: inputCls + " font-mono", rows: 10, value: f.schema, onChange: upd("schema") })),
          h(Field, { label: "Consigne pour le modèle de vision (facultatif)", help: HELP.prompt,
            hint: "Contexte ou style attendu. {champs} est remplacé par la liste des champs. Changer la consigne relance les descriptions." },
            h("textarea", { className: inputCls, rows: 4, value: f.prompt, onChange: upd("prompt"),
              placeholder: "La personne sur les photos est Lina, un personnage IA. Décris en français, sans juger." })),
          h("div", { className: "grid gap-4 md:grid-cols-2" },
            h(Field, { label: "Utilisation de la consigne", help: HELP.prompt_mode },
              h("select", { className: inputCls, value: f.prompt_mode, onChange: upd("prompt_mode") },
                h("option", { value: "complete" }, "Ajoutée avant les consignes des champs (modèle qui répond en JSON)"),
                h("option", { value: "replace" }, "Envoyée seule (petit modèle type moondream, texte libre)"))),
            !edit ? h(Field, { label: "Images à décrire au premier passage", hint: "vide : réglage photos_batch_size", help: HELP.limit },
              h("input", { className: inputCls, type: "number", min: 0, value: f.limit, onChange: upd("limit") })) : null))
          : null,
        h("div", { className: "flex justify-end gap-2" },
          edit ? h(Btn, { help: "Abandonner les modifications.", onClick: props.onCancel }, "Annuler") : null,
          h(Btn, { help: edit ? HELP.save : HELP.create, disabled: busy, onClick: submit },
            busy ? "…" : edit ? "Enregistrer" : f.kind === "veille" ? "Créer" : "Créer et indexer"))));
  }

  // -- avancement des indexations -------------------------------------------

  function duration(sec) {
    sec = Math.max(0, Math.round(sec));
    if (sec < 60) return sec + " s";
    if (sec < 3600) return Math.floor(sec / 60) + " min " + (sec % 60) + " s";
    return Math.floor(sec / 3600) + " h " + Math.floor((sec % 3600) / 60) + " min";
  }

  function resultText(job) {
    var r = job.result || {};
    var parts = [];
    ["indexed", "described", "cached", "pending", "removed", "errors"].forEach(function (k) {
      if (r[k]) parts.push(r[k] + " " + ({ indexed: "indexé(s)", described: "décrite(s)", cached: "en cache",
        pending: "en attente", removed: "retiré(s)", errors: "erreur(s)" })[k]);
    });
    return parts.length ? parts.join(", ") : "rien à faire";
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
    var status = j.state === "running" ? done + " / " + total + " " + (j.unit || "") +
        (eta !== null ? " · reste ≈ " + duration(eta) : "") +
        (j.current ? " · " + j.current : "")
      : j.state === "done" ? "terminé il y a " + duration(now - (j.updated_at || now)) + " · " + resultText(j) +
        " · durée " + duration(elapsed)
      : j.state === "stale" ? "interrompu (plus de nouvelles depuis " + duration(now - (j.updated_at || now)) + ") à " + done + " / " + total
      : "erreur : " + (j.error || "inconnue");
    return h("div", { className: "flex flex-col gap-1", title: HELP.progress_row },
      h("div", { className: "flex items-center justify-between gap-2 text-sm" },
        h("span", { className: "font-medium" }, j.label || j.job),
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

  function IndexingPanel() {
    var _s = useState(null), data = _s[0], setData = _s[1];
    var _e = useState(""), error = _e[0], setError = _e[1];
    var load = useCallback(function () {
      return api("/status").then(function (d) { setData(d); setError(""); })
        .catch(function (e) { setError(errText(e)); });
    }, []);
    var active = data && data.jobs.some(function (j) { return j.state === "running"; });
    useEffect(function () {
      load();
      var t = setInterval(load, active ? env.pollActive : env.pollIdle);
      return function () { clearInterval(t); };
    }, [load, active]);
    useEffect(function () { return env.onProgress(load); }, [load]);
    var recent = data ? data.jobs.filter(function (j) {
      return j.state !== "done" || Date.now() / 1000 - (j.updated_at || 0) < 86400;
    }) : [];
    function count(v) { return v === null || v === undefined ? "—" : String(v); }
    return h(Card, null,
      h(CardHeader, null, h(CardTitle, { className: "flex items-center" }, "Indexations",
        h(Help, { text: HELP.indexing }))),
      h(CardContent, { className: "flex flex-col gap-4" },
        error ? h("div", { className: "text-sm text-destructive" }, error) : null,
        data ? h("div", { className: "grid grid-cols-3 gap-2 text-center" },
          [["Mémoire", data.indexes.memory, HELP.idx_memory], ["Skills", data.indexes.skills, HELP.idx_skills],
            ["Veille", data.indexes.veille, HELP.idx_veille]].map(function (x) {
            return h("div", { key: x[0], className: "rounded-md border border-border p-2", title: x[2] },
              h("div", { className: "text-lg font-semibold" }, count(x[1])),
              h("div", { className: "text-xs text-muted-foreground" }, x[0] + " (documents)"));
          })) : h("div", { className: "text-sm" }, "Chargement…"),
        recent.length ? recent.map(function (j) { return h(ProgressRow, { key: j.job, job: j }); })
          : data ? h("div", { className: "text-xs text-muted-foreground" }, "Aucune indexation récente.") : null,
        data && data.codemode ? h(CodemodeLine, { status: data.codemode, onChange: load }) : null));
  }

  function CodemodeLine(props) {
    var s = props.status;
    var _b = useState(""), msg = _b[0], setMsg = _b[1];
    function connect() {
      api("/codemode/connect", "POST", {})
        .then(function () { setMsg("Outils ajoutés à codemode."); props.onChange(); })
        .catch(function (e) { setMsg(errText(e)); });
    }
    var text, action = null;
    if (s.enabled && s.restart_required) {
      text = "Code mode : activé dans la configuration, redémarrage nécessaire. " + (s.hint || "");
    } else if (s.enabled && (!s.missing || s.missing.length === 0)) {
      text = "Code mode : activé, outils whoosh-memory disponibles dans les scripts (" + s.tools.join(", ") + ").";
    } else if (s.enabled) {
      text = "Code mode : activé, mais il manque " + s.missing.join(", ") + " dans extra_tools.";
      action = h(Btn, { help: HELP.codemode_connect, onClick: connect }, "Ajouter les outils");
    } else {
      text = "Code mode : " + (s.installed ? "installé mais désactivé" : "non installé") + " — mode normal. " + (s.hint || "");
    }
    return h("div", { className: "flex flex-col gap-1 rounded-md border border-border p-2 text-xs" },
      h("div", { className: "flex flex-wrap items-center gap-2" },
        h("span", { className: "font-medium" }, "Économie de tokens"), h(Help, { text: HELP.codemode }), action),
      h("div", { className: "text-muted-foreground" }, text),
      msg ? h("div", null, msg) : null);
  }

  // -- réglages de l'onglet ----------------------------------------------------

  function fieldVisible(field, values) {
    var when = field.when;
    if (!when) return true;
    return Object.keys(when).every(function (k) { return String(values[k]) === String(when[k]); });
  }

  function SettingField(props) {
    var f = props.field, v = props.value;
    var label = f.label || f.key;
    if (f.secret) {
      return h(Field, { label: label, help: f.description || "Secret rangé dans le .env du profil par Hermes ; jamais affiché ici.",
        hint: props.secretSet ? "défini (laisser vide pour le garder)" : "non défini" },
        h("div", { className: "flex gap-2" },
          h("input", { className: inputCls, type: "password", autoComplete: "new-password", value: v || "",
            placeholder: props.secretSet ? "••••••••" : "", onChange: function (e) { props.onChange(e.target.value); } }),
          props.secretSet ? h(Btn, { help: HELP.secret_clear, onClick: props.onClear }, "Effacer") : null));
    }
    var control;
    if (f.choices) {
      control = h("select", { className: inputCls, value: v === undefined || v === null ? "" : String(v),
        onChange: function (e) { props.onChange(e.target.value); } },
        f.choices.map(function (c) { return h("option", { key: String(c), value: String(c) }, String(c)); }));
    } else if (f.type === "boolean") {
      control = h("label", { className: "flex items-center gap-2 py-2 text-sm" },
        h("input", { type: "checkbox", checked: !!v, onChange: function (e) { props.onChange(e.target.checked); } }),
        v ? "activé" : "désactivé");
    } else if (f.type === "integer" || f.type === "number") {
      control = h("input", { className: inputCls, type: "number", min: f.minimum, max: f.maximum,
        value: v === undefined || v === null ? "" : v,
        onChange: function (e) { props.onChange(e.target.value === "" ? "" : Number(e.target.value)); } });
    } else {
      control = h("input", { className: inputCls, value: v === undefined || v === null ? "" : v,
        placeholder: f.placeholder || "", onChange: function (e) { props.onChange(e.target.value); } });
    }
    return h(Field, { label: label, help: f.description || null }, control);
  }

  function SettingsPanel(props) {
    var _d = useState(null), data = _d[0], setData = _d[1];
    var _v = useState({}), values = _v[0], setValues = _v[1];
    var _s = useState({}), secrets = _s[0], setSecrets = _s[1];
    var _t = useState(""), tab = _t[0], setTab = _t[1];
    var _m = useState(""), msg = _m[0], setMsg = _m[1];
    var _b = useState(false), busy = _b[0], setBusy = _b[1];

    var load = useCallback(function () {
      return api("/settings").then(function (d) {
        setData(d); setValues(Object.assign({}, d.values)); setSecrets({});
        setTab(function (cur) { return cur || (d.sections[0] && d.sections[0].id) || ""; });
      }).catch(function (e) { setMsg(errText(e)); });
    }, []);
    useEffect(function () { load(); }, [load]);
    if (!data) return h(Card, null, h(CardHeader, null, h(CardTitle, null, "Réglages")),
      h(CardContent, null, msg || "Chargement…"));
    var section = data.sections.filter(function (s) { return s.id === tab; })[0] || data.sections[0];

    function save(clear) {
      var changed = {};
      section.fields.forEach(function (f) {
        if (!f.secret && values[f.key] !== data.values[f.key]) changed[f.key] = values[f.key];
      });
      var body = { values: changed, secrets: {}, clear_secrets: clear ? [clear] : [] };
      section.fields.forEach(function (f) { if (f.secret && secrets[f.key]) body.secrets[f.key] = secrets[f.key]; });
      setBusy(true);
      api("/settings", "PUT", body)
        .then(function (r) {
          setMsg((r.saved.length || r.secrets.length) ? "Enregistré. " + r.note : "Rien à enregistrer.");
          props.onSaved(); return load();
        })
        .catch(function (e) { setMsg(errText(e)); })
        .then(function () { setBusy(false); });
    }

    return h(Card, null,
      h(CardHeader, null, h(CardTitle, { className: "flex items-center" }, "Réglages", h(Help, { text: HELP.settings }))),
      h(CardContent, { className: "flex flex-col gap-4" },
        h("div", { className: "flex flex-wrap gap-2" }, data.sections.map(function (s) {
          return h(Btn, { key: s.id, onClick: function () { setTab(s.id); setMsg(""); },
            active: s.id === section.id }, s.title);
        })),
        h("div", { className: "grid gap-4 md:grid-cols-2" }, section.fields
          .filter(function (f) { return fieldVisible(f, values); })
          .map(function (f) {
            return h(SettingField, {
              key: f.key, field: f,
              value: f.secret ? secrets[f.key] : values[f.key],
              secretSet: !!data.secrets[f.key],
              onChange: function (v) {
                if (f.secret) { var s2 = Object.assign({}, secrets); s2[f.key] = v; setSecrets(s2); }
                else { var v2 = Object.assign({}, values); v2[f.key] = v; setValues(v2); }
              },
              onClear: function () { save(f.key); }
            });
          })),
        msg ? h("div", { className: "rounded bg-muted px-3 py-2 text-sm" }, msg) : null,
        h("div", { className: "flex justify-end gap-2" },
          h(Btn, { help: "Revenir aux valeurs enregistrées.", onClick: function () { setValues(Object.assign({}, data.values)); setSecrets({}); setMsg(""); } }, "Annuler"),
          h(Btn, { help: "Enregistrer les réglages de cette section.", disabled: busy, onClick: function () { save(null); } },
            busy ? "…" : "Enregistrer"))));
  }

  // -- page -------------------------------------------------------------------

  function WhooshMemoryPage() {
    var _l = useState(null), data = _l[0], setData = _l[1];
    var _m = useState(""), message = _m[0], setMessage = _m[1];
    var _e = useState(""), error = _e[0], setError = _e[1];
    var _f = useState(emptyForm()), form = _f[0], setForm = _f[1];
    var _x = useState({}), limits = _x[0], setLimits = _x[1];
    var formRef = useRef(null);

    var refresh = useCallback(function () {
      return api("/collections").then(setData).catch(function (e) { setError(errText(e)); });
    }, []);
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
          flash(r.running ? "Un passage est déjà en cours." : "Indexation lancée." +
            (r.notes && r.notes.length ? " " + r.notes.join(" ") : ""));
        })
        .catch(function (e) { fail(errText(e)); });
    }
    function drop(c) {
      if (!env.confirm("Supprimer la collection « " + c.name + " » et son index ? Les fichiers ne sont pas touchés.")) return;
      api("/collections/" + encodeURIComponent(c.name) + "?confirm=" + encodeURIComponent(c.name), "DELETE")
        .then(function () { flash("Collection supprimée."); })
        .catch(function (e) { fail(errText(e)); });
    }
    function edit(c) {
      var txt = schemaToText(c.fields);
      setForm({
        mode: "edit", name: c.name, description: c.description || "", kind: c.kind || "files",
        paths: (c.sources || []).slice(), sourcesOrig: (c.sources || []).slice(),
        extensions: (c.extensions || []).join(" "), schema: txt, schemaOrig: txt,
        prompt: c.prompt || "", prompt_mode: c.prompt_mode || "complete",
        private: !!c.private, limit: "",
        settings: Object.assign({}, VEILLE_DEFAULTS, c.settings || {})
      });
      env.later(function () {
        if (formRef.current && formRef.current.scrollIntoView) {
          formRef.current.scrollIntoView({ behavior: "smooth", block: "start" });
        }
      });
    }

    var list = data ? data.collections : [];
    return h("div", { className: "flex flex-col gap-4" },
      h(IndexingPanel, null),
      h(Card, null,
        h(CardHeader, null, h("div", { className: "flex flex-wrap items-center justify-between gap-2" },
          h(CardTitle, null, "Collections whoosh-memory"),
          env.openSettings ? h(Btn, { help: HELP.settings, onClick: env.openSettings }, "Réglages…") : null)),
        h(CardContent, { className: "flex flex-col gap-3" },
          data ? h("div", { className: "flex flex-wrap items-center text-xs text-muted-foreground" },
            h(Help, { text: HELP.backend }), " Backend vision : " + data.vision_backend +
            (data.vision_backend === "none" ? " (à régler dans " + env.settingsWhere + " pour décrire les photos)" : "") +
            " · lot par défaut : " + data.photos_batch_size + " images") : null,
          message ? h("div", { className: "rounded bg-muted px-3 py-2 text-sm" }, message) : null,
          error ? h("div", { className: "rounded border border-destructive px-3 py-2 text-sm text-destructive" }, error) : null,
          !data ? h("div", { className: "text-sm" }, "Chargement…") :
            list.length === 0 ? h("div", { className: "text-sm text-muted-foreground" }, "Aucune collection pour l'instant.") :
              list.map(function (c) {
                return h("div", { key: c.name, className: "flex flex-col gap-2 rounded-md border border-border p-3" },
                  h("div", { className: "flex flex-wrap items-center gap-2" },
                    h("strong", null, c.name),
                    h(Badge, null, c.kind === "photos" ? "photos" : c.kind === "veille" ? "veille" : "fichiers"),
                    c.private ? h(Badge, null, "privée") : null,
                    h("span", { className: "text-xs text-muted-foreground" },
                      c.documents + " document(s) · " + scanText(c))),
                  h("div", { className: "text-sm text-muted-foreground" }, c.description),
                  h("div", { className: "font-mono text-xs text-muted-foreground" }, (c.sources || []).join(" · ")),
                  c.kind === "veille" && c.top_topics ? h("div", { className: "text-xs" },
                    "Thèmes : " + Object.keys(c.top_topics).slice(0, 10).join(", ")) : null,
                  c.kind === "photos" && c.fields ? h("div", { className: "text-xs" },
                    "Champs : " + c.fields.map(function (x) { return x.name + " (" + x.type + ")"; }).join(", ")) : null,
                  h("div", { className: "flex flex-wrap items-center gap-2" },
                    c.kind === "photos" ? h("input", {
                      className: inputCls + " w-28", type: "number", min: 0, placeholder: "lot", title: HELP.lot,
                      value: limits[c.name] || "",
                      onChange: function (e) { var n = Object.assign({}, limits); n[c.name] = e.target.value; setLimits(n); }
                    }) : null,
                    c.kind === "veille"
                      ? h(Btn, { help: HELP.purge, disabled: c.running, onClick: function () { index(c, false); } }, "Purger les anciennes")
                      : h(Btn, { help: HELP.index, disabled: c.running, onClick: function () { index(c, false); } }, "Indexer"),
                    c.kind !== "veille" ? h(Btn, { help: HELP.rebuild, disabled: c.running, onClick: function () { index(c, true); } }, "Tout reconstruire") : null,
                    h(Btn, { help: HELP.edit, onClick: function () { edit(c); } }, "Modifier"),
                    h(Btn, { help: HELP.drop, onClick: function () { drop(c); } }, "Supprimer")));
              }))),
      env.inlineSettings ? h(SettingsPanel, { onSaved: refresh }) : null,
      h("div", { ref: formRef }, h(CollectionForm, {
        key: form.mode + ":" + form.name + ":" + form.sourcesOrig.length,
        form: form, setForm: setForm,
        onDone: function (msg) { setForm(emptyForm()); flash(msg); },
        onError: fail,
        onCancel: function () { setForm(emptyForm()); }
      })));
  }

  return { Page: WhooshMemoryPage, Settings: SettingsPanel, Indexing: IndexingPanel };
}

function makeUI(ctx, { inlineSettings }) {
  return createWhooshMemoryUI({
    React,
    h,
    components: { Card, CardHeader, CardTitle, CardContent, Badge: SmallBadge },
    button(props, active, children) {
      const p = { ...props, size: 'sm', variant: active ? 'secondary' : 'outline' }
      delete p.className
      return React.createElement(Button, p, children)
    },
    api(path, method, body) {
      const opts = { method: method || 'GET' }
      if (body !== undefined) opts.body = body
      return ctx.rest(path, opts)
    },
    thumb(path) {
      return ctx
        .rest('/thumb.json?path=' + encodeURIComponent(path))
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
    settingsWhere: 'Paramètres › Plugins › Whoosh Memory',
    inlineSettings,
    openSettings: inlineSettings ? null : () => host.navigate(pluginSettingsHref(PLUGIN_ID, SETTINGS_PAGE))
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
    const pageUI = makeUI(ctx, { inlineSettings: false })
    const settingsUI = makeUI(ctx, { inlineSettings: true })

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

    ctx.registerSettingsPage?.({
      id: SETTINGS_PAGE,
      title: 'Whoosh Memory',
      icon: 'database',
      render: () => h(settingsUI.Settings, { onSaved: () => {} })
    })
  }
}
