// aira · src/app/i18n.ts
// One string table per locale, looked up through t(). English ships today;
// adding a language means adding a dictionary object and a LOCALES entry —
// nothing else in the app changes.

import { save, state } from '../state.js';
import { APP_CATALOG, appCatalogEntry } from '../plugins/catalogs/app.js';
import { APP_VERSION } from '../config.js';
import { asset } from '../lib/base.js';
import { Store } from '../lib/storage.js';

export type LocaleCode = 'en-IN';

/* Locales are plugins now: each entry in the app catalog with kind 'locale'.
   English is built in; the others are slots the loader can fill. */
export const LOCALES: { code: LocaleCode; name: string; dir: 'ltr' | 'rtl' }[] = [
  { code: 'en-IN', name: 'English', dir: 'ltr' },
];

const en: Record<string, string> = {
  'app.name': 'Aira',
  'app.tagline': 'local-first · nothing leaves your browser',

  'nav.settings': 'Settings',
  'nav.help': 'Help',
  'nav.newChat': 'New chat',
  'nav.searchChats': 'Search chats…',
  'nav.back': 'Back to chat',
  'nav.jumpLatest': 'Jump to latest',
  'composer.placeholder': 'Message… (Shift+Enter for newline)',
  'composer.send': 'Send',
  'composer.attach': 'Attach files',
  'composer.dictate': 'Dictate',

  'settings.title': 'Settings',
  'settings.subtitle': 'Everything about this profile, in one place.',
  'settings.section.profile': 'Profile',
  'settings.section.account': 'Account',
  'settings.section.workspaces': 'Workspaces',
  'settings.section.projects': 'Projects',
  'settings.section.memory': 'Memory',
  'settings.section.instructions': 'Instructions',
  'settings.group.general': 'General',
  'settings.group.extensions': 'Extensions',
  'settings.group.spaces': 'Spaces',
  'settings.group.data': 'Data & backend',
  'settings.group.advanced': 'Advanced',
  'settings.section.appearance': 'Appearance',
  'settings.section.accessibility': 'Accessibility',
  'settings.section.language': 'Language',
  'settings.section.components': 'Components',
  'settings.section.plugins': 'Tool packs',
  'settings.section.storage': 'Storage',
  'settings.section.status': 'App status',
  'settings.section.developer': 'Developer',
  'settings.section.permissions': 'Permissions',
  'permissions.title': 'Notifications & permissions',
  'permissions.notify': 'Notifications',
  'permissions.notifyOn': 'Notify me when a task finishes',
  'permissions.notifyHint': 'only while the tab is in the background',
  'permissions.notifyDenied': 'The browser refused — notifications stay off',
  'permissions.notifyUnsupported': 'Notifications are not available in this browser',
  'permissions.notifyGranted': 'Notifications on',
  'permissions.notifyOff': 'Notifications off',
  'permissions.notifyNote': 'Nothing is requested at first visit. The permission is asked for here, and only because you switched this on. Notifications are also suppressed while you are looking at the tab.',
  'permissions.kind.task': '…and an answer is ready',
  'permissions.kind.error': '…and something failed',
  'permissions.kind.update': '…and a new version is available',
  'permissions.registry': 'What this app may ask for',
  'permissions.registryNote': 'Read-only. Nothing below is requested automatically.',
  'permissions.asked': 'asked',
  'permissions.askNow': 'Ask now',
  'permissions.askNowHint': 'Request this permission right now, rather than at the point of use',
  'settings.section.appplugins': 'App plugins',
  'settings.section.marketplace': 'Tool packs',
  'settings.section.tools': 'Tools & libraries',
  'settings.section.appearance': 'Appearance',
  'settings.section.language': 'Language',
  'settings.section.data': 'Data',
  'settings.section.backend': 'Backend',
  'settings.section.about': 'About',

  'profile.name': 'Name',
  'profile.bio': 'Bio',
  'profile.photo': 'Change photo',
  'profile.lock': 'Lock',
  'profile.method': 'Method',
  'profile.none': 'No lock',
  'profile.password': 'Password (encrypts this profile)',
  'profile.biometric': 'Biometric only (no encryption)',
  'profile.passwordLabel': 'Password',
  'profile.confirm': 'Confirm password',
  'profile.timeout': 'Auto-lock after (minutes, idle)',
  'profile.totp': 'Two-factor (TOTP)',
  'profile.totpRequire': 'Require a one-time code when unlocking',
  'profile.secret': 'Secret (base32)',
  'profile.digits': 'Digits',
  'profile.period': 'Period s',
  'profile.hash': 'Hash',
  'profile.totpCompat': 'Defaults (SHA-1 · 6 digits · 30s) are the most widely compatible — change them only if your authenticator needs it.',
  'account.title': 'Account',
  'account.blurb': 'Password, two-factor and biometrics.',
  'account.noProfile': 'No profile is active.',
  'account.gate': 'Confirm it is you',
  'account.gateWhy': 'These settings change how this profile is protected, so they ask for your password again — being in an unlocked session is not enough.',
  'account.gateGo': 'Confirm',
  'account.gateFailed': 'Could not confirm.',
  'account.password': 'Password',
  'account.code': 'One-time code (if you have two-factor on)',
  'account.passwordOn': 'This profile is encrypted at rest. The password is the only thing that decrypts it.',
  'account.passwordOff': 'No password. Anyone using this browser can open this profile.',
  'account.newPassword': 'New password',
  'account.repeat': 'Repeat',
  'account.setPassword': 'Set password',
  'account.changePassword': 'Change password',
  'account.removePassword': 'Remove password',
  'account.removeConfirm': 'Remove the password? The profile stops being encrypted at rest.',
  'account.passwordSet': 'Password set — the profile is encrypted from now on',
  'account.passwordRemoved': 'Password removed',
  'account.needPassword': 'Enter a password',
  'account.mismatch': 'The passwords do not match',
  'account.timeout': 'Lock after (minutes idle)',
  'account.saved': 'Saved',
  'account.twoFactor': 'Two-factor',
  'account.tfChecking': 'Checking…',
  'account.tfState': 'Two-factor is on. {n} recovery code(s) left.',
  'account.setupTotp': 'Set up two-factor',
  'account.totpTitle': 'Set up two-factor',
  'account.scanOrKey': 'Scan this with your authenticator app, or reveal the key and type it in.',
  'account.qrLabel': 'Two-factor setup QR code',
  'account.revealKey': 'Reveal the key',
  'account.copyKey': 'Copy key',
  'account.copied': 'Copied',
  'account.confirmCode': 'Enter the 6-digit code it shows',
  'account.turnOn': 'Turn on two-factor',
  'account.otherMethod': 'Other method — use recovery codes',
  'account.codeBad': 'That code is not right — check the clock on your device.',
  'account.tfOn': 'Two-factor is on',
  'account.tfLimit': 'Two-factor is a second STEP, not a second secret: it is stored inside the encrypted document, so anyone who knows your password can bypass it. It does not protect the data beyond what the password does.',
  'account.recoveryShownOnce': 'These are shown ONCE. Each works once, in place of a code, if you lose your authenticator. Store them somewhere offline.',
  'account.copyCodes': 'Copy all',
  'account.saveFailed': 'Could not save.',
  'account.biometric': 'Biometrics',
  'account.bioUnavailable': 'This browser has no platform authenticator.',
  'account.bioOn': 'A biometric credential is enrolled.',
  'account.bioOff': 'No biometric credential is enrolled.',
  'account.bioEnroll': 'Enroll biometrics',
  'account.bioReenroll': 'Enroll again',
  'account.bioFailed': 'Enrollment was not completed',
  'account.bioEnrolled': 'Biometric enrolled',
  'account.bioScope': 'Biometrics do NOT unlock this profile — they cannot decrypt anything. They only let you skip typing the one-time code. The password is still required.',
  'profile.security': 'Security',
  'profile.securityMoved': 'The password, two-factor and biometrics have moved to Account, where they ask you to confirm your password before anything changes.',
  'profile.openAccount': 'Open Account',
  'profile.switch': 'Switch',
  'profile.create': 'New profile…',
  'profile.delete': 'Delete this profile',
  'profile.saved': 'Profile saved',

  'ws.title': 'Workspaces',
  'ws.new': 'New workspace…',
  'ws.rename': 'Rename',
  'ws.delete': 'Delete',
  'ws.group': 'Group',
  'ws.noGroup': 'No group',
  'ws.shareMemory': 'Share memory across',
  'ws.knowledge': 'files',
  'ws.memory': 'memories',
  'ws.chats': 'chats',

  'proj.title': 'Projects',
  'proj.none': 'This workspace has no projects yet.',
  'proj.new': 'New project…',

  'memory.title': 'Memory',
  'memory.blurb': 'What the engine is told, and where it lives.',
  'memory.add': 'Add',
  'memory.placeholder': 'Remember that…',
  'memory.scope.profile': 'Shared (this profile)',
  'memory.scope.workspace': 'This workspace',
  'memory.scope.project': 'This project',
  'memory.export': 'Export',
  'memory.clear': 'Clear this scope',
  'memory.empty': 'Nothing remembered yet.',

  'instr.title': 'Instructions',
  'instr.blurb': 'Free-form guidance the engine is given in this scope — house style, preferred formats, standing rules.',
  'instr.workspace': 'Workspace instructions',
  'instr.project': 'Project instructions',
  'instr.saved': 'Instructions saved',
  'developer.title': 'Developer',
  'developer.blurb': 'Logging, plugin storage tiers and the backend shape.',
  'appplugins.title': 'App plugins',
  'appplugins.blurb': 'Libraries the app itself uses to render and reason. They load automatically when enabled; switch one off and the built-in fallback takes over.',
  'market.title': 'Tool packs',
  'market.blurb': 'Capability packs the assistant can invoke. Install one, then allow or deny each function it provides — installing never grants everything. A pack that needs a connection says so, and is disabled rather than hidden when you are offline.',
  'market.installed': 'Installed',
  'market.install': 'Install',
  'market.remove': 'Remove',
  'market.functions': 'Functions',
  'market.allowed': 'allowed',
  'market.net': 'Web access',
  'market.netOn': 'Web lookups are on',
  'market.netOff': 'Web lookups are off — nothing leaves this browser',
  'market.providers': 'Providers',
  'market.core': 'Core tools (always available)',
  'market.test': 'Try it',
  'market.empty': 'Nothing in this category yet.',
  'market.all': 'All',
  'market.needsOnline': 'needs a connection',
  'tools.whyOffline': 'needs a connection — you are offline',
  'tools.whyWebOff': 'web access is off',
  'tools.whyPermission': 'not allowed yet',
  'tools.whyPlugin': 'its plugin is not installed:',
  'tools.title': 'Tools & libraries',
  'tools.blurb': 'Optional libraries load on demand and can be switched off; the app falls back to its built-in equivalent.',
  'tools.unlock': 'Tool visibility',
  'tools.unlock.0': 'Essential only',
  'tools.unlock.1': 'Standard',
  'tools.unlock.2': 'Everything',
  'tools.available': 'available',
  'tools.unavailable': 'unavailable',

  'others.title': 'Help',
  'others.blurb': 'help, answers, the tour and how your data is handled',
  'others.help': 'Help',
  'others.helpBlurb': 'What it can do, and the commands it understands',
  'others.faq': 'FAQ',
  'others.faqBlurb': 'Short answers to the questions that come up most',
  'others.tutorial': 'Show me around',
  'others.tutorialBlurb': 'A guided tour of the interface — it only tours, it will not ask you to set anything up',
  'others.about': 'About',
  'others.aboutBlurb': 'Version, engine and what runs where',
  'others.privacy': 'Privacy',
  'others.privacyBlurb': 'What leaves this device, and what does not',
  'appearance.title': 'Appearance',
  'appearance.theme': 'Theme',
  'appearance.builtinSystem': 'System',
  'appearance.systemHint': 'Follow the device appearance, and change with it',
  'appearance.builtinDark': 'Dark',
  'appearance.builtinLight': 'Light',
  'appearance.matchSystem': 'Match the system appearance',
  'appearance.available': 'Available themes',
  'appearance.none': 'No other themes installed.',
  'appearance.install': 'Install',
  'appearance.remove': 'Remove',
  'appearance.use': 'Use',
  'appearance.active': 'active',
  'appearance.notPublished': 'Not published yet',
  'appearance.customNote': 'A theme is colours only, so it can be exported and shared as a small file. Motion, contrast and link treatment are your own preferences and are not part of it — they live in Accessibility.',
  'appearance.screen': 'Screen',
  'appearance.orientation': 'Orientation',
  'appearance.orientationNote': 'Auto follows your device, and rotates with it — the layout is done in CSS, not by the manifest, because the OS often ignores that hint. Currently: {now}.',
  'appearance.shortcuts': 'Keyboard shortcuts',
  'orientation.auto': 'Auto — follow the device',
  'orientation.portrait': 'Always portrait',
  'orientation.landscape': 'Always landscape',
  'orientation.set': 'Orientation set to',
  'sc.palette': 'Open the command palette',
  'sc.paletteHint': 'Jump to a chat, run a tool, or open a panel',
  'sc.newChat': 'New chat',
  'sc.settings': 'Open Settings',
  'sc.help': 'Open Help',
  'sc.search': 'Search chats',
  'sc.sidebar': 'Toggle the sidebar',
  'sc.tour': 'Start the tour',
  'sc.run': 'Run',
  'sc.rebind': 'Click, then press the keys you want',
  'sc.unbound': 'Not set',
  'sc.pressKeys': 'Press keys…',
  'sc.conflict': 'That is already used by “{label}” — pick another',
  'sc.reset': 'Reset all shortcuts',
  'sc.resetDone': 'Shortcuts reset to their defaults',
  'theme.create': 'Create a theme',
  'theme.createBtn': 'Create',
  'theme.edit': 'Edit theme',
  'theme.editExisting': 'Edit a theme',
  'theme.delete': 'Delete this theme',
  'theme.deleted': 'Theme deleted',
  'theme.name': 'Name',
  'theme.nameHint': 'Evening reading',
  'theme.base': 'Start from',
  'theme.dark': 'Dark',
  'theme.light': 'Light',
  'theme.custom': 'yours',
  'theme.inUse': 'In use',
  'theme.export': 'Export',
  'theme.exportFailed': 'Could not export that palette',
  'appearance.palettes': 'Palettes',
  'appearance.a11yPointer': 'Motion, contrast and link treatment are under Accessibility — they are your preferences, not part of a palette.',
  'theme.save': 'Save changes',
  'theme.cancel': 'Cancel',
  'theme.saved': 'Theme saved',
  'theme.savedWithWarn': 'Saved — a pair is below the guideline',
  'theme.pass': 'Every pair reads comfortably.',
  'theme.warn': 'Readable, with a caveat:',
  'theme.fail': 'This palette cannot be saved — a pair is unreadable:',
  'theme.needs': 'needs',
  'theme.blocked': 'Fix the unreadable pair first',
  'theme.exportThis': 'Export',
  'theme.import': 'Import',
  'theme.imported': 'Theme imported',
  'theme.badFile': 'That file could not be read',
  'theme.code': 'Code highlighting',
  'theme.codeApplied': 'Code palette applied',
  'theme.codeNote': 'A separate choice from the interface theme — read in Paper, write code in One Dark. Only offered while the syntax-highlighting component is installed.',
  'a11y.title': 'Accessibility',
  'a11y.motion': 'Motion',
  'a11y.motionLabel': 'Animation',
  'a11y.motionAuto': 'Follow my system setting',
  'a11y.motionOff': 'Off',
  'a11y.motionReduced': 'Reduced',
  'a11y.motionMore': 'More animated',
  'a11y.motionNote': 'Off and Reduced always win. “More animated” still stops if your system asks for reduced motion.',
  'a11y.links': 'Links',
  'a11y.linksLabel': 'Link and button text',
  'a11y.linksAccent': 'Accent colour',
  'a11y.linksUnderline': 'Underlined',
  'a11y.contrast': 'Contrast',
  'a11y.contrastLabel': 'Contrast',
  'a11y.contrastAuto': 'Normal',
  'a11y.contrastMore': 'Stronger borders and text',
  'a11y.contrastNote': 'Stronger contrast thickens borders and lifts dim text. It is applied on top of the active theme.',
  'a11y.systemNote': 'These work with nothing installed — they are plain CSS and a few attributes. The accessibility component in Components adds screen-reader behaviour and other assistive-technology options.',
  'a11y.emphasisLabel': 'Make links and buttons stand out',
  'a11y.emphasisNone': 'By colour only',
  'a11y.emphasisBold': 'Bold',
  'a11y.emphasisHighlight': 'Highlighted',
  'a11y.emphasisNote': 'Colour alone is not a cue everyone can use. Bold or highlight adds a second signal.',
  'a11y.vision': 'Colour vision',
  'a11y.visionLabel': 'Palette',
  'a11y.visionNone': 'Default colours',
  'a11y.visionDeuter': 'Deuteranopia (green-weak)',
  'a11y.visionProtan': 'Protanopia (red-weak)',
  'a11y.visionTritan': 'Tritanopia (blue-yellow)',
  'a11y.visionAchrom': 'No colour (achromatopsia)',
  'a11y.visionNote': 'Remaps the colours that carry meaning — success, warning, danger — to hues that stay distinguishable. It does not filter the whole interface, so a custom theme keeps its own look. Colour is never the only cue: the app also says these in words.',
  'a11y.report': 'What is being applied',
  'a11y.srcOs': 'your system',
  'a11y.srcYou': 'you chose it',
  'a11y.srcOff': 'default',
  'a11y.component': 'Screen readers',
  'a11y.componentOn': 'The accessibility component is on — replies are announced once, the conversation and chat list are labelled, and focus stays where you put it.',
  'a11y.componentOff': 'Install the accessibility component in Components to add screen-reader behaviour on top of these settings.',
  'language.title': 'Language',
  'language.active': 'Interface language',
  'language.current': 'Language',
  'language.available': 'Available languages',
  'language.inUse': 'in use',
  'language.installed': 'installed',
  'language.notInstalled': 'not added',
  'language.notPublished': 'not published yet',
  'language.notPublishedYet': 'That language is not published yet',
  'language.downloading': 'Downloading',
  'language.note': 'English is built in. Choosing another language adds its pack, which replaces the interface text in one step rather than substituting word by word. A pack ships with the app version, so it keeps in step with the app. A phrase a pack is missing is shown in English.',
  'language.downloadTitle': 'Add this language?',
  'language.downloadBody': 'Aira will fetch the {name} pack. Packs are versioned with the app, so it matches this build exactly.',
  'language.download': 'Add',
  'language.downloaded': 'added',
  'language.remove': 'Remove',
  'language.removed': 'removed — the pack data is gone, your choice is unchanged',
  'language.use': 'Use',
  'language.builtIn': 'built in',
  'language.coverage': 'translated',
  'language.missing': 'Strings this pack is missing',
  'language.missingNone': 'English is built in — nothing falls back.',
  'language.missingClean': 'This pack covers every string the app asks for.',
  'language.missingSome': '{n} lookups fell back to English across {count} key(s). They are listed here rather than shown silently.',
  'language.missingClear': 'Clear this list',
  'language.errNotPublished': 'That pack is not published yet',
  'language.errUnreachable': 'Could not reach the pack — offline, or this is the single-file build',
  'language.errEmpty': 'That pack arrived empty',
  'language.errGeneric': 'That pack could not be used',
  'language.versioned': 'Packs are fetched for v{v} — the app version is in the URL, so there is no separate pack version to check.',
  'components.title': 'Components',
  'components.installed': 'Installed',
  'components.none': 'No components installed.',
  'components.on': ' enabled',
  'components.off': ' disabled — using the built-in fallback',
  'components.offFallsBack': 'off →',
  'life.on': 'on',
  'life.disabled': 'disabled',
  'life.deleted': 'deleted',
  'life.install': 'Install',
  'life.enable': 'Enable',
  'life.disable': 'Disable',
  'life.delete': 'Delete',
  'life.update': 'Update',
  'life.auto': 'Update automatically',
  'life.autoOn': 'will update automatically when a catalog offers one',
  'life.autoOff': 'will not update automatically',
  'life.autoNoop': 'no effect until a remote catalog exists',
  'life.update.bundled': 'bundled with the app — updates arrive with the app, not on their own',
  'life.update.remote': 'check the catalog for a newer version',
  'life.updateChecked': 'Bundled — nothing to fetch yet',
  'life.enabled': 'enabled',
  'life.disabledMsg': 'disabled — the payload is kept, the space is not reclaimed',
  'life.deleted.evicted': 'deleted — the cached copy was removed and the space reclaimed',
  'life.deleted.cached': 'deleted — nothing was cached to reclaim',
  'life.deleted.noPayload': 'deleted — it is part of the app, so there was no separate payload to reclaim',
  'life.reinstallNote': 'will be fetched again on next use',
  'life.a11yDeleted': 'Deleted. Installing it again costs nothing but a re-enable — it is part of the app.',
  'life.highlightDesc': 'Colours code blocks. Turned off, code is shown plain.',
  'components.behaviour': 'Behaviour',
  'components.onTag': 'on',
  'components.turnOn': 'Turn on',
  'components.turnOff': 'Turn off',
  'components.a11yOffNote': 'Off — the core preferences in General → Accessibility still work; this only adds the screen-reader layer.',
  'a11yComp.conversation': 'Conversation',
  'a11yComp.chats': 'Chats',
  'a11yComp.you': 'You',
  'a11yComp.aira': 'Aira',
  'a11yComp.tool': 'Tool result',
  'a11yComp.rLive': 'Replies are announced once',
  'a11yComp.rLiveDetail': 'A dedicated live region — the message list is rebuilt on every render, so announcing from it would repeat the whole conversation.',
  'a11yComp.rRoles': 'The conversation and chat list are labelled',
  'a11yComp.rRolesDetail': 'Each message is an article named by its author and time; the list is named too.',
  'a11yComp.rFocus': 'Focus stays where you put it',
  'a11yComp.rFocusDetail': 'After a send, focus returns to the composer instead of being dropped.',
  'a11yComp.rQuiet': 'Nothing is announced twice',
  'a11yComp.rQuietDetail': 'A re-render is silent. Only a real event speaks.',
  'components.planned': 'Also planned',
  'components.soon': 'coming',
  'components.note': 'Components change how the app renders something, and are heavy enough to be optional. The engine’s own libraries — the maths engine and the part-of-speech tagger — are not listed here: they are machinery the tools run on, always on, not something to customise.',
  'status.title': 'App status',
  'status.running': 'This is the version you are using.',
  'status.updateReady': 'An update is ready',
  'status.updateBody': 'A newer version has been downloaded and is waiting.',
  'status.updateMore': 'Reloading applies the new version. Nothing you have stored is touched — chats, files, memory and settings all stay as they are.',
  'status.reload': 'Reload now',
  'status.later': 'Later',
  'status.upToDate': 'Up to date',
  'status.upToDateBody': 'No update is waiting.',
  'status.install': 'Install',
  'status.installed': 'Installing…',
  'status.installDismissed': 'Install dismissed',
  'status.installTitle': 'Install the app',
  'status.installBody': 'Install it to run offline from its own window, like a native app.',
  'status.installMore': 'Installing adds a launcher and an icon, and lets the app open without the browser around it. Everything still lives on this device.',
  'status.installUnsupported': 'This browser does not support installing web apps.',
  'status.installUnavailable': 'Already installed, or the browser has not offered it yet.',
  'status.noJsTitle': 'If JavaScript is disabled',
  'status.noJsBody': 'The app needs JavaScript. If it is switched off you will see a short notice instead of the app — it is plain HTML, so it appears even when nothing else can run.',
  'status.showMore': 'Show more',
  'status.devtools': 'Developer tools',
  'status.devtoolsLabel': 'Show the Developer section in Settings',
  'status.devtoolsOn': 'Developer section shown',
  'status.devtoolsOff': 'Developer section hidden',
  'status.devtoolsNote': 'A plain log — errors, warnings and notes, with secrets already redacted. Off by default; it is a diagnostic, not a feature.',
  'status.showLess': 'Show less',
  'status.note': 'These appear here, and as a small bar at the bottom of the app when they are actionable.',
  'appearance.theme': 'Theme',
  'appearance.dark': 'Dark',
  'appearance.light': 'Light',
  'appearance.system': 'Match system',

  'language.title': 'Language',
  'language.blurb': 'More languages can be added without touching the app — only a string table is needed.',
  'language.current': 'Interface language',

  'data.title': 'Data',
  'data.blurb': 'Everything lives in this browser. Export takes a copy; import replaces what is here.',
  'data.export': 'Export data',
  'data.import': 'Import',
  'storage.title': 'Storage',
  'storage.used': 'Storage used',
  'storage.measuring': 'Measuring…',
  'storage.noEstimate': 'This browser does not report storage usage.',
  'storage.of': 'of',
  'storage.profiles': 'Profiles on this device',
  'storage.current': 'current',
  'storage.locked': 'locked',
  'storage.open': 'no password',
  'storage.move': 'Move your data',
  'storage.dangerOne': 'Delete this profile',
  'storage.dangerAll': 'Delete everything',
  'storage.deleteOne': 'Delete this profile',
  'storage.deleteAll': 'Delete everything',
  'storage.deleteTitle': 'Delete this profile?',
  'storage.wipeTitle': 'Delete everything?',
  'storage.wipeBody': 'this is the only profile, so there is nothing else to keep',
  'storage.wipeConfirm': 'Delete everything',
  'storage.confirm': 'Confirm',
  'storage.cancel': 'Cancel',
  'storage.password': 'Password',
  'storage.passwordTitle': 'Enter your password',
  'storage.passwordBody': 'This profile is locked. Deleting it needs the same password that opens it — otherwise a locked profile could be destroyed without it.',
  'storage.wrongPassword': 'That password is not right',
  'storage.deleteNote': 'This removes the profile, its chats, workspaces, memory and files. Other profiles are untouched.',
  'storage.wipeNote': 'This is the last profile, so this removes everything: all profiles, chats, workspaces, memory, files and settings.',
  'storage.deleted': 'Profile deleted',
  'storage.wiped': 'Everything deleted',
  'data.reset': 'Reset all',
  'data.storage': 'Storage',

  'backend.title': 'Backend',
  'backend.blurb': 'Empty uses the built-in local backend (offline). Point it at an endpoint implementing the same contract to run against a server.',
  'backend.base': 'API base (optional)',
  'backend.mode': 'Mode',

  'about.title': 'About',
  'about.version': 'Version',
  'about.engine': 'Engine',
  'about.engineValue': 'Zero-training rule engine — regex + naive-Bayes + fuzzy routing. No neural model.',
  'about.privacy': 'Privacy',
  'about.privacyValue': 'Frontend-only. Your chats, files and memory never leave this browser unless you point it at a backend.',

  'common.save': 'Save',
  'common.cancel': 'Cancel',
  'common.done': 'Done',
  'common.delete': 'Delete',
  'common.rename': 'Rename',
  'common.close': 'Close',
  'msg.showMore': 'Show more',
  'msg.showLess': 'Show less',
  'msg.dismiss': 'Dismiss',
  'offer.tourTitle': 'Want the quick tour?',
  'offer.tourBody': 'A five-step walk through the menu, a new chat, the palette gallery, the composer and the command palette.',
  'offer.tourDetail': 'You can take it any time from Help → Show me around. It never blocks the app, and you can leave it at any step.',
  'offer.tourGo': 'Show me around',
  'offer.componentsTitle': 'Make it yours',
  'offer.componentsBody': 'A couple of optional pieces are worth a look — syntax highlighting and the accessibility component.',
  'offer.componentsDetail': 'Both live in Settings → Components, and both are reversible: turning one off keeps it installed, deleting it reclaims the space.',
  'offer.componentsGo': 'Open Components',
  'offer.passwordTitle': 'Protect this profile',
  'offer.passwordBody': 'Right now anyone using this browser can open this profile. A password encrypts it at rest.',
  'offer.passwordDetail': 'With a password, the data on disk is unreadable without it — verification IS decryption, so there is no stored hash to test guesses against. Two-factor can be added on top.',
  'offer.passwordGo': 'Set a password',
  'common.on': 'On',
  'common.off': 'Off',
};

/* ---------------------------------------------------------------------------
   Language packs.

   A pack REPLACES the active string table WHOLESALE — one assignment, not a per-key
   fallback chain walked on every lookup. English is consulted only for a key the pack
   is missing, and a miss is recorded and reported rather than silently showing a raw
   key that nobody notices.

   Packs are versioned WITH THE APP: the URL carries APP_VERSION, there is no separate
   manifest, and the cache-busting is the app's own version. The accepted trade is that
   a pack cannot be updated on its own.
--------------------------------------------------------------------------- */

/* The whole active table, swapped in one go. Null means "English", which is built in. */
let activePack: Record<string, string> | null = null;

const misses = new Map<string, number>();
export const missCount = () => [...misses.values()].reduce((a, b) => a + b, 0);
export const missList = () => [...misses.entries()].map(([key, count]) => ({ key, count })).sort((a, b) => b.count - a.count);
export const clearMisses = () => { misses.clear(); };

/* Recorded, not silent. Once per key is enough for the console — the pane shows the
   full list with counts, which is what you actually need to fix a pack. */
function noteMiss(key: string) {
  const n = (misses.get(key) || 0) + 1;
  misses.set(key, n);
  if (n === 1) { try { console.warn('[aira] missing translation:', key); } catch (e) { } }
}

export const localePlugins = () => APP_CATALOG.filter(e => e.kind === 'locale');

/** Installed means "the pack data is here". The choice is per profile; the pack is shared. */
export const packInstalled = (id: string): boolean => !!packCache[id];

export const localeList = () => localePlugins().map(e => ({
  id: e.id, code: (e.locale && e.locale.code) || 'en-IN', name: e.name,
  dir: (e.locale && e.locale.dir) || 'ltr',
  builtin: !!e.builtIn,
  published: !e.placeholder && (!!e.builtIn || !!e.locale),
  placeholder: !!e.placeholder,
  installed: !!(e.installedByDefault || packInstalled(e.id)),
  coverage: packCoverage(e.id),
}));

const activeLocalePlugin = () => {
  const id = (state && (state.settings as any).localePlugins && (state.settings as any).localePlugins.active) || 'locale-en';
  return appCatalogEntry(id) || appCatalogEntry('locale-en');
};
export const currentLocale = (): LocaleCode => {
  const e = activeLocalePlugin();
  return ((e && e.locale && e.locale.code) || 'en-IN') as LocaleCode;
};
export const currentDir = (): 'ltr' | 'rtl' => ((activeLocalePlugin() || {}).locale || {}).dir || 'ltr';

/* ---------------- the packs ---------------- */

const PACK_KEY = (id: string) => 'locale/' + id;
const packCache: Record<string, { code: string; strings: Record<string, string> }> = {};

/** Where a pack lives. The app version is IN the URL — that is the whole versioning story. */
export const packUrl = (code: string) => asset('/locales/' + code + '.json') + '?v=' + APP_VERSION;

/** Only string→string survives; a pack is untrusted input. */
function sanitisePack(raw: any): Record<string, string> {
  const out: Record<string, string> = {};
  const src = raw && raw.strings;
  if (!src || typeof src !== 'object') return out;
  let n = 0;
  for (const k of Object.keys(src)) {
    if (n >= 5000) break;
    const v = src[k];
    if (typeof k === 'string' && typeof v === 'string' && v.length <= 2000) { out[k] = v; n++; }
  }
  return out;
}

/** How much of the interface a pack actually covers, against English. */
export function packCoverage(id: string): number | null {
  if (id === 'locale-en') return 100;
  const p = packCache[id];
  if (!p) return null;
  const total = Object.keys(en).length || 1;
  const hit = Object.keys(p.strings).filter(k => en[k] != null).length;
  return Math.round((hit / total) * 100);
}

/** Load the active pack into memory. One swap. */
export async function loadActivePack() {
  const id = activeLocaleIdSafe();
  if (id === 'locale-en') { activePack = null; return null; }
  if (packCache[id]) { activePack = packCache[id].strings; return activePack; }
  try {
    const data = await Store.get('kv', PACK_KEY(id));
    if (data && data.strings) { packCache[id] = { code: data.code, strings: data.strings }; activePack = data.strings; return activePack; }
  } catch (e) { }
  activePack = null;
  return null;
}

const activeLocaleIdSafe = () => {
  const s: any = state && state.settings;
  return (s && s.localePlugins && s.localePlugins.active) || 'locale-en';
};

/** Fetch a pack. Honest about every way it can fail. */
export async function downloadPack(id: string): Promise<{ ok: boolean; strings?: number; error?: string }> {
  const e = appCatalogEntry(id);
  const code = e && e.locale && e.locale.code;
  if (!code) return { ok: false, error: 'no-such-pack' };
  let data: any;
  try {
    const res = await fetch(packUrl(code), { cache: 'no-cache' });
    if (!res.ok) return { ok: false, error: 'not-published' };
    data = await res.json();
  } catch (err) {
    /* offline, or the single-file build, where there is no /locales next to the page */
    return { ok: false, error: 'unreachable' };
  }
  const strings = sanitisePack(data);
  if (!Object.keys(strings).length) return { ok: false, error: 'empty' };
  packCache[id] = { code, strings };
  try { await Store.set('kv', PACK_KEY(id), { id, code, strings, version: APP_VERSION, fetchedAt: Date.now() }); } catch (err) { }
  return { ok: true, strings: Object.keys(strings).length };
}

/** Forget a downloaded pack. The choice stays; the data goes. */
export async function removePack(id: string) {
  delete packCache[id];
  try { await Store.del('kv', PACK_KEY(id)); } catch (e) { }
  if (activeLocaleIdSafe() === id) { activePack = null; }
}

/* ---------------- choosing ---------------- */

export async function setLocale(code: LocaleCode | string): Promise<{ ok: boolean; needsDownload?: boolean }> {
  if (!state) return { ok: false };
  const e = localePlugins().find(x => ((x.locale && x.locale.code) === code) || x.id === code);
  if (!e) return { ok: false };
  const s: any = state.settings;
  const lp: any = s.localePlugins = s.localePlugins || { installed: {} };
  lp.installed = lp.installed || {};

  /* English is built in. Anything else has to be here first — the pane asks, we do not
     silently fall back and pretend the choice took. */
  if (!e.builtIn && !packInstalled(e.id)) return { ok: false, needsDownload: true };

  lp.active = e.id;
  lp.installed[e.id] = true;
  s.locale = (e.locale && e.locale.code) || 'en-IN';
  await loadActivePack();
  if (typeof document !== 'undefined') {
    document.documentElement.setAttribute('lang', currentLocale());
    document.documentElement.setAttribute('dir', currentDir());
    applyStaticI18n();          // the partials' own text is not re-rendered by the app
  }
  save();
  return { ok: true };
}

/* ---------------- t ----------------
   The hot path: one object lookup against the active table. English is consulted ONLY
   on a miss, and the miss is recorded. */
export function t(key: string, vars?: Record<string, any>): string {
  let s: string | undefined;
  if (activePack) {
    s = activePack[key];
    if (s == null) { noteMiss(key); s = en[key]; }
  } else {
    s = en[key];
  }
  if (s == null) { if (activePack) { /* already noted */ } else noteMiss(key); s = key; }
  if (vars) for (const k of Object.keys(vars)) s = s.replace(new RegExp('\\{' + k + '\\}', 'g'), String(vars[k]));
  return s;
}

/* Static HTML in the partials never passes through t() on its own, so its text stays
   English in every language unless it is marked. `data-i18n` sets the text,
   `data-i18n-attr="attr:key,attr:key"` sets attributes (placeholder, aria-label, title). */
export function applyStaticI18n(root: any = (typeof document !== 'undefined' ? document : null)) {
  if (!root || !root.querySelectorAll) return;
  for (const el of Array.from(root.querySelectorAll('[data-i18n]')) as any[]) {
    const k = el.getAttribute('data-i18n');
    if (k) el.textContent = t(k);
  }
  for (const el of Array.from(root.querySelectorAll('[data-i18n-attr]')) as any[]) {
    for (const pair of String(el.getAttribute('data-i18n-attr') || '').split(',')) {
      const i = pair.indexOf(':');
      if (i < 1) continue;
      const attr = pair.slice(0, i).trim(), key = pair.slice(i + 1).trim();
      if (attr && key) el.setAttribute(attr, t(key));
    }
  }
}

export function initI18n() {
  if (typeof document !== 'undefined') {
    document.documentElement.setAttribute('lang', currentLocale());
    document.documentElement.setAttribute('dir', currentDir());
  }
}
