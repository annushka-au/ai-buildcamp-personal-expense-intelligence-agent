import html2canvas from "html2canvas-pro"
import { jsPDF } from "jspdf"

// html2canvas-pro, not the original html2canvas - shadcn/ui's design
// tokens (src/index.css) are defined as oklch() colors (Tailwind v4's
// default), which the original html2canvas can't parse at all ("Attempting
// to parse an unsupported color function" on every single themed element).
// The -pro fork adds oklch/lab/color-mix support.
export async function exportElementToPdf(element: HTMLElement, filename: string) {
  const canvas = await html2canvas(element, {
    scale: 2, // sharper output than the element's own CSS pixel size
    backgroundColor: "#ffffff",
    useCORS: true,
    // Per-card "Export CSV" buttons are interactive chrome, not report
    // content - excluded from the snapshot itself the same way a
    // print stylesheet would hide them.
    ignoreElements: (el) => el.hasAttribute("data-pdf-exclude"),
  })

  // JPEG, not PNG - this is a flat UI snapshot (no photographic content),
  // but at scale:2 the raw canvas is large enough that lossless PNG still
  // produces a double-digit-MB file; JPEG at 0.92 quality is visually
  // indistinguishable here and roughly an order of magnitude smaller.
  const imageData = canvas.toDataURL("image/jpeg", 0.92)

  // One continuous page sized to match the capture's aspect ratio, rather
  // than paginating onto fixed A4 pages - simpler, and this is a snapshot
  // report meant to be viewed digitally, not printed.
  const pdf = new jsPDF({
    orientation: canvas.width >= canvas.height ? "landscape" : "portrait",
    unit: "px",
    format: [canvas.width, canvas.height],
  })

  pdf.addImage(imageData, "JPEG", 0, 0, canvas.width, canvas.height)
  pdf.save(filename)
}
