(function () {
  "use strict";
  // Onglet « Whoosh Memory » : collections, choix des dossiers en parcourant le serveur,
  // champs et consigne des collections de photos. Pas d'étape de build : IIFE + SDK du dashboard.
  var SDK = window.__HERMES_PLUGIN_SDK__;
  if (!SDK || !window.__HERMES_PLUGINS__) return;

  var React = SDK.React;
  var h = React.createElement;
  var useState = SDK.hooks.useState;
  var useEffect = SDK.hooks.useEffect;
  var useCallback = SDK.hooks.useCallback;
  var C = SDK.components || {};
  var Card = C.Card || "div";
  var CardHeader = C.CardHeader || "div";
  var CardTitle = C.CardTitle || "h3";
  var CardContent = C.CardContent || "div";
  var Button = C.Button || "button";
  var Badge = C.Badge || "span";

  var BASE = "/api/plugins/whoosh-memory";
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

  function api(path, method, body) {
    var init = { method: method || "GET" };
    if (body !== undefined) {
      init.body = JSON.stringify(body);
      init.headers = { "Content-Type": "application/json" };
    }
    return SDK.fetchJSON(BASE + path, init);
  }

  function errText(err) {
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
    if (props.help) { rest.title = props.help; rest["aria-label"] = undefined; }
    return h(Button, rest, props.children);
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
    indexing: "Avancement des indexations en arrière-plan : index des skills (au démarrage et quand un skill change), scans des collections et descriptions de photos, qu'ils soient lancés ici, par l'agent ou par une tâche cron. Mise à jour toutes les 1,5 s pendant un travail.",
    progress_row: "Barre : éléments traités sur le total de ce passage. « reste ≈ » est une estimation d'après la vitesse actuelle. « interrompu » : la tâche ne donne plus de nouvelles (redémarrage de la passerelle…) ; relance l'indexation, le travail déjà fait est conservé.",
    idx_memory: "Conversations et entrées MEMORY.md / USER.md indexées (morceaux de texte).",
    idx_skills: "Morceaux de skills indexés (SKILL.md et annexes), utilisés par whoosh_skill_search.",
    idx_veille: "Articles de veille enregistrés par l'agent (whoosh_veille_add).",
    backend: "Le modèle de vision se règle dans Configuration › Mémoire (vision_backend) : Hermes, serveur MCP (ex. moondream) ou API compatible OpenAI."
  };

  function scanText(c) {
    var s = c.last_scan;
    if (c.running) return "indexation en cours…";
    if (!s) return "jamais indexée";
    if (s.error) return "erreur : " + s.error;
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
      var revoked = null;
      var fetcher = SDK.authedFetch || SDK.fetch;
      if (!fetcher) return undefined;
      fetcher(BASE + "/thumb?path=" + encodeURIComponent(props.path))
        .then(function (r) { return r.ok ? r.blob() : null; })
        .then(function (b) { if (b) { revoked = URL.createObjectURL(b); setUrl(revoked); } })
        .catch(function () {});
      return function () { if (revoked) URL.revokeObjectURL(revoked); };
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
      private: false, limit: "", sourcesOrig: []
    };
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
        req = api("/collections/" + encodeURIComponent(f.name), "PATCH", body);
      } else {
        req = api("/collections", "POST", {
          name: f.name, description: f.description, kind: f.kind, paths: f.paths,
          extensions: exts, photo_schema: schema, prompt: f.prompt, prompt_mode: f.prompt_mode,
          private: f.private
        }).then(function () {
          return api("/collections/" + encodeURIComponent(f.name.trim().toLowerCase()) + "/index", "POST",
            { limit: f.limit === "" ? null : Number(f.limit) });
        });
      }
      req.then(function () { props.onDone(edit ? "Collection mise à jour." : "Collection créée, indexation lancée."); })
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
              h("option", { value: "files" }, "Fichiers (PDF, DOCX, Markdown, texte)"))),
          h(Field, { label: "Visibilité", help: HELP.private },
            h("label", { className: "flex items-center gap-2 py-2 text-sm" },
              h("input", { type: "checkbox", checked: f.private, onChange: upd("private") }),
              "Privée (admins et agents autorisés)"))),
        h(Field, { label: "Description", hint: "dit à l'agent quand chercher ici", help: HELP.description },
          h("input", { className: inputCls, value: f.description, onChange: upd("description"),
            placeholder: "Photos de Lina (agent IA) : tenues, lieux, ambiance" })),
        h(Field, { label: "Dossiers", help: HELP.paths },
          h("div", { className: "flex flex-wrap items-center gap-2" },
            f.paths.map(function (p) {
              return h("span", { key: p, className: "flex items-center gap-1 rounded bg-muted px-2 py-1 font-mono text-xs" },
                p, h("button", { type: "button", className: "ml-1", onClick: function () { removePath(p); } }, "✕"));
            }),
            h(Btn, { help: HELP.browse_open, onClick: function () { setBrowsing(!browsing); } },
              browsing ? "Fermer le navigateur" : "Parcourir le serveur…"))),
        browsing ? h(FolderBrowser, { start: f.paths[f.paths.length - 1] || "", onPick: addPath,
          onClose: function () { setBrowsing(false); } }) : null,
        h(Field, { label: "Extensions (facultatif)", help: HELP.extensions,
          hint: f.kind === "photos" ? "défaut : jpg jpeg png webp gif bmp tif tiff heic" : "ex. .pdf .docx .md" },
          h("input", { className: inputCls, value: f.extensions, onChange: upd("extensions") })),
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
            busy ? "…" : edit ? "Enregistrer" : "Créer et indexer"))));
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
      var t = setInterval(load, active ? 1500 : 10000);
      return function () { clearInterval(t); };
    }, [load, active]);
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

  // -- page -------------------------------------------------------------------

  function WhooshMemoryPage() {
    var _l = useState(null), data = _l[0], setData = _l[1];
    var _m = useState(""), message = _m[0], setMessage = _m[1];
    var _e = useState(""), error = _e[0], setError = _e[1];
    var _f = useState(emptyForm()), form = _f[0], setForm = _f[1];
    var _x = useState({}), limits = _x[0], setLimits = _x[1];

    var refresh = useCallback(function () {
      return api("/collections").then(setData).catch(function (e) { setError(errText(e)); });
    }, []);
    useEffect(function () { refresh(); }, [refresh]);
    var running = data && data.collections.some(function (c) { return c.running; });
    useEffect(function () {
      if (!running) return undefined;
      var t = setInterval(refresh, 3000);
      return function () { clearInterval(t); };
    }, [running, refresh]);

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
      if (!window.confirm("Supprimer la collection « " + c.name + " » et son index ? Les fichiers ne sont pas touchés.")) return;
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
        private: !!c.private, limit: ""
      });
      window.scrollTo({ top: document.body.scrollHeight, behavior: "smooth" });
    }

    var list = data ? data.collections : [];
    return h("div", { className: "flex flex-col gap-4" },
      h(IndexingPanel, null),
      h(Card, null,
        h(CardHeader, null, h(CardTitle, null, "Collections whoosh-memory")),
        h(CardContent, { className: "flex flex-col gap-3" },
          data ? h("div", { className: "flex flex-wrap items-center text-xs text-muted-foreground" },
            h(Help, { text: HELP.backend }), " Backend vision : " + data.vision_backend +
            (data.vision_backend === "none" ? " (à régler dans Configuration › Mémoire pour décrire les photos)" : "") +
            " · lot par défaut : " + data.photos_batch_size + " images") : null,
          message ? h("div", { className: "rounded bg-muted px-3 py-2 text-sm" }, message) : null,
          error ? h("div", { className: "rounded border border-destructive px-3 py-2 text-sm text-destructive" }, error) : null,
          !data ? h("div", { className: "text-sm" }, "Chargement…") :
            list.length === 0 ? h("div", { className: "text-sm text-muted-foreground" }, "Aucune collection pour l'instant.") :
              list.map(function (c) {
                return h("div", { key: c.name, className: "flex flex-col gap-2 rounded-md border border-border p-3" },
                  h("div", { className: "flex flex-wrap items-center gap-2" },
                    h("strong", null, c.name),
                    h(Badge, null, c.kind === "photos" ? "photos" : "fichiers"),
                    c.private ? h(Badge, null, "privée") : null,
                    h("span", { className: "text-xs text-muted-foreground" },
                      c.documents + " document(s) · " + scanText(c))),
                  h("div", { className: "text-sm text-muted-foreground" }, c.description),
                  h("div", { className: "font-mono text-xs text-muted-foreground" }, (c.sources || []).join(" · ")),
                  c.kind === "photos" && c.fields ? h("div", { className: "text-xs" },
                    "Champs : " + c.fields.map(function (x) { return x.name + " (" + x.type + ")"; }).join(", ")) : null,
                  h("div", { className: "flex flex-wrap items-center gap-2" },
                    c.kind === "photos" ? h("input", {
                      className: inputCls + " w-28", type: "number", min: 0, placeholder: "lot", title: HELP.lot,
                      value: limits[c.name] || "",
                      onChange: function (e) { var n = Object.assign({}, limits); n[c.name] = e.target.value; setLimits(n); }
                    }) : null,
                    h(Btn, { help: HELP.index, disabled: c.running, onClick: function () { index(c, false); } }, "Indexer"),
                    h(Btn, { help: HELP.rebuild, disabled: c.running, onClick: function () { index(c, true); } }, "Tout reconstruire"),
                    h(Btn, { help: HELP.edit, onClick: function () { edit(c); } }, "Modifier"),
                    h(Btn, { help: HELP.drop, onClick: function () { drop(c); } }, "Supprimer")));
              }))),
      h(CollectionForm, {
        key: form.mode + ":" + form.name + ":" + form.sourcesOrig.length,
        form: form, setForm: setForm,
        onDone: function (msg) { setForm(emptyForm()); flash(msg); },
        onError: fail,
        onCancel: function () { setForm(emptyForm()); }
      }));
  }

  window.__HERMES_PLUGINS__.register("whoosh-memory", WhooshMemoryPage);
})();
