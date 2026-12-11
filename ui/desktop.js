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
//   en secours ;
// - champs de formulaire du SDK (Input, Select, Textarea, Switch, ListRow) : même apparence que
//   les réglages de Hermes, thème clair ou sombre ;
// - langue : celle de Hermes (useI18n), français ou anglais.
import {
  Badge,
  Button,
  Input,
  ListRow,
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
  pluginSettingsHref,
  useI18n
} from '@hermes/plugin-sdk'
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

// Ligne de réglage native (libellé et description à gauche, champ à droite ou dessous).
function SettingRow(props) {
  return React.createElement(ListRow, {
    title: props.label,
    description: props.help || undefined,
    hint: props.hint || undefined,
    action: props.wide ? undefined : props.control,
    below: props.wide ? h('div', { style: { marginTop: '0.5rem' } }, props.control) : undefined,
    wide: props.wide
  })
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

/*@@I18N@@*/

/*@@CORE@@*/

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

function makeUI(ctx, { inlineSettings }) {
  return createWhooshMemoryUI({
    React,
    h,
    components: { Card, CardHeader, CardTitle, CardContent, Badge: SmallBadge },
    messages: WM_EN,
    useLang,
    SettingRow: inlineSettings ? SettingRow : null,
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
