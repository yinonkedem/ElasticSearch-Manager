import {
  BoldOutlined,
  CheckSquareOutlined,
  CodeOutlined,
  EditOutlined,
  ExclamationCircleOutlined,
  FontSizeOutlined,
  InfoCircleOutlined,
  LinkOutlined,
  OrderedListOutlined,
  PictureOutlined,
  TableOutlined,
} from '@ant-design/icons'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  Alert,
  App,
  AutoComplete,
  Button,
  Card,
  Col,
  Flex,
  Form,
  Input,
  Radio,
  Row,
  Segmented,
  Select,
  Skeleton,
  Tooltip,
  Typography,
  Upload,
} from 'antd'
import type { TextAreaRef } from 'antd/es/input/TextArea'
import { useEffect, useRef, useState, type ClipboardEvent } from 'react'
import { useNavigate, useParams } from 'react-router'

import { api, type Guide, type GuideInput, unwrap } from '../../api/client'
import { firstChange } from '../../components/editor/markdownDoc'
import { VisualEditor } from '../../components/editor/VisualEditor'
import { Markdown } from '../../components/Markdown'
import { t } from '../../i18n'
import { base64, INGEST_TAGS } from './shared'

type Values = Omit<GuideInput, 'version'>
type Mode = 'visual' | 'markdown'

// The way of writing each admin chose last, kept in this browser.
const MODE = 'esm.guide-editor'

function savedMode(): Mode {
  try {
    return localStorage.getItem(MODE) === 'markdown' ? 'markdown' : 'visual'
  } catch {
    return 'visual'
  }
}

const TEMPLATE = `## Before you start

- [ ]

## Steps

1.

> [!NOTE]
>
`

/**
 * Writes a guide or runbook, admins only: in the visual editor (the page as readers see it, with a toolbar), or in
 * Markdown with the page beside it. Both write the same Markdown.
 */
export function GuideEditor() {
  const { slug } = useParams()
  const navigate = useNavigate()
  const { message, modal } = App.useApp()
  const queryClient = useQueryClient()
  const [form] = Form.useForm<Values>()
  const body = (Form.useWatch('body', form) as string | undefined) ?? ''
  const editor = useRef<TextAreaRef>(null)
  const [dirty, setDirty] = useState(false)
  const [mode, setMode] = useState<Mode>(savedMode)
  // The guide opened in Markdown: the visual editor would write it differently from here.
  const [differs, setDiffers] = useState<string | null>(null)

  const existing = useQuery({
    queryKey: ['guide', slug],
    enabled: !!slug,
    queryFn: async (): Promise<Guide> => unwrap(await api.GET('/api/guides/{slug}', { params: { path: { slug: slug ?? '' } } })),
  })
  const categories = useQuery({
    queryKey: ['guide-categories'],
    queryFn: async (): Promise<string[]> => unwrap(await api.GET('/api/guides/categories')),
  })

  useEffect(() => {
    if (existing.data) {
      const g = existing.data
      form.setFieldsValue({ title: g.title, summary: g.summary, body: g.body, audience: g.audience as Values['audience'], category: g.category, tags: g.tags })
      const change = savedMode() === 'visual' ? firstChange(g.body) : null
      if (change) {
        setMode('markdown')
        setDiffers(change)
      }
    }
  }, [existing.data, form])

  const switchTo = (next: Mode) => {
    const go = () => {
      setMode(next)
      setDiffers(null)
      try {
        localStorage.setItem(MODE, next)
      } catch {
        // a browser that keeps nothing: the choice lasts for this page
      }
    }
    const change = next === 'visual' ? firstChange((form.getFieldValue('body') as string | undefined) ?? '') : null
    if (!change) {
      go()
      return
    }
    modal.confirm({
      title: t('Open in the visual editor?'),
      content: t('The visual editor would write part of this text differently, from: “{text}”. Edit there only if that is fine; Markdown keeps the text as it is.', { text: change }),
      okText: t('Open in the visual editor'),
      cancelText: t('Stay in Markdown'),
      onOk: go,
    })
  }

  useEffect(() => {
    if (!dirty) return
    const warn = (event: BeforeUnloadEvent) => event.preventDefault()
    window.addEventListener('beforeunload', warn)
    return () => window.removeEventListener('beforeunload', warn)
  }, [dirty])

  const save = useMutation({
    mutationFn: async (values: Values) => {
      const input: GuideInput = { ...values, version: existing.data?.version ?? null }
      return slug
        ? unwrap(await api.PUT('/api/guides/{slug}', { params: { path: { slug } }, body: input }))
        : unwrap(await api.POST('/api/guides', { body: input }))
    },
    onSuccess: (saved) => {
      setDirty(false)
      void message.success(t('Saved'))
      void queryClient.invalidateQueries({ queryKey: ['guides'] })
      void queryClient.invalidateQueries({ queryKey: ['guide-categories'] })
      queryClient.setQueryData(['guide', saved.slug], saved)
      navigate(`/guides/${saved.slug}`)
    },
  })

  /** Puts text at the cursor (or around the selection), as the toolbar and pictures do. */
  const insert = (before: string, after = '', placeholder = '') => {
    const area = editor.current?.resizableTextArea?.textArea
    const text = (form.getFieldValue('body') as string | undefined) ?? ''
    const start = area?.selectionStart ?? text.length
    const end = area?.selectionEnd ?? text.length
    const selected = text.slice(start, end) || placeholder
    const next = text.slice(0, start) + before + selected + after + text.slice(end)
    form.setFieldValue('body', next)
    setDirty(true)
    requestAnimationFrame(() => {
      area?.focus()
      area?.setSelectionRange(start + before.length, start + before.length + selected.length)
    })
  }
  const line = (prefix: string, placeholder = '', suffix = '') => {
    const text = (form.getFieldValue('body') as string | undefined) ?? ''
    const start = editor.current?.resizableTextArea?.textArea.selectionStart ?? text.length
    const atLineStart = start === 0 || text[start - 1] === '\n'
    insert(`${atLineStart ? '' : '\n'}${prefix}`, suffix, placeholder)
  }

  /** Stores a picture for the guide; its Markdown, or null (the error is shown). */
  const storePicture = async (file: File): Promise<string | null> => {
    try {
      const picture = unwrap(
        await api.POST('/api/guides/{slug}/images', {
          params: { path: { slug: slug ?? 'new' } },
          body: { filename: file.name || 'picture.png', data: await base64(file) },
        }),
      )
      return picture.markdown
    } catch (error) {
      void message.error(error instanceof Error ? error.message : String(error))
      return null
    }
  }
  const uploadPicture = async (file: File) => {
    const markdown = await storePicture(file)
    if (markdown) insert(`${markdown}\n`)
  }
  // A screenshot pasted is stored; text copied from Word (which brings a picture of itself too) stays text.
  const paste = (event: ClipboardEvent<HTMLTextAreaElement>) => {
    const pictures = [...event.clipboardData.files].filter((file) => file.type.startsWith('image/'))
    if (!pictures.length || event.clipboardData.getData('text/plain').trim()) return
    event.preventDefault()
    for (const picture of pictures) void uploadPicture(picture)
  }

  if (slug && existing.isPending) return <Skeleton active />
  if (existing.isError) return <Alert type="error" showIcon title={existing.error.message} />

  const tools = [
    { icon: <FontSizeOutlined />, label: t('Heading'), run: () => line('## ', t('Heading')) },
    { icon: <BoldOutlined />, label: t('Bold'), run: () => insert('**', '**', t('bold text')) },
    { icon: <CodeOutlined />, label: t('Code'), run: () => insert('`', '`', 'code') },
    { icon: <CodeOutlined />, label: t('Code block'), text: '{ }', run: () => line('```\n', 'GET _cluster/health', '\n```\n') },
    { icon: <OrderedListOutlined />, label: t('Numbered steps'), run: () => line('1. ', t('First step')) },
    { icon: <CheckSquareOutlined />, label: t('Checklist'), run: () => line('- [ ] ', t('Something to check')) },
    { icon: <LinkOutlined />, label: t('Link'), run: () => insert('[', '](https://)', t('text')) },
    { icon: <TableOutlined />, label: t('Table'), run: () => line(`| ${t('Column')} | ${t('Column')} |\n|---|---|\n| | |\n`) },
    { icon: <InfoCircleOutlined />, label: t('Note'), run: () => line('> [!NOTE]\n> ', t('Something to know')) },
    { icon: <ExclamationCircleOutlined />, label: t('Warning'), run: () => line('> [!WARNING]\n> ', t('Something to be careful about')) },
  ]

  return (
    <Flex vertical gap={12}>
      <Typography.Title level={3} style={{ margin: 0 }}>
        {slug ? t('Edit the guide') : t('New guide')}
      </Typography.Title>
      <Form
        form={form}
        layout="vertical"
        initialValues={{ audience: 'everyone', tags: [], body: slug ? '' : TEMPLATE }}
        onValuesChange={() => setDirty(true)}
        onFinish={(values) => save.mutate(values)}
      >
        <Row gutter={16}>
          <Col xs={24} lg={12}>
            <Form.Item label={t('Title')} name="title" rules={[{ required: true, whitespace: true, message: t('Give the guide a title') }]}>
              <Input maxLength={200} placeholder={t('For example: Send logs with Logstash')} />
            </Form.Item>
          </Col>
          <Col xs={24} lg={12}>
            <Form.Item label={t('Summary')} name="summary">
              <Input maxLength={500} placeholder={t('One sentence: when to use this guide')} />
            </Form.Item>
          </Col>
          <Col xs={24} lg={8}>
            <Form.Item label={t('Who reads it')} name="audience">
              <Radio.Group
                options={[
                  { value: 'everyone', label: t('Everyone (a guide)') },
                  { value: 'team', label: t('DBA team only (a runbook)') },
                ]}
              />
            </Form.Item>
          </Col>
          <Col xs={24} lg={8}>
            <Form.Item label={t('Category')} name="category">
              <AutoComplete
                allowClear
                maxLength={80}
                placeholder={t('For example Ingest, Runbooks')}
                options={(categories.data ?? []).map((c) => ({ value: c }))}
                filterOption={(input, option) => (option?.value ?? '').toLowerCase().includes(input.toLowerCase())}
              />
            </Form.Item>
          </Col>
          <Col xs={24} lg={8}>
            <Form.Item
              label={t('Tags')}
              name="tags"
              extra={t('Tag logstash, beats, kafka, fluent_bit or application to show the guide in requests that write that way.')}
            >
              <Select mode="tags" tokenSeparators={[',', ' ']} options={INGEST_TAGS.map((tag) => ({ value: tag }))} maxCount={20} />
            </Form.Item>
          </Col>
        </Row>
        <Flex gap={8} wrap align="center" justify="space-between" style={{ marginBottom: 8 }}>
          <Segmented<Mode>
            value={mode}
            onChange={switchTo}
            options={[
              { value: 'visual', label: t('Visual'), icon: <EditOutlined /> },
              { value: 'markdown', label: 'Markdown', icon: <CodeOutlined /> },
            ]}
          />
          {mode === 'markdown' && (
            <Flex gap={4} wrap align="center">
              {tools.map((tool) => (
                <Tooltip key={tool.label} title={tool.label}>
                  <Button size="small" icon={tool.text ? undefined : tool.icon} aria-label={tool.label} onClick={tool.run}>
                    {tool.text}
                  </Button>
                </Tooltip>
              ))}
              <Upload
                accept="image/png,image/jpeg,image/gif,image/webp"
                showUploadList={false}
                beforeUpload={(file) => {
                  void uploadPicture(file)
                  return false
                }}
              >
                <Tooltip title={t('Picture (or paste a screenshot into the text)')}>
                  <Button size="small" icon={<PictureOutlined />} aria-label={t('Picture')} />
                </Tooltip>
              </Upload>
            </Flex>
          )}
        </Flex>
        {differs && mode === 'markdown' && (
          <Alert
            type="info"
            showIcon
            closable
            onClose={() => setDiffers(null)}
            style={{ marginBottom: 8 }}
            title={t('This guide opened in Markdown')}
            description={t('The visual editor would write part of it differently, from: “{text}”. Markdown keeps it exactly as it is.', { text: differs })}
          />
        )}
        {mode === 'visual' ? (
          <Form.Item name="body" style={{ marginBottom: 8 }}>
            <VisualEditor upload={storePicture} />
          </Form.Item>
        ) : (
          <Row gutter={16}>
            <Col xs={24} lg={12}>
              <Form.Item name="body" style={{ marginBottom: 8 }}>
                <Input.TextArea
                  ref={editor}
                  dir="auto"
                  aria-label={t('Text (Markdown)')}
                  autoSize={{ minRows: 22, maxRows: 60 }}
                  onPaste={paste}
                  style={{ fontFamily: 'ui-monospace, SFMono-Regular, Menlo, Consolas, monospace', fontSize: 13 }}
                />
              </Form.Item>
              <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                {t('Markdown: ## heading, **bold**, `code`, ``` code blocks, 1. steps, - [ ] checklists, > [!WARNING] notes, | tables |.')}
              </Typography.Text>
            </Col>
            <Col xs={24} lg={12}>
              <Card size="small" title={t('Preview')} style={{ height: '100%' }}>
                {body.trim() ? <Markdown text={body} /> : <Typography.Text type="secondary">{t('The guide appears here as you write.')}</Typography.Text>}
              </Card>
            </Col>
          </Row>
        )}
        {save.isError && <Alert type="error" showIcon title={save.error.message} style={{ marginTop: 12 }} />}
        <Flex gap={8} style={{ marginTop: 16 }}>
          <Button type="primary" htmlType="submit" loading={save.isPending}>
            {t('Save')}
          </Button>
          <Button
            onClick={() => {
              const leave = () => navigate(slug ? `/guides/${slug}` : '/guides')
              if (!dirty) leave()
              else modal.confirm({ title: t('Leave without saving?'), content: t('Your changes are lost.'), okText: t('Leave'), onOk: leave })
            }}
          >
            {t('Cancel')}
          </Button>
        </Flex>
      </Form>
    </Flex>
  )
}
