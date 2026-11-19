import { render, screen, within } from '@testing-library/react'
import { App } from 'antd'
import { MemoryRouter } from 'react-router'
import { describe, expect, it } from 'vitest'

import { blockDirection, countTasks, direction, Markdown, outline, parseMarkdown, safeHref, safeImage } from './Markdown'

function show(text: string) {
  return render(
    <MemoryRouter>
      <App>
        <Markdown text={text} />
      </App>
    </MemoryRouter>,
  )
}

const RUNBOOK = `# Send logs with Logstash

Ask for a **firewall** rule first, then create the pipeline in *Kibana*.

1. Open the FW from the Logstash servers to port \`9200\`
2. Create the pipeline:

   \`\`\`json
   PUT _logstash/pipeline/orders
   { "pipeline": "input {}" }
   \`\`\`

3. Check it

> [!WARNING]
> Never use the **elastic** user.

| Port | Why |
|-----:|:----|
| 9200 | HTTPS |

- [x] FW ticket opened
- [ ] Pipeline created

![the rule](/api/guides/images/4)
`

describe('Markdown', () => {
  it('shows a runbook: steps, code, notes, tables and checklists', () => {
    const { container } = show(RUNBOOK)
    expect(screen.getByRole('heading', { name: 'Send logs with Logstash' }).tagName).toBe('H2')
    expect(screen.getByText('firewall').tagName).toBe('STRONG')
    const steps = container.querySelector('ol')
    expect(steps?.children).toHaveLength(3) // the code block belongs to step 2: one list
    expect(within(steps as HTMLElement).getByText(/PUT _logstash\/pipeline\/orders/)).toBeInTheDocument()
    expect(screen.getByText('json')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Copy the code' })).toBeInTheDocument()
    expect(screen.getByText('Warning')).toBeInTheDocument()
    expect(screen.getByRole('columnheader', { name: 'Port' })).toHaveStyle({ textAlign: 'right' })
    const boxes = screen.getAllByRole('checkbox')
    expect(boxes.map((box) => (box as HTMLInputElement).checked)).toEqual([true, false])
    expect(screen.getByRole('img', { name: 'the rule' })).toHaveAttribute('src', '/api/guides/images/4')
    expect(countTasks(RUNBOOK)).toBe(2)
  })

  it('keeps snake_case names and refuses unsafe links and outside pictures', () => {
    const { container } = show(
      'Set event_ingested and _source.\n[click](javascript:alert(1)) [ok](https://kibana.local/app) ![x](https://evil.example/a.png) [x](\u0001javascript:alert(1))',
    )
    expect(container.querySelector('em')).toBeNull()
    expect(screen.getByText(/event_ingested and _source/)).toBeInTheDocument()
    expect(screen.getByText('click').closest('a')).toBeNull()
    expect(screen.getByRole('link', { name: 'ok' })).toHaveAttribute('rel', 'noopener noreferrer')
    expect(container.querySelector('img')).toBeNull()
    expect(container.querySelector('script, [href^="javascript"]')).toBeNull()
    expect(safeHref('JaVaScRiPt:alert(1)')).toBeNull()
    expect(safeHref('data:text/html,x')).toBeNull()
    expect(safeHref('//evil.example')).toBeNull()
    expect(safeHref('/guides/s3')).toBe('/guides/s3')
    expect(safeImage('/\\evil.example/a.png')).toBeNull()
  })

  it('finds each block its direction and numbers headings for the contents', () => {
    expect(direction('Logstash צריך פתיחת FW לפני שמתחילים')).toBe('rtl')
    expect(direction('Ask the team (צוות) before deleting indices')).toBe('ltr')
    expect(direction('`PUT _ilm/policy/x` יש להריץ')).toBe('rtl')
    expect(blockDirection('Dataset', 'rtl')).toBe('rtl') // a heading of one English word in a Hebrew guide
    expect(blockDirection('Send logs with Logstash to the cluster', 'rtl')).toBe('ltr') // an English sentence
    expect(blockDirection('1.', 'rtl')).toBe('rtl')
    expect(outline('# Install\n## Steps\n## Steps\n#### deep\n## שלבים')).toEqual([
      { level: 1, text: 'Install', id: 'install' },
      { level: 2, text: 'Steps', id: 'steps' },
      { level: 2, text: 'Steps', id: 'steps-2' },
      { level: 2, text: 'שלבים', id: 'שלבים' },
    ])
    expect(parseMarkdown('a\nb\n\nc').map((block) => block.type)).toEqual(['paragraph', 'paragraph'])
  })
})
