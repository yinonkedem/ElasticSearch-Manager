import { useQueries } from '@tanstack/react-query'
import { Flex, Tag, Typography } from 'antd'
import { Link } from 'react-router'

import { api, type GuideSummary, unwrap } from '../../api/client'
import { t } from '../../i18n'

/** Tags that show a guide inside requests: the ways a team can write its data. */
export const INGEST_TAGS = ['logstash', 'beats', 'kafka', 'fluent_bit', 'application']

/** A file as base64, for the JSON upload endpoints. */
export async function base64(file: Blob): Promise<string> {
  const bytes = new Uint8Array(await file.arrayBuffer())
  let binary = ''
  for (let i = 0; i < bytes.length; i += 0x8000) binary += String.fromCharCode(...bytes.subarray(i, i + 0x8000))
  return btoa(binary)
}

export function TeamOnlyTag() {
  return <Tag color="purple">{t('DBA team only')}</Tag>
}

/** The portal's guides tagged with any of these tags (a request's ways of writing data). */
export function RelatedGuides({ tags, title }: { tags: string[]; title?: string }) {
  const unique = [...new Set(tags.filter(Boolean))]
  const results = useQueries({
    queries: unique.map((tag) => ({
      queryKey: ['guides', 'tag', tag],
      queryFn: async (): Promise<GuideSummary[]> => unwrap(await api.GET('/api/guides', { params: { query: { tag } } })),
      staleTime: 60_000,
    })),
  })
  const seen = new Set<string>()
  const guides = results.flatMap((result) => result.data ?? []).filter((guide) => !seen.has(guide.slug) && seen.add(guide.slug))
  if (!guides.length) return null
  return (
    <Flex vertical gap={4}>
      <Typography.Text type="secondary">{title ?? t('Guides for this')}</Typography.Text>
      {guides.map((guide) => (
        <Link key={guide.slug} to={`/guides/${guide.slug}`}>
          {guide.title}
        </Link>
      ))}
    </Flex>
  )
}
