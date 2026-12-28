// Aira · src/api/version.ts
// Re-exported from the single config source. The version used to be written here
// AND in package.json; now config/app.config.json owns it and the build checks
// that package.json agrees.
export { APP_VERSION } from '../config.js';
