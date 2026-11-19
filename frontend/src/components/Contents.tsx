import { Card, Flex } from 'antd'
import { useMemo } from 'react'

import { t } from '../i18n'
import { direction, outline } from './Markdown'

/** The headings of a Markdown text as links, kept in view beside it. */
export function Contents({ body }: { body: string }) {
  const headings = useMemo(() => outline(body), [body])
  if (headings.length < 2) return null
  const top = Math.min(...headings.map((h) => h.level))
  return (
    <Card size="small" title={t('Contents')} className="esm-no-print" style={{ position: 'sticky', top: 16 }}>
      <Flex vertical gap={4} dir={direction(body)}>
        {headings.map((heading) => (
          <a
            key={heading.id}
            href={`#${heading.id}`}
            style={{ paddingInlineStart: (heading.level - top) * 12 }}
            onClick={(event) => {
              event.preventDefault()
              document.getElementById(heading.id)?.scrollIntoView({ behavior: 'smooth', block: 'start' })
            }}
          >
            {heading.text}
          </a>
        ))}
      </Flex>
    </Card>
  )
}
