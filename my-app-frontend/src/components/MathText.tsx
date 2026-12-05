import { lazy, Suspense, type ReactNode } from 'react'

// Quiz text with maths in it: `$2^{18}$` renders as a typeset power rather
// than raw LaTeX. The renderer (react-markdown + KaTeX, ~400kB) is loaded on
// first use so pages without a quiz never pay for it; until it arrives the
// plain text shows.
const Inline = lazy(() => import('./MathInline'))

/**
 * Older questions were written with plain-text maths ("2^8 * 2^10 = 2^18",
 * "x_1 + 3x_2 <= 240"). When a text has no LaTeX of its own, wrap those
 * patterns so they typeset too. Conservative on purpose: only powers,
 * subscripts, comparison signs and a multiplication star between numbers.
 */
export function typesetPlainMaths(text: string): string {
  if (text.includes('$')) return text
  let out = text
  // 2^8, 2^{18}, x^2, 10^-3
  out = out.replace(/\b([A-Za-z0-9]+)\^(\{[^}]+\}|-?[A-Za-z0-9]+)/g, (_, b, e) => `$${b}^{${String(e).replace(/[{}]/g, '')}}$`)
  // x_1, q_2, 101101_2, 2D_16: a token with a short subscript (a variable, or
  // a number with its base)
  out = out.replace(/\b(\d*[A-Za-z]|[0-9A-Fa-f]{1,32})_([A-Za-z0-9]{1,2})\b/g, (_, b, e) => `$${b}_{${e}}$`)
  // <= >= != between things
  out = out.replace(/\s<=\s/g, ' $\\le$ ').replace(/\s>=\s/g, ' $\\ge$ ').replace(/\s!=\s/g, ' $\\ne$ ')
  // 2^8 * 2^10: a star between two maths spans or numbers is a times sign
  out = out.replace(/(\$|\d)\s*\*\s*(\$|\d)/g, '$1 $\\times$ $2')
  // merge adjacent spans "$a$ $\\times$ $b$" into one so spacing is right
  out = out.replace(/\$\s+\$/g, ' ')
  return out
}

export default function MathText({ children, block = false }: { children: string; block?: boolean }) {
  const text = typesetPlainMaths(children ?? '')
  const fallback: ReactNode = block ? <span className="mt-plain">{text}</span> : text
  // Only text with maths in it goes through the Markdown renderer: plain text
  // with underscores or stars would otherwise come out italic or bold.
  if (!text.includes('$')) return <>{text}</>
  return (
    <Suspense fallback={fallback}>
      <Inline text={text} block={block} />
    </Suspense>
  )
}
