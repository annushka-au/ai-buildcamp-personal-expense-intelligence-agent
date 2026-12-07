// Minimal CSV writer - no dependency needed for something this small.
// Quotes a field only when it contains a comma, quote, or newline (the
// cases that would otherwise break a CSV parser), doubling any embedded
// quotes per the standard CSV escaping rule.
function escapeCsvField(value: string | number): string {
  const str = String(value)
  return /[",\n]/.test(str) ? `"${str.replace(/"/g, '""')}"` : str
}

export function downloadCsv(
  filename: string,
  headers: string[],
  rows: (string | number)[][]
) {
  const lines = [headers, ...rows].map((row) => row.map(escapeCsvField).join(","))
  const blob = new Blob([lines.join("\n")], { type: "text/csv;charset=utf-8;" })
  const url = URL.createObjectURL(blob)

  const link = document.createElement("a")
  link.href = url
  link.download = filename
  link.click()

  URL.revokeObjectURL(url)
}
