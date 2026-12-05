import ReactMarkdown from 'react-markdown'
import rehypeKatex from 'rehype-katex'
import remarkMath from 'remark-math'
import 'katex/dist/katex.min.css'

type MarkdownProps = {
  children: string
}

/**
 * Renders extracted document markdown, with maths.
 *
 * The ai service returns equations as `$$...$$` (see its `mfr.py`), which
 * remark-math parses and rehype-katex turns into rendered HTML.
 *
 * Note there is deliberately no `rehype-raw` here: this markdown comes out of
 * a PDF somebody uploaded, so any HTML in it is untrusted. react-markdown
 * ignores raw HTML by default, and that is the behaviour we want.
 */
function Markdown({ children }: MarkdownProps) {
  return (
    <div className="markdown">
      <ReactMarkdown
        remarkPlugins={[remarkMath]}
        rehypePlugins={[
          // A formula the recogniser garbled should show as an error in place
          // rather than taking the whole document down with it.
          [rehypeKatex, { throwOnError: false, errorColor: '#b42318' }],
        ]}
      >
        {children}
      </ReactMarkdown>
    </div>
  )
}

export default Markdown
