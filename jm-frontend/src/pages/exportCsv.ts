export type CsvRow = Record<string, unknown>

function cell(value: unknown) {
  if (value == null) return ''
  if (typeof value === 'object') return JSON.stringify(value)
  return String(value)
}

function quote(value: unknown) {
  const text = cell(value)
  return /[",\r\n]/.test(text) ? '"' + text.replaceAll('"', '""') + '"' : text
}

export function csvText(rows: CsvRow[]) {
  const columns = [...new Set(rows.flatMap((row) => Object.keys(row)))]
  return [columns.map(quote).join(','), ...rows.map((row) => columns.map((key) => quote(row[key])).join(','))].join('\r\n') + '\r\n'
}

export function downloadCsv(filename: string, rows: CsvRow[]) {
  downloadCsvText(filename, csvText(rows))
}

export function downloadCsvText(filename: string, text: string) {
  const blob = new Blob([text], { type: 'text/csv;charset=utf-8' })
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  document.body.append(link)
  link.click()
  link.remove()
  URL.revokeObjectURL(url)
}

export function exportFilename(spaceName: string, kind: string) {
  const safeName = spaceName.trim().replace(/[^a-z0-9_-]+/gi, '_').replace(/^_+|_+$/g, '') || 'space'
  return `${safeName}_${kind}_${new Date().toISOString().slice(0, 10)}.csv`
}
