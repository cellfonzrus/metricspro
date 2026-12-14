'use client'
// Shared report export: true .xlsx (SheetJS), styled PDF (jsPDF + autotable),
// and browser Print. All three render from the same structured payload so every
// report exports identically. Libs are dynamically imported on click to keep them
// out of the initial bundle and the SSR path.
import { useState, type ReactNode } from 'react'
import { moneyText, moneyRaw } from '@/lib/report-totals'
import { pinSheetCellTypes, csvRow } from '@/lib/cell-safety'
import { isSafeMediaSrc } from '@/lib/safe-url'
import { api } from '@/lib/client'

// Export governance (Security Controls Spec item 7). Every user-initiated export reports through one
// endpoint: it's AUDITED (who exported what/how much), volume-CAPPED (server decides), and the server
// returns a WATERMARK to stamp on the file. Fail-open: an audit hiccup never blocks a legitimate export
// (the data was already fetched through gated APIs) — but a returned `blocked` (over the row cap) does.
export type ExportAudit = { watermark?: string; blocked?: boolean; max?: number }

// Low-level: report an export to the governance endpoint. Fail-open ({} on error) so a logging hiccup
// never blocks a legitimate export; a returned `blocked` (over the row cap) is respected by callers.
export async function governExport(report: string, format: 'excel' | 'pdf' | 'print' | 'csv',
                                   totalRows: number,
                                   sheets?: { name: string; rows: number }[],
                                   scope?: ExportScopeItem[]): Promise<ExportAudit> {
  try {
    const r: any = await api('/api/v1/core/export-event', {
      method: 'POST',
      body: JSON.stringify({
        report, format, total_rows: totalRows,
        sheets: sheets || [{ name: report, rows: totalRows }],
        // `scope` is sent EXACTLY as given, undefined included: the server reads an absent scope as
        // "this surface does not report its filters" and an empty array as "it does, and none were
        // active" (§CORE-84). Defaulting it to [] here would erase that distinction for all 169
        // surfaces that have not been wired yet.
        scope,
      }),
    })
    return { watermark: r?.watermark, blocked: !!r?.blocked, max: r?.max_rows }
  } catch { return {} }
}
async function auditExport(p: ExportPayload, format: 'excel' | 'pdf' | 'print' | 'csv'): Promise<ExportAudit> {
  const total = p.sheets.reduce((n, s) => n + (s.rows?.length || 0), 0)
  return governExport(p.title || p.filename, format, total,
    p.sheets.map(s => ({ name: s.name, rows: s.rows?.length || 0 })), p.scope)
}
export function capMessage(max?: number): string {
  return `This export exceeds the ${max ? max.toLocaleString() : ''}-row limit. Narrow the filters, or ask an administrator to run a larger export.`
}
function stampPdfFooter(doc: any, watermark: string) {
  const n = doc.getNumberOfPages()
  const pageW = doc.internal.pageSize.getWidth()
  const pageH = doc.internal.pageSize.getHeight()
  for (let i = 1; i <= n; i++) {
    doc.setPage(i)
    doc.setFontSize(7); doc.setTextColor(150, 163, 175)
    doc.text(watermark, 40, pageH - 14)
    doc.text(`${i} / ${n}`, pageW - 40, pageH - 14, { align: 'right' })
  }
}

export type ExportColumn = {
  header: string
  get: (row: any) => string | number | null | undefined
  money?: boolean
  align?: 'left' | 'right'
  // Optional hints used by <ReportShell> for filtering/grouping (ignored by export itself):
  field?: string                                   // stable identity (defaults to header)
  type?: 'text' | 'money' | 'number' | 'date'      // filter/sort semantics (money implies type=money)
  role?: 'rep' | 'store' | 'date' | 'month'        // force a quick-filter role (else auto-detected)
  // Optional TOTAL-ROW override, read by lib/report-totals.resolveAgg (ignored by export itself).
  // `report-totals` has always documented that "a page can override any column with an explicit
  // `agg`", but the field was not on this type, so no page could actually say it and every numeric
  // column was summed. A column whose numbers do not ADD — a maximum, a share, a per-month ratio —
  // needs 'none', or the total row shows a figure the data never contained.
  agg?: 'sum' | 'avg' | 'none'
  // Optional DISPLAY-ONLY hints used by <DataGrid> (ignored by export — export always uses `get`):
  render?: (row: any) => ReactNode                 // custom cell rendering (e.g. per-column number format)
  tip?: string                                     // header tooltip
}
export type ExportSheet = {
  name: string; columns: ExportColumn[]; rows: any[]
  // Optional, opt-in (2026-10-01, index §4d — "print each store's P&L individually"): a sheet that is
  // its OWN printed document. `heading` / `subheading` replace the small sheet caption with a full
  // page header in the PDF + Print, and `pageBreakBefore` starts the sheet on a NEW page there (the
  // first sheet never breaks). Excel keeps one tab per sheet as always. Absent = byte-identical output.
  heading?: string
  subheading?: string
  pageBreakBefore?: boolean
}
export type ExportPayload = {
  title: string
  subtitle?: string
  filename: string // base name, no extension
  sheets: ExportSheet[]
  chartImage?: string     // optional PNG data URL (a captured trend chart) rendered atop PDF + Print
  chartImages?: string[]  // multiple captured charts (e.g. the Trends hub) — rendered stacked
  // ── WHICH FILTERS PRODUCED THIS FILE (index §CORE-84) ──────────────────────────────────────
  // THE DEFECT: the owner exported Executive MTD for December 2026 twice a minute apart and read
  // the two files as one report contradicting itself (16 stores / 466 activations against 1 store
  // / 4). Both were right — one was filtered to three markets, the other to one store AND one rep
  // — and neither file said so, because an export records who and when and nothing else.
  //
  // ABSENT IS NOT EMPTY, and the difference is the whole point. `undefined` means this surface
  // does not report its filters, and the footer says exactly that. `[]` means the surface DOES
  // report them and none were active. Collapsing the two would put "everything" in the mouth of
  // a surface that was never wired, which is the plausible-looking answer this exists to refuse.
  //
  // Built in ONE place from the value the shared filter bar drives
  // (`standard-filters.describeStandardFilters`); the printed sentence is built SERVER-side
  // (`app/core/export_scope`) and comes back inside the watermark, so the file's account of
  // itself is as server-derived as the "Exported by" half already is.
  scope?: ExportScopeItem[]
}

/** One active filter as the footer names it — the control's own label and the values picked.
 *  Mirrors `lib/standard-filters.ExportScopeItem`; re-exported here so an exporting surface needs
 *  only this module. */
export type ExportScopeItem = { label: string; values: string[] }

function imgSize(dataUrl: string): Promise<{ w: number; h: number }> {
  return new Promise(res => {
    if (typeof window === 'undefined' || !dataUrl) { res({ w: 0, h: 0 }); return }
    const im = new Image(); im.onload = () => res({ w: im.naturalWidth, h: im.naturalHeight }); im.onerror = () => res({ w: 0, h: 0 }); im.src = dataUrl
  })
}

// A MISSING money value is not zero (2026-09-10). This read `Number(n) || 0`, so a column whose
// value was WITHHELD — the pay-visibility gate deletes the key rather than zeroing it — exported as
// `$0.00`, i.e. "this person earns nothing". That is the precise lie strip-not-zero exists to
// prevent, and an export is the worst place to tell it: the spreadsheet outlives the screen and
// carries no note. Absent now renders blank; a REAL zero still renders $0.00, and a non-numeric
// value renders $0.00 as before rather than silently vanishing.
// 2026-11-09 — THE OTHER HALF OF THE SAME RULE. The note above fixed ABSENT and then said a
// non-numeric value "renders $0.00 as before rather than silently vanishing". The right answer was
// never vanishing: it was printing the word. A money column whose value is "not measured" now
// exports that, because an export is still the worst place to tell the lie. One home now:
// `report-totals.moneyText`, with absent staying BLANK here exactly as it has since 2026-09-10.
const money = (n: any) => moneyText(n, { absent: '' })

function displayCell(col: ExportColumn, row: any): string {
  const v = col.get(row)
  if (col.money) return money(v)
  return v == null ? '' : String(v)
}
// The Excel / CSV half of the same rule (2026-09-26, index §4c): `money()` above stopped printing an
// absent value as $0.00, but the Excel cell writer still ran `Number(v) || 0`, so a withheld or
// not-computed money cell landed in the .xlsx as a real 0. Absent is now an EMPTY cell; a real zero
// (or a numeric string) is still a number.
function rawCell(col: ExportColumn, row: any): string | number {
  const v = col.get(row)
  // 2026-11-09: `Number(v) || 0` also made a WORD a real numeric 0 in the .xlsx — worse than on the
  // screen, because the next reader sums the column. `moneyRaw` keeps a number a number, a word a
  // word, and absent an empty cell.
  if (col.money) return moneyRaw(v)
  return v == null ? '' : (v as any)
}
function hasRows(p: ExportPayload) {
  return p.sheets.some(s => s.rows && s.rows.length)
}

// ---- Excel (.xlsx) ----
async function buildWorkbook(p: ExportPayload) {
  const XLSX = await import('xlsx')
  const wb = XLSX.utils.book_new()
  const usedNames = new Set<string>()
  for (const sheet of p.sheets) {
    const aoa: (string | number)[][] = [sheet.columns.map(c => c.header)]
    for (const row of sheet.rows) aoa.push(sheet.columns.map(c => rawCell(c, row)))
    const ws = XLSX.utils.aoa_to_sheet(aoa)
    // H7 (2026-08-05 audit): guarantee no exported cell is a FORMULA. xlsx@0.18.5 already writes
    // every string as t:'s', so this changes nothing today — it stops a lib upgrade/swap from
    // silently re-opening the hole, and it keeps this path identical to the server renderer
    // (notify/render.py), which HAD a live openpyxl formula bug. Values are never rewritten.
    pinSheetCellTypes(ws)
    // Column widths + money number format
    ws['!cols'] = sheet.columns.map(c => ({ wch: Math.max(c.header.length + 2, c.money ? 12 : 16) }))
    for (let ci = 0; ci < sheet.columns.length; ci++) {
      if (!sheet.columns[ci].money) continue
      for (let ri = 1; ri <= sheet.rows.length; ri++) {
        const ref = XLSX.utils.encode_cell({ r: ri, c: ci })
        const cell = ws[ref]
        if (cell && typeof cell.v === 'number') cell.z = '$#,##0.00'
      }
    }
    // Tab names must be unique (SheetJS throws on a duplicate); two long names can collide once cut to
    // 31 characters (e.g. one tab per store address), so a repeat gets a " (2)", " (3)" suffix.
    const base = sheet.name.replace(/[\\/?*[\]:]/g, ' ').slice(0, 31) || 'Sheet'
    let safe = base
    for (let k = 2; usedNames.has(safe.toLowerCase()); k++) safe = `${base.slice(0, 31 - ` (${k})`.length)} (${k})`
    usedNames.add(safe.toLowerCase())
    XLSX.utils.book_append_sheet(wb, ws, safe)
  }
  return { XLSX, wb }
}
export async function exportToExcel(p: ExportPayload) {
  const audit = await auditExport(p, 'excel')
  if (audit.blocked) { alert(capMessage(audit.max)); return }
  const { XLSX, wb } = await buildWorkbook(p)
  if (audit.watermark && wb.SheetNames[0]) {
    // Trailing attribution row after a blank line on the first sheet — visible, and a blank row keeps
    // any re-import that reads contiguous rows from picking it up as data.
    XLSX.utils.sheet_add_aoa(wb.Sheets[wb.SheetNames[0]], [[], [audit.watermark]], { origin: -1 })
  }
  XLSX.writeFile(wb, `${p.filename}.xlsx`)
}
// Same workbook, returned as base64 for server-side delivery (Send to rep).
export async function renderExcelBase64(p: ExportPayload) {
  const { XLSX, wb } = await buildWorkbook(p)
  return {
    filename: `${p.filename}.xlsx`,
    mime: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    content_b64: XLSX.write(wb, { type: 'base64', bookType: 'xlsx' }) as string,
  }
}

// ---- CSV ----
// The SAME payload as Excel / PDF / Print, as CSV: one block per sheet (the sheet name first when there
// are several), the headers, then every row through `rawCell` — money stays a raw number a spreadsheet can
// total, an absent value is an empty field. Every field goes through cell-safety's `csvRow` (RFC-4180
// quoting + the H7 formula-injection guard), so a CSV never opens as a live formula. Opt-in per report
// (`<ExportButtons csv />`); the P&L month range is the first to offer it (index §4c).
export function payloadToCsv(p: ExportPayload): string {
  const lines: string[] = []
  for (const sh of p.sheets) {
    if (p.sheets.length > 1) lines.push(csvRow([sh.name]))
    lines.push(csvRow(sh.columns.map(c => c.header)))
    for (const r of sh.rows) lines.push(csvRow(sh.columns.map(c => rawCell(c, r))))
    lines.push('')
  }
  return lines.join('\r\n')
}
export async function exportToCsv(p: ExportPayload) {
  const audit = await auditExport(p, 'csv')
  if (audit.blocked) { alert(capMessage(audit.max)); return }
  let body = payloadToCsv(p)
  if (audit.watermark) body += `\r\n${csvRow([audit.watermark])}\r\n`
  const blob = new Blob(['﻿' + body], { type: 'text/csv;charset=utf-8;' })   // BOM: Excel reads UTF-8 (↳, —)
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url; a.download = `${p.filename}.csv`
  document.body.appendChild(a); a.click(); a.remove()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

// ---- PDF ----
async function buildPdfDoc(p: ExportPayload) {
  const { jsPDF } = await import('jspdf')
  const autoTable = (await import('jspdf-autotable')).default
  const doc = new jsPDF({ orientation: 'landscape', unit: 'pt', format: 'a4' })
  const pageW = doc.internal.pageSize.getWidth()
  doc.setFontSize(14); doc.setTextColor(15, 23, 42)
  doc.text(p.title, 40, 42)
  if (p.subtitle) { doc.setFontSize(9); doc.setTextColor(100, 116, 139); doc.text(p.subtitle, 40, 58) }
  doc.setFontSize(8); doc.setTextColor(150, 163, 175)
  doc.text(new Date().toLocaleString(), pageW - 40, 42, { align: 'right' })
  let startY = p.subtitle ? 74 : 62
  // Trend chart image(s) atop the report (scaled to fit; paginated when several are passed).
  const pdfImgs = [p.chartImage, ...(p.chartImages || [])].filter(Boolean) as string[]
  const pageH = doc.internal.pageSize.getHeight()
  for (const im of pdfImgs) {
    try {
      const { w: iw, h: ih } = await imgSize(im)
      if (iw && ih) {
        const maxW = pageW - 80, maxH = 250
        let w = maxW, h = w * ih / iw
        if (h > maxH) { h = maxH; w = h * iw / ih }
        if (startY + h > pageH - 40) { doc.addPage(); startY = 50 }
        doc.addImage(im, 'PNG', 40, startY, w, h)
        startY += h + 18
      }
    } catch { /* chart is best-effort; table still exports */ }
  }
  p.sheets.forEach((sheet, si) => {
    if (sheet.pageBreakBefore && si > 0) { doc.addPage(); startY = 50 }
    if (sheet.heading) {
      doc.setFontSize(13); doc.setTextColor(15, 23, 42)
      doc.text(sheet.heading, 40, startY)
      startY += 14
      if (sheet.subheading) {
        doc.setFontSize(9); doc.setTextColor(100, 116, 139)
        doc.text(sheet.subheading, 40, startY)
        startY += 12
      }
      startY += 4
    } else if (p.sheets.length > 1) {
      doc.setFontSize(11); doc.setTextColor(30, 58, 95)
      doc.text(sheet.name, 40, startY)
      startY += 10
    }
    const columnStyles: any = {}
    sheet.columns.forEach((c, i) => {
      if (c.money || c.align === 'right') columnStyles[i] = { halign: 'right' }
    })
    autoTable(doc, {
      head: [sheet.columns.map(c => c.header)],
      body: sheet.rows.map(r => sheet.columns.map(c => displayCell(c, r))),
      startY,
      styles: { fontSize: 7.5, cellPadding: 3, overflow: 'linebreak' },
      headStyles: { fillColor: [30, 58, 95], textColor: 255, fontSize: 7.5 },
      alternateRowStyles: { fillColor: [241, 245, 249] },
      columnStyles,
      margin: { left: 40, right: 40 },
    })
    startY = (doc as any).lastAutoTable.finalY + 26
  })
  return doc
}
export async function renderPdfBase64(p: ExportPayload) {
  const doc = await buildPdfDoc(p)
  // jsPDF 'datauristring' → "data:application/pdf;filename=...;base64,XXXX"; keep only the base64.
  const uri = doc.output('datauristring')
  return { filename: `${p.filename}.pdf`, mime: 'application/pdf', content_b64: uri.slice(uri.indexOf(',') + 1) }
}
export async function exportToPDF(p: ExportPayload) {
  const audit = await auditExport(p, 'pdf')
  if (audit.blocked) { alert(capMessage(audit.max)); return }
  const doc = await buildPdfDoc(p)
  if (audit.watermark) stampPdfFooter(doc, audit.watermark)
  doc.save(`${p.filename}.pdf`)
}

// ---- A SHEET OF CODES, as a PDF the phone can keep ----
// WHY THIS LIVES HERE AND NOT ON THE PAGE THAT NEEDED IT (owner 2026-11-20, of the drop-off barcode
// rescue: *"How will they print from the phone, it should save as a pdf on their phone to be used
// when they re by the ups system"*). jsPDF, the export-governance audit and the watermark footer are
// THIS file's job; a page that imported jsPDF itself would be a second home for "how this platform
// makes a PDF", and the next page wanting a sheet of codes would be a third. So the generic shape —
// one row per item, a label on the left and a picture on the right — is a function here, and the
// page passes what to put in it.
//
// THE PICTURE IS THE SERVER'S OWN ARTIFACT, re-drawn by nobody. The SVG that goes in is the one the
// page is already showing and the one the print sheet already prints; it is rasterised and embedded
// as-is. The alternative — parsing the bars out of the SVG, or re-deriving the geometry in the
// browser — would be a SECOND answer to "what does this code look like", which is the duplicate the
// house rules forbid and the last thing you want on a barcode: two renderers that agree until they
// do not. It also means a symbology this file has never heard of (a QR from `segno`) needs no code
// here at all.
export type CodeSheetItem = {
  reference: string
  svg: string                 // the server's own SVG, embedded as-is
  note?: string               // a caveat printed under the reference (e.g. "rebuilt, not a copy")
}

// An SVG string → a PNG data URL, at `scale` times the SVG's own pixel size.
//
// WHY RASTERISE AT ALL, AND WHY THIS MUCH. A PDF viewer on a phone will not render an embedded SVG
// reliably, and `addSvgAsImage` needs a library this app does not carry. So: canvas. The scale is
// not cosmetic — it decides whether the printed code SCANS. The source SVG uses 3 CSS px per
// barcode module, so at scale 4 one module is 12 device pixels, and because the module boundaries
// are integer multiples the bar EDGES land on exact pixel boundaries rather than being
// anti-aliased into grey. A blurred edge is what a hand scanner rejects, and this whole feature
// exists because a code failed to scan once already.
export async function svgToPngDataUrl(svg: string, scale = 4):
    Promise<{ url: string; w: number; h: number } | null> {
  if (typeof window === 'undefined' || !svg) return null
  const url = 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(svg)
  const im: HTMLImageElement = await new Promise((res, rej) => {
    const i = new Image()
    i.onload = () => res(i)
    i.onerror = () => rej(new Error('the code could not be drawn'))
    i.src = url
  })
  // The server's SVG carries explicit width/height, which is what makes `naturalWidth` reliable
  // here — iOS Safari reports 0 for an SVG sized only by its viewBox.
  const w = im.naturalWidth || 0, h = im.naturalHeight || 0
  if (!w || !h) return null
  const c = document.createElement('canvas')
  c.width = Math.round(w * scale); c.height = Math.round(h * scale)
  const ctx = c.getContext('2d')
  if (!ctx) return null
  // The SVG paints its own white background, but a canvas starts TRANSPARENT and a transparent
  // PNG in a PDF prints as whatever is under it. Filled explicitly so a code is always black on
  // white, whatever the viewer does.
  ctx.fillStyle = '#ffffff'; ctx.fillRect(0, 0, c.width, c.height)
  ctx.imageSmoothingEnabled = false
  ctx.drawImage(im, 0, 0, c.width, c.height)
  return { url: c.toDataURL('image/png'), w: c.width, h: c.height }
}

export async function exportCodeSheetToPDF(p: {
  report: string                // what the governance audit records this as
  title: string
  subtitle?: string
  filename: string              // base name, no extension
  items: CodeSheetItem[]
  footnote?: string
}): Promise<{ saved: boolean; drawn: number; failed: string[]; message?: string }> {
  if (!p.items.length) return { saved: false, drawn: 0, failed: [], message: 'Nothing to save yet.' }
  const audit = await governExport(p.report, 'pdf', p.items.length)
  if (audit.blocked) return { saved: false, drawn: 0, failed: [], message: capMessage(audit.max) }

  const { jsPDF } = await import('jspdf')
  // PORTRAIT, because the sheet is a column of packages and a phone shows a portrait page whole.
  const doc = new jsPDF({ orientation: 'portrait', unit: 'pt', format: 'a4' })
  const pageW = doc.internal.pageSize.getWidth()
  const pageH = doc.internal.pageSize.getHeight()
  const M = 36                            // margin
  const REF_W = 120                       // the reference column, on the LEFT as the owner asked
  const CODE_W = pageW - M * 2 - REF_W - 10
  const MAX_CODE_H = 120

  doc.setFontSize(14); doc.setTextColor(15, 23, 42)
  doc.text(p.title, M, 42)
  if (p.subtitle) { doc.setFontSize(9); doc.setTextColor(100, 116, 139); doc.text(p.subtitle, M, 58) }
  doc.setFontSize(8); doc.setTextColor(150, 163, 175)
  doc.text(new Date().toLocaleString(), pageW - M, 42, { align: 'right' })
  let y = p.subtitle ? 76 : 64

  const failed: string[] = []
  let drawn = 0
  for (const it of p.items) {
    let png: { url: string; w: number; h: number } | null = null
    try { png = await svgToPngDataUrl(it.svg) } catch { png = null }
    // A code that cannot be drawn is NAMED, never dropped: a sheet one package short is a package
    // that stays on the shelf with nobody knowing which.
    if (!png) { failed.push(it.reference); continue }
    let cw = CODE_W, ch = cw * png.h / png.w
    if (ch > MAX_CODE_H) { ch = MAX_CODE_H; cw = ch * png.w / png.h }
    const rowH = Math.max(ch, 34) + 18
    if (y + rowH > pageH - M) { doc.addPage(); y = M + 10 }
    doc.setFontSize(12); doc.setTextColor(15, 23, 42)
    doc.setFont('courier', 'normal')
    doc.text(it.reference, M, y + 16)
    doc.setFont('helvetica', 'normal')
    if (it.note) {
      doc.setFontSize(7); doc.setTextColor(146, 64, 14)
      doc.text(doc.splitTextToSize(it.note, REF_W), M, y + 28)
    }
    doc.addImage(png.url, 'PNG', pageW - M - cw, y, cw, ch)
    y += rowH
    // The cut line, so a sheet becomes one slip per package.
    doc.setDrawColor(203, 213, 225); doc.setLineDashPattern([2, 2], 0)
    doc.line(M, y - 9, pageW - M, y - 9)
    doc.setLineDashPattern([], 0)
    drawn++
  }
  if (p.footnote) {
    if (y + 30 > pageH - M) { doc.addPage(); y = M + 10 }
    doc.setFontSize(8); doc.setTextColor(100, 116, 139)
    doc.text(doc.splitTextToSize(p.footnote, pageW - M * 2), M, y + 12)
  }
  if (!drawn) return { saved: false, drawn: 0, failed, message: 'None of the codes could be drawn.' }
  if (audit.watermark) stampPdfFooter(doc, audit.watermark)
  // `save` is a download. On a phone that is the share sheet — "Save to Files" keeps the PDF on the
  // device, which is the point: the person is at the UPS system later, possibly without signal.
  doc.save(`${p.filename}.pdf`)
  return { saved: true, drawn, failed }
}

// ---- Print ----
function esc(s: any) {
  return String(s ?? '').replace(/[&<>"]/g, ch => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[ch] as string))
}
export async function printReport(p: ExportPayload) {
  // Open the window SYNCHRONOUSLY (inside the click) so the pop-up blocker doesn't eat it, THEN audit.
  const w = window.open('', '_blank', 'width=1100,height=800')
  if (!w) { alert('Pop-up blocked — allow pop-ups to print.'); return }
  const audit = await auditExport(p, 'print')
  if (audit.blocked) { try { w.close() } catch { /* noop */ } alert(capMessage(audit.max)); return }
  const tables = p.sheets.map((sheet, si) => `
    ${sheet.pageBreakBefore && si > 0 ? '<div class="pb"></div>' : ''}
    ${sheet.heading
      ? `<h1>${esc(sheet.heading)}</h1>${sheet.subheading ? `<p class="sub">${esc(sheet.subheading)}</p>` : ''}`
      : p.sheets.length > 1 ? `<h2>${esc(sheet.name)}</h2>` : ''}
    <table>
      <thead><tr>${sheet.columns.map(c => `<th class="${c.money || c.align === 'right' ? 'r' : ''}">${esc(c.header)}</th>`).join('')}</tr></thead>
      <tbody>${sheet.rows.map(row => `<tr>${sheet.columns.map(c =>
        `<td class="${c.money || c.align === 'right' ? 'r' : ''}">${esc(displayCell(c, row))}</td>`).join('')}</tr>`).join('')}</tbody>
    </table>`).join('')
  w.document.write(`<!doctype html><html><head><meta charset="utf-8"><title>${esc(p.filename)}</title>
    <style>
      *{box-sizing:border-box} body{font:12px/1.4 -apple-system,Segoe UI,Roboto,sans-serif;color:#0f172a;margin:24px}
      h1{font-size:18px;margin:0 0 2px} .sub{color:#64748b;font-size:12px;margin:0 0 16px}
      h2{font-size:13px;margin:18px 0 6px;color:#1e3a5f}
      table{width:100%;border-collapse:collapse;margin-bottom:18px;font-size:11px}
      th{background:#1e3a5f;color:#fff;text-align:left;padding:5px 8px;font-size:10px;text-transform:uppercase}
      td{padding:4px 8px;border-bottom:1px solid #e2e8f0}
      tr:nth-child(even) td{background:#f1f5f9}
      .r{text-align:right} img.chart{max-width:100%;height:auto;margin:0 0 18px;border:1px solid #e2e8f0;border-radius:8px}
      .wm{margin-top:18px;padding-top:8px;border-top:1px solid #e2e8f0;color:#94a3b8;font-size:10px}
      .pb{break-before:page;page-break-before:always;height:0}
      tr{break-inside:avoid}
      @media print{body{margin:10mm}}
    </style></head><body>
    <h1>${esc(p.title)}</h1>${p.subtitle ? `<p class="sub">${esc(p.subtitle)}</p>` : ''}
    ${[p.chartImage, ...(p.chartImages || [])].filter(Boolean).filter(isSafeMediaSrc)
      .map((src, i, arr) => `<img class="chart" src="${esc(src)}" alt="${
        esc(arr.length > 1 ? `${p.title} — chart ${i + 1} of ${arr.length}` : `${p.title} — chart`)
      }"/>`).join('')}
    ${tables}
    ${audit.watermark ? `<div class="wm">${esc(audit.watermark)}</div>` : ''}
    <script>window.onload=function(){window.print()}</script>
    </body></html>`)
  w.document.close()
}

// ---- Buttons ----
// `csv` (opt-in, default off so no existing toolbar changes): adds a CSV button over the SAME payload.
export function ExportButtons({ payload, compact, csv }: { payload: () => ExportPayload; compact?: boolean; csv?: boolean }) {
  const [busy, setBusy] = useState<'' | 'excel' | 'pdf' | 'csv'>('')
  async function go(kind: 'excel' | 'pdf' | 'csv') {
    const p = payload()
    if (!hasRows(p)) { alert('Nothing to export yet.'); return }
    try {
      setBusy(kind)
      if (kind === 'excel') await exportToExcel(p)
      else if (kind === 'csv') await exportToCsv(p)
      else await exportToPDF(p)
    } catch (e: any) {
      console.error(e); alert('Export failed: ' + (e?.message || e))
    } finally { setBusy('') }
  }
  function doPrint() {
    const p = payload()
    if (!hasRows(p)) { alert('Nothing to export yet.'); return }
    printReport(p)
  }
  const style: React.CSSProperties = {
    fontSize: compact ? 12 : 13, padding: compact ? '5px 10px' : '6px 12px',
  }
  return (
    <div style={{ display: 'inline-flex', gap: 6 }}>
      <button className="btn btn-secondary" style={style} disabled={!!busy} onClick={() => go('excel')}>
        {busy === 'excel' ? '⏳' : '⬇️'} Excel
      </button>
      {csv && (
        <button className="btn btn-secondary" style={style} disabled={!!busy} onClick={() => go('csv')}>
          {busy === 'csv' ? '⏳' : '⬇️'} CSV
        </button>
      )}
      <button className="btn btn-secondary" style={style} disabled={!!busy} onClick={() => go('pdf')}>
        {busy === 'pdf' ? '⏳' : '📄'} PDF
      </button>
      <button className="btn btn-secondary" style={style} disabled={!!busy} onClick={doPrint}>
        🖨️ Print
      </button>
    </div>
  )
}
