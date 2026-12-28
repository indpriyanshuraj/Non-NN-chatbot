// Debug/testing bridge — exposes a stable namespace for the DOM test harness
// and browser-console poking. No app logic lives here.
import { state, setState, generating, editState, pending, stick, save } from './state.js';
import { newChat, openChat, branchFrom } from './chat.js';
import { childrenOf, getActiveConversationPath, getMessageActions, deleteUserMessage, findMsgByXid, msgXid, setActiveInlineFrom, regenerateBotMessage, ensureGraph, referMessage } from './graph.js';
import { send, isSending } from './ui/composer.js';
import { startEdit, commitEdit, cancelEdit } from './ui/editing.js';
import { renderMessages, renderChatList, renderCacheInfo, revokeUrls, input } from './ui/render.js';
import { atInputCheck, insertAtFile, insertCmd, COMMANDS } from './ui/atpopup.js';
import { openHelp } from './ui/help.js';
import { loadState } from './state.js';
import { Store } from './lib/storage.js';
import { api, apiResult, backend, resolveBackend, setApiBase } from './api/client.js';
import { LocalBackend } from './api/local.js';
import { TOOLS, listTools, getTool, detectCapabilities } from './api/tools.js';
import { openPalette, closePalette, paletteOpen } from './ui/palette.js';
import { PLUGINS, pluginInfo, pluginState, pluginReady, isEnabled, setEnabled, ensurePlugin } from './plugins/registry.js';
import { PRESETS, applyPreset, openSetupWizard } from './app/presets.js';
import { speak, stopSpeaking, stripForSpeech, sttAvailable, ttsAvailable, refreshVoiceUI } from './ui/voice.js';
import * as P from './app/profiles.js';
import * as W from './app/workspaces.js';
import * as M from './app/memory.js';
import * as A from './app/auth.js';
import { renderAccountBar, openProfileMenu, openWorkspaceMenu, openProjectMenu, mountLockScreen } from './ui/account.js';
import { openSettings, closeSettings, settingsOpen, settingsBack, refreshSettingsNav, SECTIONS } from './ui/settings.js';
import { openModal, trapFocus, closeMenus } from './ui/overlays.js';
import { applyTheme, setTheme, currentThemeMode, resolvedTheme, THEMES } from './app/theme.js';
import { t, setLocale, currentLocale, localeList, downloadPack, removePack, loadActivePack, packUrl, missList, missCount, clearMisses, packCoverage, packInstalled } from './app/i18n.js';
import * as MGR from './plugins/tools/manager.js';
import { CATALOG, CATEGORIES, catalogList } from './plugins/tools/catalog.js';
import * as NET from './net/fetch.js';
import * as RL from './net/ratelimit.js';
import * as CACHE from './net/cache.js';
import { runWebTool, tryWebLookup, textDiff, textPatch } from './tools/web.js';
import { chunkText } from './rag/chunk.js';
import { rank } from './rag/rank.js';
import { ensureConsent, consentGiven } from './ui/consent.js';
import { startWelcome, maybeGreet, onboarded, markOnboarded } from './ui/onboarding.js';
import { startTour, endTour, tourActive, STEPS as TOUR_STEPS, setTourToast } from './ui/tour.js';
import * as APPMGR from './plugins/manager.js';
import { APP_CATALOG, APP_CATEGORIES, appCatalogByKind, appCatalogEntry as APPENTRY } from './plugins/catalogs/app.js';
import * as LOADER from './plugins/loader.js';
import * as LOG from './app/log.js';
import { handlerDomains } from './api/local.js';
import * as SCHEMA from './schema/index.js';
import * as SHAPES from './schema/shapes.js';
import * as APP from './config.js';
import * as PERM from './app/permissions.js';
import * as NOTIFY from './app/notify.js';
import * as PWA from './app/pwa.js';
import * as WORKERS from './workers/index.js';
import { createPool } from './workers/pool.js';
import { resetAll, applyBackup } from './app/settings.js';
import { accountGranted, resetAccountGate } from './ui/panes/account.js';
import * as A11YMOD from './app/a11y.js';
import * as AUTHMOD from './app/auth.js';
import * as MSGMOD from './app/messages.js';
import * as SCMOD from './app/shortcuts.js';
import * as ORIMOD from './app/orientation.js';
import { qrSvg as QRSVG } from './lib/qr.js';
import * as LIFE from './app/lifecycle.js';
import * as A11YCOMP from './ui/a11y-component.js';
import * as THEMEKIT from './app/themes.js';
import * as CONTRAST from './app/contrast.js';
import { BotEngine } from './engine/engine.js';
import { WordMath } from './engine/wordmath.js';

const T = globalThis as any;
T.AIRA = {
  get state() { return state; }, set state(v) { setState(v); },
  get generating() { return generating; },
  get editState() { return editState; },
  get pending() { return pending; },
  get stick() { return stick; },
  setState, save, send, newChat, openChat, branchFrom, startEdit, commitEdit, cancelEdit,
  regenerateBotMessage, renderMessages, renderChatList, isSending, input, atInputCheck, insertAtFile, insertCmd, COMMANDS, openHelp, loadState,
  childrenOf, getActiveConversationPath, getMessageActions, deleteUserMessage,
  findMsgByXid, msgXid, setActiveInlineFrom, ensureGraph, referMessage,
  BotEngine, WordMath, Store, resetAll, applyBackup,
  api, apiResult, backend, resolveBackend, setApiBase, LocalBackend,
  TOOLS, listTools, getTool, detectCapabilities,
  openPalette, closePalette, paletteOpen,
  PLUGINS, pluginInfo, pluginState, pluginReady, isEnabled, setEnabled, ensurePlugin,
  PRESETS, applyPreset, openSetupWizard,
  speak, stopSpeaking, stripForSpeech, sttAvailable, ttsAvailable, refreshVoiceUI,
  profiles: P, workspaces: W, memory: M, auth: A,
  renderAccountBar, openProfileMenu, openWorkspaceMenu, openProjectMenu, mountLockScreen,
  openSettings, closeSettings, settingsOpen, settingsBack, refreshSettingsNav, SECTIONS, openModal, trapFocus, closeMenus,
  openMemoryManager: () => openSettings('memory'), openProfileEditor: () => openSettings('profile'),
  applyTheme, setTheme, currentThemeMode, resolvedTheme, THEMES,
  t, setLocale, currentLocale, localeList, downloadPack, removePack, loadActivePack, packUrl, missList, missCount, clearMisses, packCoverage, packInstalled,
  toolPlugins: MGR, CATALOG, CATEGORIES, catalogList, net: NET, ratelimit: RL, netCache: CACHE,
  runWebTool, tryWebLookup, textDiff, textPatch, chunkText, rank, ensureConsent, consentGiven,
  startTour, endTour, tourActive, TOUR_STEPS, setTourToast, startWelcome, maybeGreet, onboarded, markOnboarded, applyPreset, PRESETS,
  appPlugins: APPMGR, APP_CATALOG, APP_CATEGORIES, appCatalogByKind, loader: LOADER, log: LOG, handlerDomains,
  schema: SCHEMA, SHAPES, APP, Store, permissions: PERM, notify: NOTIFY, pwa: PWA, workers: WORKERS, createPool,
  themeKit: THEMEKIT, contrast: CONTRAST, renderCacheInfo, revokeUrls,
  a11y: A11YMOD, a11yComp: A11YCOMP, appCatalogEntry: APPENTRY, life: LIFE, pluginInfo,
  authkit: AUTHMOD, qrSvg: QRSVG, accountGranted, resetAccountGate,
  firstVisitOffers: MSGMOD.firstVisitOffers, resetMessages: MSGMOD.resetMessages,
  renderAppMessages: MSGMOD.renderAppMessages, registerMessage: MSGMOD.registerMessage,
  dismissMessage: MSGMOD.dismissMessage, isDismissed: MSGMOD.isDismissed,
  shortcutList: () => SCMOD.COMMANDS, bindingOf: SCMOD.bindingFor, setBindingOf: SCMOD.setBinding,
  resetBindings: SCMOD.resetBindings, runCommand: SCMOD.runCommand, prettySpec: SCMOD.prettySpec,
  specFromEvent: SCMOD.specFromEvent, handleShortcut: SCMOD.handleShortcut,
  orientationPref: ORIMOD.orientationPref, setOrientationPref: ORIMOD.setOrientationPref,
  effectiveOrientation: ORIMOD.effectiveOrientation,
};
