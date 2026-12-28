// XSS-safe markdown renderer built strictly via DOM nodes (zero innerHTML).
// Treats fetched or echoed content as untrusted data only (build-plan §14).

const SAFE_URL_PROTOCOLS = new Set(["http:", "https:"]);

function appendInline(parent, text) {
  // Tokenize inline code, bold+italic, bold, underline, italic, and markdown links safely (zero innerHTML).
  const pattern = /(`[^`\n]+`|\*\*\*[^*\n]+\*\*\*|\*\*[^*\n]+\*\*|__[^_\n]+__|\*[^*\n]+\*|\[[^\]\n]+\]\(([^)\s]+)\))/g;
  let lastIndex = 0;
  let match;
  while ((match = pattern.exec(text)) !== null) {
    if (match.index > lastIndex) {
      parent.appendChild(document.createTextNode(text.slice(lastIndex, match.index)));
    }
    const token = match[0];
    if (token.startsWith("`") && token.endsWith("`")) {
      const el = document.createElement("code");
      el.textContent = token.slice(1, -1);
      parent.appendChild(el);
    } else if (token.startsWith("***") && token.endsWith("***")) {
      const strong = document.createElement("strong");
      const em = document.createElement("em");
      em.textContent = token.slice(3, -3);
      strong.appendChild(em);
      parent.appendChild(strong);
    } else if (token.startsWith("**") && token.endsWith("**")) {
      const el = document.createElement("strong");
      el.textContent = token.slice(2, -2);
      parent.appendChild(el);
    } else if (token.startsWith("__") && token.endsWith("__")) {
      const el = document.createElement("u");
      el.textContent = token.slice(2, -2);
      parent.appendChild(el);
    } else if (token.startsWith("*") && token.endsWith("*")) {
      const el = document.createElement("em");
      el.textContent = token.slice(1, -1);
      parent.appendChild(el);
    } else if (token.startsWith("[")) {
      const closeBracket = token.indexOf("](");
      const label = token.slice(1, closeBracket);
      const href = match[2];
      const safeHref = validateSafeUrl(href);
      if (safeHref) {
        const a = document.createElement("a");
        a.href = safeHref;
        a.target = "_blank";
        a.rel = "noopener noreferrer";
        a.textContent = label;
        parent.appendChild(a);
      } else {
        parent.appendChild(document.createTextNode(token));
      }
    }
    lastIndex = pattern.lastIndex;
  }
  if (lastIndex < text.length) {
    parent.appendChild(document.createTextNode(text.slice(lastIndex)));
  }
}

export function validateSafeUrl(rawUrl) {
  if (!rawUrl || typeof rawUrl !== "string") return null;
  try {
    const parsed = new URL(rawUrl, window.location.origin);
    if (!SAFE_URL_PROTOCOLS.has(parsed.protocol)) return null;
    return parsed.href;
  } catch {
    return null;
  }
}

export function renderMarkdown(container, markdownText) {
  const frag = document.createDocumentFragment();
  const lines = String(markdownText || "").replace(/\r\n/g, "\n").split("\n");

  let inCode = false;
  let codeLines = [];
  let currentList = null;
  let listType = null;
  let paragraphLines = [];

  const flushParagraph = () => {
    if (!paragraphLines.length) return;
    const p = document.createElement("p");
    appendInline(p, paragraphLines.join(" "));
    frag.appendChild(p);
    paragraphLines = [];
  };

  const flushList = () => {
    if (!currentList) return;
    frag.appendChild(currentList);
    currentList = null;
    listType = null;
  };

  for (const line of lines) {
    if (line.trim().startsWith("```")) {
      flushParagraph();
      flushList();
      if (inCode) {
        const pre = document.createElement("pre");
        const code = document.createElement("code");
        code.textContent = codeLines.join("\n");
        pre.appendChild(code);
        frag.appendChild(pre);
        codeLines = [];
        inCode = false;
      } else {
        inCode = true;
      }
      continue;
    }

    if (inCode) {
      codeLines.push(line);
      continue;
    }

    const trimmed = line.trim();
    if (!trimmed) {
      flushParagraph();
      flushList();
      continue;
    }

    const headingMatch = /^(#{1,4})\s+(.+)$/.exec(trimmed);
    if (headingMatch) {
      flushParagraph();
      flushList();
      const level = Math.min(4, Math.max(3, headingMatch[1].length + 1));
      const h = document.createElement(`h${level}`);
      appendInline(h, headingMatch[2]);
      frag.appendChild(h);
      continue;
    }

    const quoteMatch = /^>\s+(.+)$/.exec(trimmed);
    if (quoteMatch) {
      flushParagraph();
      flushList();
      const bq = document.createElement("blockquote");
      appendInline(bq, quoteMatch[1]);
      frag.appendChild(bq);
      continue;
    }

    const ulMatch = /^[-*]\s+(.+)$/.exec(trimmed);
    if (ulMatch) {
      flushParagraph();
      if (listType !== "ul") {
        flushList();
        currentList = document.createElement("ul");
        listType = "ul";
      }
      const li = document.createElement("li");
      appendInline(li, ulMatch[1]);
      currentList.appendChild(li);
      continue;
    }

    const olMatch = /^\d+\.\s+(.+)$/.exec(trimmed);
    if (olMatch) {
      flushParagraph();
      if (listType !== "ol") {
        flushList();
        currentList = document.createElement("ol");
        listType = "ol";
      }
      const li = document.createElement("li");
      appendInline(li, olMatch[1]);
      currentList.appendChild(li);
      continue;
    }

    flushList();
    paragraphLines.push(trimmed);
  }

  if (inCode && codeLines.length) {
    const pre = document.createElement("pre");
    const code = document.createElement("code");
    code.textContent = codeLines.join("\n");
    pre.appendChild(code);
    frag.appendChild(pre);
  }
  flushParagraph();
  flushList();

  container.replaceChildren(frag);
}
