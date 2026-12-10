// Spreadsheets evaluate cells starting with these characters as formulas. Text that comes
// from data (item names, locations) is untrusted, so it is neutralised with a leading quote.
const FORMULA_PREFIX = /^[=+\-@\t\r]/

const escapeCell = (value) => {
  if (value === null || value === undefined) return ''
  // Numbers are written as-is: a legitimate negative number must not get the formula guard.
  if (typeof value === 'number') return Number.isFinite(value) ? String(value) : ''

  let text = String(value)
  if (FORMULA_PREFIX.test(text)) text = `'${text}`
  return /[",\r\n]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text
}

// columns: [{ header: string, value: (row) => string | number | null }]
export const toCsv = (rows, columns) => {
  const lines = [columns.map((col) => escapeCell(col.header)).join(',')]
  for (const row of rows) {
    lines.push(columns.map((col) => escapeCell(col.value(row))).join(','))
  }
  // CRLF line endings per RFC 4180, which is what Excel expects
  return lines.join('\r\n') + '\r\n'
}

export const datedFilename = (prefix, date = new Date()) => {
  const pad = (n) => String(n).padStart(2, '0')
  return `${prefix}-${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}.csv`
}

export const downloadCsv = (filename, csv) => {
  // The BOM makes Excel detect UTF-8, otherwise Japanese text opens as mojibake
  const blob = new Blob(['﻿', csv], { type: 'text/csv;charset=utf-8' })
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  document.body.appendChild(link)
  link.click()
  link.remove()
  // Revoking in the same tick can cancel the download in some browsers
  setTimeout(() => URL.revokeObjectURL(url), 0)
}
