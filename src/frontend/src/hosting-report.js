export const MAX_REPORT = 131072;
const LIMIT = 50;
const AVAIL = new Set(["ONLINE", "OFFLINE", "UNKNOWN", "TEMP_UNKNOWN"]);
const STATES = new Set(["finished", "running", "skipped", "disabled", "waiting", "unknown"]);
const number = v => Number.isSafeInteger(v) && v >= 0 ? v : null;
const name = v => typeof v === "string" && !v.includes("://") ? v.split(/[\\/]/).at(-1).replace(/[\x00-\x1f\x7f]/g, "").slice(0,200) : "";
const host = v => typeof v === "string" && /^[a-zA-Z0-9.-]{1,253}$/.test(v) ? v.toLowerCase() : "";
const object = v => v !== null && typeof v === "object" && !Array.isArray(v);
const rowsValid = rows => Array.isArray(rows) && rows.length <= LIMIT && rows.every(object);
export function parseHostingReport(input) {
  if (typeof input !== "string" || input.length > MAX_REPORT) throw new Error("Report troppo grande.");
  let r;
  try { r = JSON.parse(input); } catch { throw new Error("JSON non valido."); }
  if (!object(r) || r.schema !== "hs-jd-report-v1" || !rowsValid(r.linkgrabber) || !rowsValid(r.downloads) ||
      typeof r.captured_at !== "string" || !/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:Z|\+00:00)$/.test(r.captured_at) ||
      !Number.isFinite(Date.parse(r.captured_at)) || typeof r.linkgrabber_truncated !== "boolean" ||
      typeof r.downloads_truncated !== "boolean") throw new Error("Formato del report non riconosciuto.");
  return {
    captured_at: r.captured_at, linkgrabber_truncated: r.linkgrabber_truncated, downloads_truncated: r.downloads_truncated,
    linkgrabber: r.linkgrabber.map(x => ({name: name(x.name), host: host(x.host), total: number(x.total),
      availability: AVAIL.has(x.availability) ? x.availability : "UNKNOWN"})),
    downloads: r.downloads.map(x => ({name: name(x.name), host: host(x.host), total: number(x.total),
      loaded: number(x.loaded), speed: number(x.speed), state: STATES.has(x.state) ? x.state : "unknown"})),
  };
}

export function groupArchiveParts(rows) {
  const groups = new Map();
  for (const row of rows) {
    if (!row.host || !row.name) continue;
    const rar = /^(.*)\.part(\d{1,4})\.rar$/i.exec(row.name);
    const split = /^(.*\.(?:zip|7z|rar))\.(\d{3,4})$/i.exec(row.name);
    const m = rar || split;
    if (!m || !m[1] || Number(m[2]) < 1) continue;
    const type = rar ? "part-rar" : "split";
    const key = JSON.stringify([row.host, type, m[1]]);
    if (!groups.has(key)) groups.set(key, { name: m[1], host: row.host, type, parts: new Set() });
    groups.get(key).parts.add(Number(m[2]));
  }
  return [...groups.values()].map(g => {
    const parts = [...g.parts].sort((a,b) => a-b);
    // Show gaps between observed parts only; never infer archive completeness.
    const gaps = [];
    for (let i=1;i<parts.length;i++) if (parts[i] > parts[i-1]+1) gaps.push([parts[i-1]+1, parts[i]-1]);
    return {...g, parts, gaps};
  });
}
