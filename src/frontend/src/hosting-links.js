// Pure URL analysis. Never fetch, resolve, follow or persist user-supplied links.
export const MAX_LINKS = 50;
export const MAX_INPUT = 65536;
const MAX_URL = 4096;
const FILE_SUFFIX = /\.(?:zip|rar|7z|tar|gz|bz2|xz|zst|iso|bin|pdf|txt|csv|json|mp3|flac|ogg|mp4|mkv|webm|png|jpg|jpeg|deb|rpm|msi|exe|apk|dmg|appimage)$/i;
const MAGNET_HASH = /^(?:[a-f0-9]{40}|[a-z2-7]{32})$/i;

export function analyzeHostingLinks(input) {
  if (typeof input !== "string" || input.length > MAX_INPUT) {
    return { rows: [], error: "Testo troppo lungo (massimo 65.536 caratteri)." };
  }
  const lines = input.split(/\r?\n/).map((value, i) => ({ value: value.trim(), line: i + 1 })).filter(x => x.value);
  if (lines.length > MAX_LINKS) return { rows: [], error: "Massimo 50 collegamenti per analisi." };
  const seen = new Set();
  const rows = lines.map(({value, line}) => {
    const row = { line, value, kind: "invalid", host: "", duplicate: false };
    if (value.length > MAX_URL || /[\s\u0000-\u001f\u007f]/u.test(value) || value.includes("\\")) return row;
    let url;
    try { url = new URL(value); } catch { return row; }
    if (url.protocol === "magnet:") {
      const topics = url.searchParams.getAll("xt");
      if (topics.length === 1 && /^urn:btih:/i.test(topics[0]) && MAGNET_HASH.test(topics[0].slice(9))) {
        row.kind = "magnet";
      }
    } else if (/^https?:\/\//i.test(value) && ["http:", "https:"].includes(url.protocol) && url.hostname && !url.username && !url.password) {
      row.host = url.hostname;
      // Fragments and query strings are not evidence of a direct file.
      row.kind = FILE_SUFFIX.test(url.pathname) ? "file_candidate" : "web_page";
    }
    if (row.kind !== "invalid") {
      row.duplicate = seen.has(value);
      seen.add(value);
    }
    return row;
  });
  return { rows, error: "" };
}

export function eligibleHttpLinks(rows) {
  return rows.filter(r => !r.duplicate && ["file_candidate", "web_page"].includes(r.kind)).map(r => r.value);
}
