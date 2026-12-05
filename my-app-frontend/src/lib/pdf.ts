// Pulls plain text out of an upload. PDFs go through pdf.js, which is loaded
// from the CDN on first use so the main bundle stays small.

const PDFJS_VERSION = '3.11.174'
const PDFJS_BASE = `https://cdnjs.cloudflare.com/ajax/libs/pdf.js/${PDFJS_VERSION}`
const MAX_CHARS = 20000
const MAX_PAGES = 15

type PdfTextItem = { str?: string }
type PdfPage = { getTextContent(): Promise<{ items: PdfTextItem[] }> }
type PdfDocument = { numPages: number; getPage(n: number): Promise<PdfPage> }
type PdfJsLib = {
  GlobalWorkerOptions: { workerSrc: string }
  getDocument(src: { data: ArrayBuffer }): { promise: Promise<PdfDocument> }
}

declare global {
  interface Window {
    pdfjsLib?: PdfJsLib
  }
}

let pdfPromise: Promise<PdfJsLib> | null = null

function loadPdfJs(): Promise<PdfJsLib> {
  if (window.pdfjsLib) return Promise.resolve(window.pdfjsLib)
  if (pdfPromise) return pdfPromise
  pdfPromise = new Promise<PdfJsLib>((resolve, reject) => {
    const s = document.createElement('script')
    s.src = `${PDFJS_BASE}/pdf.min.js`
    s.onload = () => {
      if (window.pdfjsLib) resolve(window.pdfjsLib)
      else reject(new Error('PDF engine not loaded'))
    }
    s.onerror = () => {
      pdfPromise = null
      reject(new Error('PDF engine could not be downloaded'))
    }
    document.head.appendChild(s)
  })
  return pdfPromise
}

export async function extractText(file: File): Promise<string> {
  if (/\.(txt|md)$/i.test(file.name)) {
    return (await file.text()).replace(/\s+/g, ' ').slice(0, MAX_CHARS)
  }
  const pdfjsLib = await loadPdfJs()
  pdfjsLib.GlobalWorkerOptions.workerSrc = `${PDFJS_BASE}/pdf.worker.min.js`
  const pdf = await pdfjsLib.getDocument({ data: await file.arrayBuffer() }).promise
  let text = ''
  const pages = Math.min(pdf.numPages, MAX_PAGES)
  for (let p = 1; p <= pages; p++) {
    const pg = await pdf.getPage(p)
    const c = await pg.getTextContent()
    text += c.items.map((i) => i.str ?? '').join(' ') + '\n'
    if (text.length > MAX_CHARS) break
  }
  return text.replace(/\s+/g, ' ').trim().slice(0, MAX_CHARS)
}
