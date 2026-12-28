// Aira · src/config.ts
// The runtime view of config/app.config.json. One file to import from, so no
// module reaches into the raw JSON and no identity value is written twice.
import cfg from '../config/app.config.json';

export const APP_NAME = cfg.name;
export const APP_SHORT = cfg.shortName;
export const APP_VERSION = cfg.version;
export const APP_DESCRIPTION = cfg.description;
export const APP_LOCALE = cfg.locale;
export const APP_THEME_COLOR = cfg.themeColor;

/* Deliberately frozen identifiers — see the `frozen` block in the config. */
export const BACKUP_FORMAT = cfg.frozen.backupFormat;
export const DEBUG_NAMESPACE = cfg.frozen.debugNamespace;
