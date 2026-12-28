// Tiny indirection so main.ts can trigger a send without importing chatops
// (a dynamic import there produced a chunk that broke the standalone build).
export const bus: { send: ((chatId: string, text: string) => Promise<any>) | null } = { send: null };
