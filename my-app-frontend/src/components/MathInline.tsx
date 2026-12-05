import ReactMarkdown from 'react-markdown'
import rehypeKatex from 'rehype-katex'
import remarkMath from 'remark-math'
import 'katex/dist/katex.min.css'

/**
 * The lazily loaded half of MathText. Paragraphs render as fragments so a
 * question fits inside a button or a chip; `block` keeps them as paragraphs.
 * No rehype-raw: the text came out of an uploaded document and any HTML in
 * it is untrusted, so react-markdown drops it.
 */
export default function MathInline({ text, block }: { text: string; block: boolean }) {
  return (
    <ReactMarkdown
      remarkPlugins={[remarkMath]}
      rehypePlugins={[[rehypeKatex, { throwOnError: false, errorColor: '#b42318' }]]}
      components={block ? {} : { p: ({ children }) => <>{children}</> }}
    >
      {text}
    </ReactMarkdown>
  )
}
