// Incremental Server-Sent Events parser used by the streaming transports.
// Kept in its own module so the transport code can be tested and reused.

export function parseSseBuffer(buffer, onEvent) {
  let remaining = buffer;
  let sepIdx;
  while ((sepIdx = remaining.indexOf("\n\n")) !== -1) {
    const block = remaining.slice(0, sepIdx);
    remaining = remaining.slice(sepIdx + 2);
    let eventName = "message";
    const dataLines = [];
    for (const line of block.split("\n")) {
      if (line.startsWith("event:")) eventName = line.slice(6).trim();
      else if (line.startsWith("data:")) dataLines.push(line.slice(5).trimStart());
    }
    if (!dataLines.length) continue;
    try {
      onEvent(eventName, JSON.parse(dataLines.join("\n")));
    } catch {
      // Ignore malformed SSE chunk
    }
  }
  return remaining;
}
