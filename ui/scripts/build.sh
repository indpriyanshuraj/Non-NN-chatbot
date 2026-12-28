#!/usr/bin/env bash
# The production build.
#
# rolldown's native binding allocates outside the JS heap, so on a machine with a
# tight `ulimit -v` it aborts with "memory allocation failed" even though the JS
# heap is fine. Lift the virtual-memory limit for this process only, and keep the
# JS heap bounded so the two do not fight over the same address space. Both are
# no-ops on an unconstrained machine.
set -euo pipefail
ulimit -v unlimited 2>/dev/null || true
export NODE_OPTIONS="${NODE_OPTIONS:-} --max-old-space-size=1024"
node scripts/validate-catalogs.mjs
npx vite build
node scripts/build-standalone.mjs
