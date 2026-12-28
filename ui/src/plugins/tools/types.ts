// aira · src/plugins/tools/types.ts
// Plugins — the MCP-style family.
//
// An app plugin (../registry.ts) makes the app itself work. A PLUGIN adds
// capabilities the assistant can invoke: it declares the tools it registers and,
// separately, the individual functions a user may allow or deny. Installing a
// plugin never grants every function it ships.

export type ToolFunction = {
  id: string;          // stable id, used as the permission key
  label: string;       // what the user sees in the permission list
  tool: string;        // the registry tool name this function exposes
};

export type ToolPluginManifest = {
  id: string;
  name: string;
  category: string;            // see CATEGORIES
  description: string;
  version: string;
  size: number;                // bytes, for the marketplace card
  license: string;
  source: 'bundled' | 'remote';
  url?: string;                // remote: where the module lives
  sri?: string;                // remote: subresource-integrity hash
  provides: ToolFunction[];
  capabilities: string[];      // runtime caps the tools need (e.g. net.web)
  /* DECLARED, not inferred: this pack's tools cannot work without a connection. Offline
     they stay VISIBLE and are disabled with a plain reason — hiding them reads as broken. */
  requiresOnline?: boolean;
  installedByDefault?: boolean;
  tags?: string[];
  thirdParty?: boolean;        // shows the unsigned/third-party warning
  placeholder?: boolean;       // catalogued for later; not published, cannot be installed
};

export type ToolPlugin = ToolPluginManifest & { module?: any };
