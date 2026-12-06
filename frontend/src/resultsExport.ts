interface CellObject {
  type: StringConstructor | NumberConstructor;
  value: string | number;
  wrap?: boolean;
  fontWeight?: "bold";
  backgroundColor?: string;
  textColor?: string;
}
type SheetData = CellObject[][];

export interface ExportJob {
  title: string;
  company: string;
  location: string;
  source: string;
  source_id: string;
  url: string;
  posting_date: string;
  filter_status: string;
  exclusion_reasons: string[];
  description: string;
  retrieved_at?: string;
  verification_status?: string;
  evidence_url?: string;
}

export interface ExportContext {
  profile: string;
  completedAt: string;
  exportedAt: string;
  scope: string;
  complete: boolean;
  counts: { raw: number; duplicates: number; passed: number; needs_review: number; excluded_by_reason: Record<string, number> };
  sourceErrors: Array<{ source_id: string; message: string }>;
}

const headers = ["Job title", "Company", "Location", "Source", "Source ID", "Posting URL",
  "Posting date", "Filter status", "Exclusion reasons", "Verification status",
  "Retrieved at (UTC)", "Evidence URL", "Description"];

function jobValues(job: ExportJob): string[] {
  return [job.title, job.company, job.location, job.source, job.source_id, job.url,
    job.posting_date, job.filter_status, job.exclusion_reasons.join("; "),
    job.verification_status ?? "Application status unverified", job.retrieved_at ?? "",
    job.evidence_url ?? job.url, job.description].map((value) => String(value ?? ""));
}

function csvCell(value: string): string {
  // Quoting alone does not stop spreadsheet applications from evaluating formulas.
  value = value.replace(/[\u0000-\u0008\u000B\u000C\u000E-\u001F\uFFFE\uFFFF]/gu, "");
  const safe = /^[\s\uFEFF]*[=+\-@]/u.test(value) || /^[\t\r\n]/u.test(value) ? `'${value}` : value;
  return `"${safe.replaceAll('"', '""')}"`;
}

export function resultsCsv(jobs: ExportJob[]): string {
  return "\uFEFF" + [headers, ...jobs.map(jobValues)].map((row) => row.map(csvCell).join(",")).join("\r\n") + "\r\n";
}

function textCell(value: unknown): CellObject {
  // XLSX strings stay literal, including values beginning with =, +, -, or @.
  const text = String(value ?? "").replace(/[\u0000-\u0008\u000B\u000C\u000E-\u001F\uFFFE\uFFFF]/gu, "").replace(/[\uD800-\uDFFF]/gu, "\uFFFD").slice(0, 32767).replace(/[\uD800-\uDBFF]$/u, "");
  return { type: String, value: text, wrap: true };
}

const headerCell = (value: string): CellObject => ({ ...textCell(value), fontWeight: "bold", backgroundColor: "#183B3B", textColor: "#FFFFFF" });

export async function resultsWorkbook(jobs: ExportJob[], context: ExportContext): Promise<Blob> {
  // ZIP creation runs locally without workers, external services, formulas or macros.
  const { zipSync, strToU8 } = await import("fflate");
  const data: SheetData = [headers.map(headerCell), ...jobs.map((job) => jobValues(job).map(textCell))];
  const summary: SheetData = [
    [headerCell("Search summary"), headerCell("Value")],
    [textCell("Profile"), textCell(context.profile)],
    [textCell("Export scope"), textCell(context.scope)],
    [textCell("Exported rows"), { type: Number, value: jobs.length }],
    [textCell("Search completed (UTC)"), textCell(context.completedAt)],
    [textCell("Export created (UTC)"), textCell(context.exportedAt)],
    [textCell("Search completeness"), textCell(context.complete ? "Complete" : "Incomplete: see source errors below")],
    [textCell("Whole-search raw results"), { type: Number, value: context.counts.raw }],
    [textCell("Whole-search duplicates"), { type: Number, value: context.counts.duplicates }],
    [textCell("Whole-search passed"), { type: Number, value: context.counts.passed }],
    [textCell("Whole-search needs review"), { type: Number, value: context.counts.needs_review }],
    [textCell("Verification"), textCell("Retrieved listings do not prove an application is still open.")],
    [textCell("Text limits"), textCell("XLSX cells are limited to 32,767 characters. CSV preserves longer text.")],
    [], [headerCell("Exclusion reason (whole search)"), headerCell("Count")],
    ...Object.entries(context.counts.excluded_by_reason).map(([reason, count]) => [textCell(reason), { type: Number, value: count }] as CellObject[]),
    [], [headerCell("Source errors"), headerCell("Message")],
    ...(context.sourceErrors.length ? context.sourceErrors.map((error) => [textCell(error.source_id), textCell(error.message)]) : [[textCell("None"), textCell("")]]),
  ];
  const ns = "http://schemas.openxmlformats.org/spreadsheetml/2006/main";
  const rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships";
  const files: Record<string, Uint8Array> = {};
  const add = (name: string, xml: string) => { files[name] = strToU8(`<?xml version="1.0" encoding="UTF-8" standalone="yes"?>${xml}`); };
  const escape = (value: string | number) => String(value).replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;").replaceAll('"', "&quot;").replaceAll("'", "&apos;");
  const columnName = (index: number) => {
    let value = index + 1;
    let name = "";
    while (value) { name = String.fromCharCode(65 + (value - 1) % 26) + name; value = Math.floor((value - 1) / 26); }
    return name;
  };
  const sheet = (rows: SheetData, widths: number[]) => `<worksheet xmlns="${ns}"><sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/></sheetView></sheetViews><cols>${widths.map((width, index) => `<col min="${index + 1}" max="${index + 1}" width="${width}" customWidth="1"/>`).join("")}</cols><sheetData>${rows.map((row, rowIndex) => `<row r="${rowIndex + 1}">${row.map((cell, colIndex) => {
    const address = `${columnName(colIndex)}${rowIndex + 1}`;
    const style = cell.fontWeight === "bold" ? 1 : 0;
    return cell.type === Number
      ? `<c r="${address}" s="${style}"><v>${Number(cell.value)}</v></c>`
      : `<c r="${address}" s="${style}" t="inlineStr"><is><t xml:space="preserve">${escape(cell.value)}</t></is></c>`;
  }).join("")}</row>`).join("")}</sheetData></worksheet>`;
  add("[Content_Types].xml", `<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/><Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/><Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/><Override PartName="/xl/worksheets/sheet2.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/></Types>`);
  add("_rels/.rels", `<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="${rel}/officeDocument" Target="xl/workbook.xml"/></Relationships>`);
  add("xl/workbook.xml", `<workbook xmlns="${ns}" xmlns:r="${rel}"><sheets><sheet name="Jobs" sheetId="1" r:id="rId1"/><sheet name="Search summary" sheetId="2" r:id="rId2"/></sheets></workbook>`);
  add("xl/_rels/workbook.xml.rels", `<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="${rel}/worksheet" Target="worksheets/sheet1.xml"/><Relationship Id="rId2" Type="${rel}/worksheet" Target="worksheets/sheet2.xml"/><Relationship Id="rId3" Type="${rel}/styles" Target="styles.xml"/></Relationships>`);
  add("xl/styles.xml", `<styleSheet xmlns="${ns}"><fonts count="2"><font><sz val="10"/><name val="Arial"/></font><font><b/><sz val="10"/><color rgb="FFFFFFFF"/><name val="Arial"/></font></fonts><fills count="3"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill><fill><patternFill patternType="solid"><fgColor rgb="FF183B3B"/><bgColor indexed="64"/></patternFill></fill></fills><borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders><cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs><cellXfs count="2"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0" applyAlignment="1"><alignment vertical="top" wrapText="1"/></xf><xf numFmtId="0" fontId="1" fillId="2" borderId="0" xfId="0" applyFont="1" applyFill="1" applyAlignment="1"><alignment vertical="top" wrapText="1"/></xf></cellXfs><cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>`);
  add("xl/worksheets/sheet1.xml", sheet(data, [32, 25, 28, 20, 22, 55, 24, 16, 45, 48, 27, 55, 70]));
  add("xl/worksheets/sheet2.xml", sheet(summary, [35, 100]));
  return new Blob([new Uint8Array(zipSync(files, { level: 6 })).buffer], { type: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" });
}
