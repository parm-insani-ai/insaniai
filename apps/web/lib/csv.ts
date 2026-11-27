/** Minimal CSV reader: quoted fields, doubled quotes, commas and newlines in quotes. */
export function parseCsv(text: string): string[][] {
  const rows: string[][] = [];
  let row: string[] = [];
  let field = "";
  let quoted = false;
  const src = text.replace(/^﻿/, "");
  for (let i = 0; i < src.length; i++) {
    const c = src[i];
    if (quoted) {
      if (c === '"' && src[i + 1] === '"') {
        field += '"';
        i++;
      } else if (c === '"') quoted = false;
      else field += c;
    } else if (c === '"') quoted = true;
    else if (c === ",") {
      row.push(field);
      field = "";
    } else if (c === "\n" || c === "\r") {
      if (c === "\r" && src[i + 1] === "\n") i++;
      row.push(field);
      field = "";
      if (row.some((f) => f.trim())) rows.push(row);
      row = [];
    } else field += c;
  }
  row.push(field);
  if (row.some((f) => f.trim())) rows.push(row);
  return rows;
}

const ALIASES: Record<string, string> = {
  name: "legal_name", company: "legal_name", "company name": "legal_name", "legal name": "legal_name",
  "operating name": "operating_name", trade: "trades", email: "public_email", phone: "public_phone",
  telephone: "public_phone", url: "website", town: "city",
};
const COLUMNS = ["legal_name", "operating_name", "trades", "website", "city", "province", "public_email", "public_phone"];

export type CompanyRow = { legal_name: string; trades: string[] } & Record<string, string | string[]>;

/** Maps a CSV with a header row to import rows. Throws with a plain message if unusable. */
export function csvToCompanies(text: string): { rows: CompanyRow[]; ignoredColumns: string[] } {
  const [header, ...lines] = parseCsv(text);
  if (!header) throw new Error("The file is empty.");
  const keys = header.map((h) => {
    const k = h.trim().toLowerCase().replace(/_/g, " ");
    return ALIASES[k] ?? k.replace(/ /g, "_");
  });
  if (!keys.includes("legal_name"))
    throw new Error('No company name column found. The first row must include "legal_name" (or "name").');
  const rows = lines
    .map((line) => {
      const row: CompanyRow = { legal_name: "", trades: [] };
      keys.forEach((k, i) => {
        const v = (line[i] ?? "").trim();
        if (!COLUMNS.includes(k) || !v) return;
        if (k === "trades") row.trades = v.split(/[;|]/).map((t) => t.trim()).filter(Boolean);
        else row[k] = v;
      });
      return row;
    })
    .filter((r) => r.legal_name);
  if (!rows.length) throw new Error("No rows with a company name were found.");
  return { rows, ignoredColumns: header.filter((_, i) => !COLUMNS.includes(keys[i])).map((h) => h.trim()) };
}
