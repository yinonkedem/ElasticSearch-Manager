import { render } from '@testing-library/react'
import { App } from 'antd'
import { MemoryRouter } from 'react-router'
import { describe, expect, it } from 'vitest'

import { type Block, Markdown, parseMarkdown } from '../components/Markdown'
import { ARTICLES } from './articles'

function tables(blocks: Block[]): Extract<Block, { type: 'table' }>[] {
  return blocks.flatMap((block) =>
    block.type === 'table'
      ? [block]
      : block.type === 'quote'
        ? tables(block.blocks)
        : block.type === 'list'
          ? block.items.flatMap((item) => tables(item.blocks))
          : [],
  )
}

describe('help articles render', () => {
  it.each(ARTICLES.map((a) => [`${a.slug}.${a.language}`, a.body] as const))('%s', (_, body) => {
    for (const table of tables(parseMarkdown(body))) {
      for (const row of table.rows) expect(row.length, row.join(' | ')).toBe(table.header.length)
    }
    const { container } = render(
      <MemoryRouter>
        <App>
          <Markdown text={body} />
        </App>
      </MemoryRouter>,
    )
    expect(container.textContent?.length).toBeGreaterThan(200)
    expect(container.querySelectorAll('h2, h3, h4').length).toBeGreaterThan(0)
  })
})
