import { QueryClient } from '@tanstack/react-query'
import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { Providers } from '../../Providers'
import { routes } from '../../routes'
import type { RunbookVariable } from '../../api/client'
import { ADMIN_SESSION, PORTAL, fakeApi, json } from '../../test/fakeApi'
import { fenceFor, fileName, fillCodeBlocks, runbookMarkdown } from './exporting'
import { envFile, joined, substitute } from './variables'

const WHEN = '2026-12-03T08:00:00Z'
const summary = (slug: string, topic: string, platform: string, title: string, order: number) => ({
  slug, path: `${platform}/${slug}.md`, title, topic, platform, kind: 'runbook', order, version: 1, imported_at: WHEN, imported_by: 'yinon',
})
const LIBRARY = {
  runbooks: [
    summary('01-deploy', 'Deploy a cluster', 'kubernetes', 'Elasticsearch on ECK', 1),
    summary('filebeat-k8s', 'Filebeat', 'kubernetes', 'Filebeat on ECK', 2),
    summary('filebeat-vms', 'Filebeat', 'vms', 'Filebeat on the RHEL servers', 2),
  ],
  files: [
    { id: 7, path: 'kubernetes/scripts/push-images.sh', kind: 'script', language: 'bash', version: 1, imported_at: WHEN, summary: 'load every image archive and push it' },
    { id: 8, path: 'kubernetes/notes/old.sh', kind: 'script', language: 'bash', version: 1, imported_at: WHEN, summary: '' },
  ],
  uses: { '01-deploy': [7], 'filebeat-k8s': [7], 'filebeat-vms': [] },
}
const VARIABLE: Omit<RunbookVariable, 'name' | 'example'> = { comment: '', group: 'Deploy', computed: false, secret: false, array: false, value: null, updated_at: null, updated_by: null }
const VARIABLES: RunbookVariable[] = [
  { ...VARIABLE, name: 'HARBOR', example: 'harbor.example.local', comment: 'Harbor address' },
  { ...VARIABLE, name: 'CLUSTER', example: 'es-prod' },
  { ...VARIABLE, name: 'HARBOR_PW', example: 'x', secret: true },
]
const DEPLOY = {
  ...LIBRARY.runbooks[0],
  body: '## Step 1 — Push the images\n\nWith [the script](scripts/push-images.sh) or [elsewhere](old.md).\n\n```bash\nexport HARBOR=harbor.example.local   # Harbor address\nkubectl get es ${CLUSTER} -n $HARBOR\n```\n\n## Step 2 — Check',
  links: { 'scripts/push-images.sh': '/runbooks/files/7' },
  variables: ['HARBOR', 'CLUSTER', 'HARBOR_PW'],
  files: [LIBRARY.files[0]],
}
const EXPORTED_FILE = {
  ...LIBRARY.files[0],
  content: '#!/usr/bin/env bash\necho ${HARBOR}\n',
  folder: 'kubernetes',
  relative: 'scripts/push-images.sh',
  doc: '',
  usage: '',
  arguments: [],
  environment: [],
  variables: ['HARBOR'],
  used_by: [],
}

function show(path: string) {
  const router = createMemoryRouter(routes, { initialEntries: [path] })
  render(
    <Providers queryClient={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <RouterProvider router={router} />
    </Providers>,
  )
  return router
}

function base() {
  return {
    'GET /api/auth/me': () => json(ADMIN_SESSION),
    'GET /api/portal': () => json(PORTAL),
    'GET /api/requests/counts': () => json({ to_review: 0, waiting_on_me: 0 }),
    'GET /api/runbooks': () => json(LIBRARY),
  }
}

describe('variables in commands', () => {
  it('fills in export lines and references, and leaves the rest as written', () => {
    const text = "export HARBOR=harbor.example.local   # Harbor address\nexport DN='a b'  # x\necho ${HARBOR}/$PROJECT $HARBORX ${ECK_ES_PASSWORD}"
    const segments = substitute(text, { HARBOR: 'harbor.prod', DN: "it's here" })
    expect(joined(segments)).toBe("export HARBOR=harbor.prod            # Harbor address\nexport DN='it'\\''s here' # x\necho harbor.prod/$PROJECT $HARBORX ${ECK_ES_PASSWORD}")
    expect(segments.filter((s) => s.filled).map((s) => s.text)).toEqual(['harbor.prod', "'it'\\''s here'", 'harbor.prod'])
    expect(substitute('export ES_IP=$(kubectl get svc -o x)   # worked out', { ES_IP: '1.2.3.4' })[1]).toEqual({ text: '1.2.3.4', filled: true })
    expect(joined(substitute("envsubst '${HARBOR} ${CLUSTER}' < a.yaml\nname: ${CLUSTER}", { HARBOR: 'h', CLUSTER: 'c' }))).toBe("envsubst '${HARBOR} ${CLUSTER}' < a.yaml\nname: c")
    expect(joined(substitute('export A=example.local   # a\nexport B=x             # b', { A: 'h', B: 'a-much-longer-value' }))).toBe(
      'export A=h               # a\nexport B=a-much-longer-value # b',
    )
  })

  it('fills in an env.sh without export, and bash arrays', () => {
    const text = "CLUSTER_NAME=es-prod\nES_IPS=(10.0.0.11 10.0.0.12)        # same order\nES_SNAPSHOT_DIR=      # optional\nCLUSTER_NAME=x ./run.sh\n  CLUSTER_NAME=indented\necho $ES_IPS ${CLUSTER_NAME}"
    const filled = substitute(text, { CLUSTER_NAME: 'logs', ES_IPS: '10.1.0.1 10.1.0.2 10.1.0.3', ES_SNAPSHOT_DIR: '/mnt/snap' }, new Set(['ES_IPS']))
    expect(joined(filled)).toBe(
      'CLUSTER_NAME=logs\nES_IPS=(10.1.0.1 10.1.0.2 10.1.0.3) # same order\nES_SNAPSHOT_DIR=/mnt/snap # optional\nCLUSTER_NAME=logs ./run.sh\n  CLUSTER_NAME=indented\necho $ES_IPS logs',
    )
    expect(envFile([{ ...VARIABLE, name: 'ES_IPS', example: '10.0.0.11 10.0.0.12', array: true }], 'T')).toContain('export ES_IPS=(10.0.0.11 10.0.0.12)\n')
  })

  it('writes env.sh with the values, the examples, and no passwords', () => {
    const text = envFile(
      [
        { ...VARIABLE, name: 'HARBOR', example: 'harbor.example.local', comment: 'Harbor address', value: 'harbor.prod' },
        { ...VARIABLE, name: 'CLUSTER', example: 'es-prod' },
        { ...VARIABLE, name: 'ES_IP', example: '$(kubectl get svc x)', computed: true, group: 'After deploy' },
        { ...VARIABLE, name: 'HARBOR_PW', example: 'changeme', secret: true, group: 'After deploy' },
      ],
      'Test',
    )
    expect(text).toContain('# --- Deploy ---\nexport HARBOR=harbor.prod   # Harbor address\nexport CLUSTER=es-prod\n')
    expect(text).toContain('# --- After deploy ---\nexport ES_IP=$(kubectl get svc x)\n# export HARBOR_PW=...')
    expect(text).not.toContain('changeme')
  })
})

describe('exporting a runbook', () => {
  it('fills in only the code blocks, and puts the files after the text', () => {
    const body = 'Set `$HARBOR` first.\n\n```bash\nexport HARBOR=x   # registry\necho $HARBOR\n```\n\n~~~\n$HARBOR\n~~~'
    expect(fillCodeBlocks(body, { HARBOR: 'h.prod' }, new Set())).toBe(
      'Set `$HARBOR` first.\n\n```bash\nexport HARBOR=h.prod # registry\necho h.prod\n```\n\n~~~\nh.prod\n~~~',
    )
    const text = runbookMarkdown({
      title: 'Deploy',
      about: [['Topic', 'Deploy a cluster']],
      body: 'Text.',
      files: [{ relative: 'scripts/a.sh', language: 'bash', summary: 'does a', content: 'echo ```\n' }],
      filesHeading: 'Scripts and files',
    })
    expect(text).toBe('# Deploy\n\n- **Topic:** Deploy a cluster\n\nText.\n\n## Scripts and files\n\n### scripts/a.sh\n\ndoes a\n\n````bash\necho ```\n````\n')
    expect(fenceFor('no ticks')).toBe('```')
    expect(fileName('Runbook: ELK on RHEL VMs (RPM)', 'pdf')).toBe('Runbook-ELK-on-RHEL-VMs-RPM.pdf')
    expect(fileName('התקנה על VMs', 'md')).toBe('התקנה-על-VMs.md')
  })
})

describe('runbooks', () => {
  afterEach(() => localStorage.clear())

  it('shows topics with an option per platform, and what is not written yet', async () => {
    fakeApi(base())
    show('/runbooks')
    const filebeat = (await screen.findByText('Filebeat')).closest('.ant-card') as HTMLElement
    expect(within(filebeat).getByRole('link', { name: /On Kubernetes/ })).toHaveAttribute('href', '/runbooks/filebeat-k8s')
    expect(within(filebeat).getByRole('link', { name: /On VMs/ })).toHaveAttribute('href', '/runbooks/filebeat-vms')
    const deploy = screen.getByText('Deploy a cluster').closest('.ant-card') as HTMLElement
    expect(within(deploy).getByText('On VMs: not written yet')).toBeInTheDocument()
    const user = userEvent.setup()
    await user.click(screen.getByText('On VMs', { selector: '.ant-segmented-item-label' }))
    expect(screen.queryByText('Deploy a cluster')).toBeNull()
  })

  it('offers the newer runbooks that come with ES Manager, and imports them after a check', async () => {
    const builtin = {
      available: true, repository: 'https://github.com/yinonkedem/elasticsearch', commit: 'd5753bff905831206a1c2b3f1de1c9e5e5ce0a00',
      committed_at: '2026-12-14T08:38:59Z', synced_at: '2026-12-14T08:42:36Z', runbooks: 10, files: 38, newer: 2,
    }
    const change = (path: string, kind: string, c: string, topic?: string) => ({ path, kind, change: c, topic: topic ?? null, title: topic ?? null, platform: topic ? 'vms' : null })
    const preview = {
      applied: false,
      runbooks: [change('rhel-vms/upgrade/01-upgrade-with-scripts.md', 'runbook', 'new', 'Upgrade'), change('vms/filebeat-vms.md', 'runbook', 'removed', 'Filebeat')],
      files: [change('rhel-vms/upgrade/scripts/plan.sh', 'script', 'new')],
      skipped: [],
    }
    const sent: unknown[] = []
    fakeApi({
      ...base(),
      'GET /api/runbooks/builtin': () => json(builtin),
      'POST /api/runbooks/import/builtin': async (request) => {
        const body = (await request.json()) as { dry_run: boolean }
        sent.push(body)
        return json({ ...preview, applied: !body.dry_run })
      },
    })
    show('/runbooks')
    const banner = await screen.findByText(/ES Manager comes with 2 new or updated runbooks and scripts/)
    const user = userEvent.setup()
    await user.click(within(banner.closest('.ant-alert') as HTMLElement).getByRole('button', { name: 'Review and import' }))
    const dialog = await screen.findByRole('dialog')
    expect(within(dialog).getByText(/carries a copy of https:\/\/github.com\/yinonkedem\/elasticsearch .*commit d5753bf.*10 runbooks and 38 scripts/)).toBeInTheDocument()
    await user.click(within(dialog).getByRole('button', { name: 'Check' }))
    expect(await within(dialog).findByText(/3 changes from the runbooks that come with ES Manager/)).toBeInTheDocument()
    expect(within(dialog).getByText(/1 runbooks and files of this portal are not in the copy/)).toBeInTheDocument()
    await user.click(within(dialog).getByRole('button', { name: 'Apply 3 changes' }))
    expect(await within(dialog).findByText('Imported: 3 changes')).toBeInTheDocument()
    expect(sent).toEqual([{ dry_run: true }, { dry_run: false }])
  })

  it('shows the scripts under the runbooks that use them', async () => {
    fakeApi(base())
    show('/runbooks?tab=files')
    const deploy = (await screen.findByRole('link', { name: 'Elasticsearch on ECK' })).closest('.ant-card') as HTMLElement
    expect(within(deploy).getByRole('link', { name: 'push-images.sh' })).toHaveAttribute('href', '/runbooks/files/7')
    expect(within(deploy).getByText('load every image archive and push it')).toBeInTheDocument()
    const filebeat = screen.getByRole('link', { name: 'Filebeat on ECK' }).closest('.ant-card') as HTMLElement
    expect(within(filebeat).getByRole('link', { name: 'push-images.sh' })).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: 'Filebeat on the RHEL servers' })).toBeNull() // no files
    const others = screen.getByText('Not named in any runbook').closest('.ant-card') as HTMLElement
    expect(within(others).getByRole('link', { name: 'old.sh' })).toBeInTheDocument()
  })

  it('exports a runbook as Markdown with its values and its scripts', async () => {
    fakeApi({
      ...base(),
      'GET /api/runbooks/01-deploy': () => json(DEPLOY),
      'GET /api/runbooks/variables': () => json(VARIABLES.map((v) => (v.name === 'HARBOR' ? { ...v, value: 'harbor.prod' } : v))),
      'GET /api/runbooks/files/7': () => json(EXPORTED_FILE),
    })
    const blobs: Blob[] = []
    const createObjectURL = vi.fn((blob: Blob) => {
      blobs.push(blob)
      return 'blob:x'
    })
    Object.assign(URL, { createObjectURL, revokeObjectURL: vi.fn() })
    show('/runbooks/01-deploy')
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: /Export/ }))
    await user.click(screen.getByRole('radio', { name: /Markdown/ }))
    await user.click(screen.getByRole('button', { name: 'Download' }))
    await vi.waitFor(() => expect(blobs).toHaveLength(1))
    const text = await blobs[0]!.text()
    expect(text).toContain('# Elasticsearch on ECK\n')
    expect(text).toContain('with the values of Production')
    expect(text).toMatch(/export HARBOR=harbor\.prod +# Harbor address/)
    expect(text).toContain('### scripts/push-images.sh\n\nload every image archive and push it\n\n```bash\n#!/usr/bin/env bash\necho ${HARBOR}\n```') // scripts as written
  })

  it('prints a runbook as a PDF: only its document, named after it', async () => {
    fakeApi({ ...base(), 'GET /api/runbooks/01-deploy': () => json(DEPLOY), 'GET /api/runbooks/variables': () => json(VARIABLES), 'GET /api/runbooks/files/7': () => json(EXPORTED_FILE) })
    const print = vi.fn()
    Object.assign(window, { print })
    show('/runbooks/01-deploy')
    const user = userEvent.setup()
    await user.click(await screen.findByRole('button', { name: /Export/ }))
    await user.click(screen.getByRole('button', { name: 'Make the PDF' }))
    await vi.waitFor(() => expect(print).toHaveBeenCalled())
    expect(document.body).toHaveClass('esm-printing')
    expect(document.title).toBe('Elasticsearch-on-ECK')
    const doc = document.querySelector('.esm-print-doc') as HTMLElement
    expect(within(doc).getByRole('heading', { name: 'Elasticsearch on ECK' })).toBeInTheDocument()
    expect(within(doc).getByRole('heading', { name: 'scripts/push-images.sh' })).toBeInTheDocument()
    window.dispatchEvent(new Event('afterprint'))
    await vi.waitFor(() => expect(document.querySelector('.esm-print-doc')).toBeNull())
    expect(document.body).not.toHaveClass('esm-printing')
  })

  it('a runbook shows its steps, its links in the portal, and the commands with the values filled in', async () => {
    let saved: Record<string, unknown> | null = null
    let variables = VARIABLES
    fakeApi({
      ...base(),
      'GET /api/runbooks/01-deploy': () => json(DEPLOY),
      'GET /api/runbooks/variables': () => json(variables),
      'PUT /api/runbooks/variables': async (request) => {
        saved = (await request.json()) as Record<string, unknown>
        variables = VARIABLES.map((v) => (v.name === 'HARBOR' ? { ...v, value: 'harbor.prod.local', updated_by: 'yinon', updated_at: WHEN } : v))
        return json(variables)
      },
    })
    show('/runbooks/01-deploy')
    expect(await screen.findByRole('heading', { name: 'Elasticsearch on ECK' })).toBeInTheDocument()
    expect(screen.getByText('0 of 2 steps done')).toBeInTheDocument()
    await userEvent.setup().click(screen.getByRole('checkbox', { name: 'Step 1 — Push the images' }))
    expect(screen.getByText('1 of 2 steps done')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'the script' })).toHaveAttribute('href', '/runbooks/files/7')
    expect(screen.getByText('elsewhere')).toHaveAttribute('title', 'Not in the portal: only in git')
    expect(screen.getByText(/kubectl get es \$\{CLUSTER\}/)).toBeInTheDocument() // nothing filled in yet

    const user = userEvent.setup()
    await user.click(screen.getByRole('button', { name: /Your values \(0 of 2\)/ }))
    const drawer = await screen.findByRole('dialog')
    expect(within(drawer).getByPlaceholderText(/A password/)).toBeDisabled()
    await user.type(within(drawer).getByPlaceholderText('harbor.example.local'), 'harbor.prod.local')
    await user.click(within(drawer).getByRole('button', { name: /Save 1 values/ }))
    expect(saved).toEqual({ values: { HARBOR: 'harbor.prod.local' } })
    const filled = await screen.findAllByText('harbor.prod.local', { selector: 'mark' })
    expect(filled).toHaveLength(2) // the export line and $HARBOR
  })

  it('a script page builds the command that runs it', async () => {
    fakeApi({
      ...base(),
      'GET /api/runbooks/variables': () => json(VARIABLES.map((v) => (v.name === 'HARBOR' ? { ...v, value: 'harbor.prod' } : v))),
      'GET /api/runbooks/files/7': () =>
        json({
          ...LIBRARY.files[0],
          content: '#!/usr/bin/env bash\n# push-images.sh - push them\n: "${HARBOR:?}"\n',
          folder: 'kubernetes',
          relative: 'scripts/push-images.sh',
          doc: 'push-images.sh - push them',
          usage: '',
          arguments: [{ name: 'argument 1', example: 'bundle' }],
          environment: ['HARBOR', 'PROJECT'],
          variables: ['HARBOR'],
          used_by: [LIBRARY.runbooks[0]],
        }),
    })
    show('/runbooks/files/7')
    expect(await screen.findByText('push-images.sh - push them', { selector: 'pre' })).toBeInTheDocument()
    const command = 'cd kubernetes   # from the top of the repository\nexport HARBOR=harbor.prod\nexport PROJECT=<PROJECT>\nbash scripts/push-images.sh bundle'
    expect(await screen.findByText((_, element) => element?.tagName === 'CODE' && element.textContent === command)).toBeInTheDocument()
    expect(screen.getByRole('link', { name: /Deploy a cluster/ })).toHaveAttribute('href', '/runbooks/01-deploy')
  })
})

describe('a runbook in two languages', () => {
  afterEach(() => localStorage.clear())

  it('shows a choice of language, keeps it, and fills in the values in either one', async () => {
    const hebrew = {
      ...DEPLOY,
      languages: { he: { title: 'Elasticsearch על ECK', topic: 'פריסת cluster' } },
      bodies: { he: '## שלב 1 — דחיפת ה-images\n\n```bash\nexport HARBOR=harbor.example.local   # כתובת Harbor\nkubectl get es ${CLUSTER} -n $HARBOR\n```\n\n## שלב 2 — בדיקה' },
    }
    fakeApi({
      ...base(),
      'GET /api/runbooks': () => json({ ...LIBRARY, runbooks: [{ ...LIBRARY.runbooks[0], languages: hebrew.languages }, ...LIBRARY.runbooks.slice(1)] }),
      'GET /api/runbooks/01-deploy': () => json(hebrew),
      'GET /api/runbooks/variables': () => json(VARIABLES.map((v) => (v.name === 'CLUSTER' ? { ...v, value: 'es-prod' } : v))),
    })
    show('/runbooks/01-deploy')
    expect(await screen.findByRole('heading', { name: 'Elasticsearch on ECK' })).toBeInTheDocument() // the portal is in English
    const user = userEvent.setup()
    await user.click(screen.getByText('עברית'))
    expect(await screen.findByRole('heading', { name: 'Elasticsearch על ECK' })).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'שלב 1 — דחיפת ה-images' })).toBeInTheDocument()
    expect(screen.getByText('0 of 2 steps done')).toBeInTheDocument()
    expect(screen.getAllByText('es-prod', { selector: 'mark' }).length).toBeGreaterThan(0)
    expect(localStorage.getItem('esm.runbook.language')).toBe('he')
  })

  it('lists runbooks in the language chosen last, and finds them in both', async () => {
    localStorage.setItem('esm.runbook.language', 'he')
    fakeApi({
      ...base(),
      'GET /api/runbooks': () =>
        json({ ...LIBRARY, runbooks: [{ ...LIBRARY.runbooks[0], languages: { he: { title: 'Elasticsearch על ECK', topic: 'פריסת cluster' } } }, ...LIBRARY.runbooks.slice(1)] }),
      'GET /api/runbooks/builtin': () => json({ available: false, runbooks: 0, files: 0, newer: 0 }),
    })
    show('/runbooks')
    expect(await screen.findByText('פריסת cluster')).toBeInTheDocument()
    expect(screen.getByText('Elasticsearch על ECK')).toBeInTheDocument()
    expect(screen.getByText('Filebeat on ECK')).toBeInTheDocument() // only in English: shown in English
    await userEvent.setup().type(screen.getByPlaceholderText(/Search/), 'Deploy a')
    expect(screen.getByText('Elasticsearch על ECK')).toBeInTheDocument()
  })
})
