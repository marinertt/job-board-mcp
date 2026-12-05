import { Document, HeadingLevel, Packer, Paragraph, TextRun } from "docx";
import { redactText } from "./privacy";

export interface ResumeSection {
  label: string;
  content: string;
}

export interface ResumeContent {
  category: "resume";
  sections: ResumeSection[];
}

const headingPattern = /^[A-Z][A-Z0-9 &/,+()-]{1,60}$/;

function sectionsFromText(text: string): ResumeSection[] {
  const sections: ResumeSection[] = [];
  let label = "Resume";
  let lines: string[] = [];
  const flush = () => {
    const content = lines.filter((line) => line.trim()).join("\n").trim();
    if (content) sections.push({ label, content });
  };
  for (const sourceLine of text.split(/\r?\n/)) {
    const line = sourceLine.trim();
    if (!line) continue;
    const heading =
      line.length <= 64 &&
      (headingPattern.test(line) ||
        (/^[A-Z]/.test(line) &&
          line === line.replace(/\b\w/g, (letter) => letter.toUpperCase()) &&
          line.split(/\s+/).length <= 7 &&
          !/[.,;]$/.test(line)));
    if (heading && lines.length) {
      flush();
      label = line;
      lines = [];
    } else if (heading && label === "Resume") {
      label = line;
    } else {
      lines.push(line);
    }
  }
  flush();
  if (!sections.length && text.trim()) sections.push({ label: "Resume", content: text.trim() });
  return sections;
}

export async function extractResume(file: File): Promise<{
  content: ResumeContent;
  redactions: Record<string, number>;
}> {
  const extension = file.name.split(".").pop()?.toLowerCase();
  if (extension !== "docx" && extension !== "pdf") {
    throw new Error("Choose a DOCX or PDF resume.");
  }
  if (!file.size || file.size > 10 * 1024 * 1024) {
    throw new Error("Resume must be non-empty and no larger than 10 MiB.");
  }
  let text: string;
  const buffer = await file.arrayBuffer();
  if (extension === "docx") {
    const signature = new Uint8Array(buffer).slice(0, 2);
    if (signature[0] !== 0x50 || signature[1] !== 0x4b) {
      throw new Error("File content does not match a DOCX document.");
    }
    const mammoth = await import("mammoth");
    const extracted = await mammoth.extractRawText({ arrayBuffer: buffer });
    text = extracted.value;
  } else {
    if (new TextDecoder().decode(buffer.slice(0, 5)) !== "%PDF-") {
      throw new Error("File content does not match a PDF document.");
    }
    const pdfjs = await import("pdfjs-dist");
    const { default: pdfWorkerUrl } = await import("pdfjs-dist/build/pdf.worker.min.mjs?url");
    pdfjs.GlobalWorkerOptions.workerSrc = pdfWorkerUrl;
    const pdf = await pdfjs.getDocument({ data: new Uint8Array(buffer) }).promise;
    if (pdf.numPages > 40) throw new Error("PDF exceeds the 40-page limit.");
    const pages: string[] = [];
    for (let pageNumber = 1; pageNumber <= pdf.numPages; pageNumber += 1) {
      const page = await pdf.getPage(pageNumber);
      const content = await page.getTextContent();
      pages.push(
        content.items
          .filter((item) => "str" in item)
          .map((item) => ("str" in item ? item.str : ""))
          .join(" "),
      );
    }
    text = pages.join("\n");
    if (!text.trim()) {
      throw new Error("PDF has no extractable text; image-only files are unsupported.");
    }
  }
  const scrubbed = redactText(text);
  return {
    content: { category: "resume", sections: sectionsFromText(scrubbed.text) },
    redactions: scrubbed.counts,
  };
}

export async function buildCleanDocx(content: ResumeContent): Promise<File> {
  const children: Paragraph[] = [];
  for (const section of content.sections) {
    children.push(new Paragraph({ text: section.label, heading: HeadingLevel.HEADING_2 }));
    for (const line of section.content.split(/\r?\n/)) {
      children.push(new Paragraph({ children: [new TextRun(line)] }));
    }
  }
  const document = new Document({
    sections: [{ properties: {}, children }],
    creator: "",
    title: "",
    subject: "",
    keywords: "",
    description: "",
    lastModifiedBy: "",
  });
  const blob = await Packer.toBlob(document);
  return new File([blob], "reviewed-resume.docx", {
    type: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
  });
}

export async function buildCleanPdf(content: ResumeContent): Promise<Blob> {
  const { PDFDocument, StandardFonts, rgb } = await import("pdf-lib");
  const pdf = await PDFDocument.create();
  pdf.setTitle("");
  pdf.setAuthor("");
  pdf.setSubject("");
  pdf.setCreator("");
  pdf.setProducer("");
  pdf.setKeywords([]);
  const font = await pdf.embedFont(StandardFonts.Helvetica);
  const boldFont = await pdf.embedFont(StandardFonts.HelveticaBold);
  const fontSize = 10;
  const lineHeight = 14;
  const margin = 52;
  let page = pdf.addPage();
  let y = page.getHeight() - margin;
  const writeLine = (text: string, size = fontSize, bold = false) => {
    const selectedFont = bold ? boldFont : font;
    const words = text.split(/\s+/);
    let line = "";
    for (const word of words) {
      const candidate = line ? `${line} ${word}` : word;
      if (selectedFont.widthOfTextAtSize(candidate, size) > page.getWidth() - margin * 2) {
        page.drawText(line, { x: margin, y, size, font: selectedFont, color: rgb(0.1, 0.17, 0.2) });
        y -= lineHeight;
        line = word;
      } else {
        line = candidate;
      }
    }
    if (line) {
      page.drawText(line, { x: margin, y, size, font: selectedFont, color: rgb(0.1, 0.17, 0.2) });
      y -= lineHeight;
    }
    if (y < margin) {
      page = pdf.addPage();
      y = page.getHeight() - margin;
    }
  };
  for (const section of content.sections) {
    y -= 4;
    writeLine(section.label, 12, true);
    for (const line of section.content.split(/\r?\n/)) writeLine(line);
  }
  const bytes = await pdf.save();
  const output = new ArrayBuffer(bytes.byteLength);
  new Uint8Array(output).set(bytes);
  return new Blob([output], { type: "application/pdf" });
}
