import {
  BoldOutlined,
  CheckSquareOutlined,
  ClearOutlined,
  CodeOutlined,
  DeleteColumnOutlined,
  DeleteOutlined,
  DeleteRowOutlined,
  DisconnectOutlined,
  DownOutlined,
  InfoCircleOutlined,
  InsertRowBelowOutlined,
  InsertRowRightOutlined,
  ItalicOutlined,
  LinkOutlined,
  MinusOutlined,
  OrderedListOutlined,
  PictureOutlined,
  RedoOutlined,
  StrikethroughOutlined,
  TableOutlined,
  UndoOutlined,
  UnorderedListOutlined,
} from '@ant-design/icons'
import type { EditorView } from '@tiptap/pm/view'
import { type Editor, EditorContent, useEditor, useEditorState } from '@tiptap/react'
import { Button, Divider, Dropdown, Flex, Input, Modal, Select, theme, Tooltip, Typography, Upload } from 'antd'
import { type ReactNode, useEffect, useMemo, useRef, useState } from 'react'

import { t } from '../../i18n'
import { type AlertKind, alertLabel, parseInline, safeHref } from '../Markdown'
import { guideExtensions } from './extensions'
import { docToMarkdown, markdownToDoc } from './markdownDoc'

interface Props {
  /** The guide's Markdown. */
  value?: string
  onChange?: (markdown: string) => void
  /** Stores a picture in the portal and gives its Markdown ("![name](/api/guides/images/7)"), or null. */
  upload: (file: File) => Promise<string | null>
  id?: string
}

type Level = 1 | 2 | 3 | 4 | 5 | 6

const KINDS: AlertKind[] = ['note', 'tip', 'important', 'warning', 'caution']
const MOD = typeof navigator !== 'undefined' && /Mac|iPhone|iPad/.test(navigator.platform) ? '⌘' : 'Ctrl+'

const pictures = (files: FileList | null | undefined): File[] => [...(files ?? [])].filter((file) => file.type.startsWith('image/'))

/** What was typed in the link box, as an address: "kibana.local" is a web address, "a@b.org" an email. */
function linkAddress(input: string): string {
  const value = input.trim()
  if (/^[^\s@/:]+@[^\s@/]+\.[^\s@/]+$/.test(value)) return `mailto:${value}`
  if (/^(www\.|[\w-]+(\.[\w-]+)+(:\d+)?(\/|$))/i.test(value)) return `https://${value}`
  return value
}

function Tool({ label, icon, text, active = false, disabled, onClick }: {
  label: string
  icon?: ReactNode
  text?: string
  active?: boolean
  disabled?: boolean
  onClick: () => void
}) {
  return (
    <Tooltip title={label}>
      <Button
        size="small"
        color={active ? 'primary' : 'default'}
        variant={active ? 'filled' : 'text'}
        icon={icon}
        aria-label={label}
        aria-pressed={active}
        disabled={disabled}
        // The editor keeps its selection while a tool is pressed.
        onMouseDown={(event) => event.preventDefault()}
        onClick={onClick}
      >
        {text}
      </Button>
    </Tooltip>
  )
}

/**
 * Writes a guide as the page shows it: a toolbar like a word processor's, no Markdown signs. The guide is still
 * kept as Markdown (components/editor/markdownDoc.ts); this editor reads and writes it.
 */
export function VisualEditor({ value = '', onChange, upload, id }: Props) {
  const { token } = theme.useToken()
  const change = useRef(onChange)
  const store = useRef(upload)
  useEffect(() => {
    change.current = onChange
    store.current = upload
  })
  // Read once: the document the editor starts with, and the Markdown it writes back.
  const [start] = useState(() => {
    const doc = markdownToDoc(value)
    return { doc, written: docToMarkdown(doc) }
  })
  // The text as it was given: while the document writes back the same Markdown, the text stays exactly as it was
  // (opening a guide, or undoing every change, does not rewrite it).
  const given = useRef({ text: value, written: start.written })
  const emitted = useRef(value)
  const editorRef = useRef<Editor | null>(null)
  // A long guide is written to Markdown after a pause in typing, not at every key; leaving the text (to save, or to
  // switch to Markdown) writes it at once.
  const later = useRef<ReturnType<typeof setTimeout> | null>(null)
  const slow = useRef(false)
  const [extensions] = useState(guideExtensions)
  const [link, setLink] = useState<string | null>(null) // the link box, open with this address
  const [linkError, setLinkError] = useState<string | null>(null)
  const [uploading, setUploading] = useState(0)

  const editorProps = useMemo(() => {
    const insertPictures = async (files: File[]) => {
      setUploading((n) => n + files.length)
      for (const file of files) {
        try {
          const markdown = await store.current(file)
          const picture = markdown ? parseInline(markdown).find((node) => node.type === 'image') : undefined
          if (picture?.type === 'image') editorRef.current?.chain().focus().setImage({ src: picture.src, alt: picture.alt }).run()
        } finally {
          setUploading((n) => n - 1)
        }
      }
    }
    return {
      attributes: { class: 'esm-md esm-editor', role: 'textbox', 'aria-multiline': 'true', 'aria-label': t('Text of the guide') },
      // A screenshot pasted or a picture dropped is stored in the portal. Text copied from Word also brings a picture
      // of itself: it is pasted as text.
      handlePaste: (_view: EditorView, event: ClipboardEvent) => {
        const files = pictures(event.clipboardData?.files)
        if (!files.length || event.clipboardData?.getData('text/plain').trim()) return false
        void insertPictures(files)
        return true
      },
      handleDrop: (view: EditorView, event: DragEvent, _slice: unknown, moved: boolean) => {
        const files = pictures(event.dataTransfer?.files)
        if (moved || !files.length) return false
        const at = view.posAtCoords({ left: event.clientX, top: event.clientY })
        if (at) editorRef.current?.commands.setTextSelection(at.pos)
        void insertPictures(files)
        return true
      },
      handleKeyDown: (_view: EditorView, event: KeyboardEvent) => {
        if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k') {
          setLink(String(editorRef.current?.getAttributes('link').href ?? ''))
          return true
        }
        return false
      },
      insertPictures,
    }
  }, [])

  const write = () => {
    later.current = null
    const current = editorRef.current
    if (!current) return
    const started = performance.now()
    const written = docToMarkdown(current.getJSON())
    slow.current = performance.now() - started > 12
    const next = written === given.current.written ? given.current.text : written
    if (next === emitted.current) return
    emitted.current = next
    change.current?.(next)
  }
  const flush = () => {
    if (!later.current) return
    clearTimeout(later.current)
    write()
  }

  const editor = useEditor({
    extensions,
    content: start.doc,
    immediatelyRender: true,
    editorProps,
    onUpdate: ({ editor: current }) => {
      editorRef.current = current
      if (later.current) clearTimeout(later.current)
      if (slow.current) later.current = setTimeout(write, 300)
      else write()
    },
    onBlur: () => flush(),
  })
  useEffect(() => () => flush(), []) // a long guide closed within the pause is still written
  useEffect(() => {
    editorRef.current = editor
  }, [editor])

  // A text from outside (the guide arrived, or a version was restored): shown as it is, not undoable.
  useEffect(() => {
    if (value === emitted.current) return
    const doc = markdownToDoc(value)
    given.current = { text: value, written: docToMarkdown(doc) }
    emitted.current = value
    editor.chain().setMeta('addToHistory', false).setContent(doc, { emitUpdate: false }).run()
  }, [editor, value])

  const state = useEditorState({
    editor,
    selector: ({ editor: e }) => ({
      bold: e.isActive('bold'),
      italic: e.isActive('italic'),
      strike: e.isActive('strike'),
      code: e.isActive('code'),
      link: e.isActive('link'),
      heading: ([1, 2, 3, 4, 5, 6] as const).find((level) => e.isActive('heading', { level })) ?? 0,
      bulletList: e.isActive('bulletList'),
      orderedList: e.isActive('orderedList'),
      taskList: e.isActive('taskList'),
      callout: e.isActive('callout') ? String(e.getAttributes('callout').kind ?? 'note') : null,
      quote: e.isActive('blockquote'),
      codeBlock: e.isActive('codeBlock'),
      language: String(e.getAttributes('codeBlock').language ?? ''),
      table: e.isActive('table'),
      undo: e.can().undo(),
      redo: e.can().redo(),
    }),
  })

  const run = () => editor.chain().focus()
  // A menu or list that closes gives the focus back to its own button: the text takes it back, to type on.
  const backToText = () => requestAnimationFrame(() => editor.commands.focus())

  const applyLink = () => {
    if (link === null) return
    const href = linkAddress(link)
    if (!href) {
      run().extendMarkRange('link').unsetLink().run()
    } else if (!safeHref(href)) {
      setLinkError(
        t('A link may go to a web address ({web}), an email ({mail}) or a page of the portal ({page}).', {
          web: 'https://…',
          mail: 'mailto:…',
          page: '/guides/…',
        }),
      )
      return
    } else if (editor.state.selection.empty && !editor.isActive('link')) {
      run().insertContent({ type: 'text', text: href, marks: [{ type: 'link', attrs: { href } }] }).unsetMark('link').run()
    } else {
      run().extendMarkRange('link').setLink({ href }).run()
    }
    setLink(null)
    setLinkError(null)
  }

  const box = (key: string) => {
    if (key === 'none') {
      if (state.callout) run().unsetCallout().run()
      else run().lift('blockquote').run()
    } else if (key === 'quote') {
      if (state.callout) run().unsetCallout().setBlockquote().run()
      else run().setBlockquote().run()
    } else {
      if (state.quote) run().lift('blockquote').setCallout(key as AlertKind).run()
      else run().setCallout(key as AlertKind).run()
    }
  }

  const styles = [
    { value: 'p', label: t('Text') },
    { value: '2', label: t('Heading 1') },
    { value: '3', label: t('Heading 2') },
    { value: '4', label: t('Heading 3') },
  ]
  if (state.heading && ![2, 3, 4].includes(state.heading)) styles.push({ value: String(state.heading), label: t('Heading') })

  return (
    <div
      id={id}
      className="esm-editor-frame"
      style={{ border: `1px solid ${token.colorBorder}`, borderRadius: token.borderRadiusLG, background: token.colorBgContainer }}
    >
      <Flex
        role="toolbar"
        aria-label={t('Formatting')}
        wrap
        gap={2}
        align="center"
        style={{
          position: 'sticky',
          top: 0,
          zIndex: 3,
          padding: '4px 8px',
          background: token.colorBgContainer,
          borderBottom: `1px solid ${token.colorBorderSecondary}`,
          borderStartStartRadius: token.borderRadiusLG,
          borderStartEndRadius: token.borderRadiusLG,
        }}
      >
        <Tool label={t('Undo')} icon={<UndoOutlined />} disabled={!state.undo} onClick={() => run().undo().run()} />
        <Tool label={t('Redo')} icon={<RedoOutlined />} disabled={!state.redo} onClick={() => run().redo().run()} />
        <Divider orientation="vertical" />
        <Select
          size="small"
          aria-label={t('Text style')}
          value={state.heading ? String(state.heading) : 'p'}
          options={styles}
          popupMatchSelectWidth={false}
          style={{ width: 120 }}
          onChange={(level: string) => {
            if (level === 'p') run().setParagraph().run()
            else run().setHeading({ level: Number(level) as Level }).run()
            backToText()
          }}
        />
        <Divider orientation="vertical" />
        <Tool label={`${t('Bold')} (${MOD}B)`} icon={<BoldOutlined />} active={state.bold} onClick={() => run().toggleBold().run()} />
        <Tool label={`${t('Italic')} (${MOD}I)`} icon={<ItalicOutlined />} active={state.italic} onClick={() => run().toggleItalic().run()} />
        <Tool label={t('Strikethrough')} icon={<StrikethroughOutlined />} active={state.strike} onClick={() => run().toggleStrike().run()} />
        <Tool label={`${t('Code')} (${MOD}E)`} icon={<CodeOutlined />} active={state.code} onClick={() => run().toggleCode().run()} />
        <Tool
          label={`${t('Link')} (${MOD}K)`}
          icon={<LinkOutlined />}
          active={state.link}
          onClick={() => setLink(String(editor.getAttributes('link').href ?? ''))}
        />
        {state.link && (
          <Tool label={t('Remove the link')} icon={<DisconnectOutlined />} onClick={() => run().extendMarkRange('link').unsetLink().run()} />
        )}
        <Divider orientation="vertical" />
        <Tool label={t('Bulleted list')} icon={<UnorderedListOutlined />} active={state.bulletList} onClick={() => run().toggleBulletList().run()} />
        <Tool label={t('Numbered steps')} icon={<OrderedListOutlined />} active={state.orderedList} onClick={() => run().toggleOrderedList().run()} />
        <Tool label={t('Checklist')} icon={<CheckSquareOutlined />} active={state.taskList} onClick={() => run().toggleTaskList().run()} />
        <Divider orientation="vertical" />
        <Dropdown
          trigger={['click']}
          menu={{
            items: [
              ...KINDS.map((kind) => ({ key: kind, label: alertLabel(kind) })),
              { key: 'quote', label: t('Quote') },
              ...(state.callout || state.quote ? [{ type: 'divider' as const }, { key: 'none', label: t('Remove the box') }] : []),
            ],
            selectable: true,
            selectedKeys: [state.callout ?? (state.quote ? 'quote' : '')],
            onClick: ({ key }) => {
              box(key)
              backToText()
            },
          }}
        >
          <Button
            size="small"
            color={state.callout || state.quote ? 'primary' : 'default'}
            variant={state.callout || state.quote ? 'filled' : 'text'}
            icon={<InfoCircleOutlined />}
            onMouseDown={(event) => event.preventDefault()}
          >
            {t('Note')} <DownOutlined style={{ fontSize: 10 }} />
          </Button>
        </Dropdown>
        <Tool label={t('Code block')} text="{ }" active={state.codeBlock} onClick={() => run().toggleCodeBlock().run()} />
        {state.codeBlock && (
          <Input
            size="small"
            aria-label={t('Language of the code')}
            placeholder={t('Language')}
            value={state.language}
            style={{ width: 110 }}
            onChange={(event) => editor.commands.updateAttributes('codeBlock', { language: event.target.value.replace(/[\s`]/g, '') || null })}
          />
        )}
        <Tool label={t('Table')} icon={<TableOutlined />} disabled={state.table} onClick={() => run().insertTable({ rows: 3, cols: 2, withHeaderRow: true }).run()} />
        {state.table && (
          <>
            <Tool label={t('Add a row')} icon={<InsertRowBelowOutlined />} onClick={() => run().addRowAfter().run()} />
            <Tool label={t('Add a column')} icon={<InsertRowRightOutlined />} onClick={() => run().addColumnAfter().run()} />
            <Tool label={t('Delete the row')} icon={<DeleteRowOutlined />} onClick={() => run().deleteRow().run()} />
            <Tool label={t('Delete the column')} icon={<DeleteColumnOutlined />} onClick={() => run().deleteColumn().run()} />
            <Tool label={t('Delete the table')} icon={<DeleteOutlined />} onClick={() => run().deleteTable().run()} />
          </>
        )}
        <Upload
          accept="image/png,image/jpeg,image/gif,image/webp"
          showUploadList={false}
          beforeUpload={(file) => {
            void editorProps.insertPictures([file])
            return false
          }}
        >
          <Tooltip title={t('Picture (or paste a screenshot into the text)')}>
            <Button size="small" variant="text" color="default" icon={<PictureOutlined />} loading={uploading > 0} aria-label={t('Picture')} />
          </Tooltip>
        </Upload>
        <Tool label={t('Line')} icon={<MinusOutlined />} onClick={() => run().setHorizontalRule().run()} />
        <Tool label={t('Clear the formatting')} icon={<ClearOutlined />} onClick={() => run().unsetAllMarks().clearNodes().run()} />
      </Flex>
      <EditorContent editor={editor} />
      <Modal
        open={link !== null}
        title={t('Link')}
        okText={t('Apply')}
        cancelText={t('Cancel')}
        onOk={applyLink}
        onCancel={() => {
          setLink(null)
          setLinkError(null)
        }}
        destroyOnHidden
      >
        <Typography.Paragraph type="secondary">
          {t('A web address ({web}), an email or a page of the portal ({page}). Leave it empty to remove the link.', {
            web: 'https://…',
            page: '/guides/…',
          })}
        </Typography.Paragraph>
        <Input
          autoFocus
          aria-label={t('Address')}
          value={link ?? ''}
          status={linkError ? 'error' : undefined}
          onChange={(event) => {
            setLink(event.target.value)
            setLinkError(null)
          }}
          onPressEnter={applyLink}
        />
        {linkError && (
          <Typography.Text type="danger" style={{ display: 'block', marginTop: 8 }}>
            {linkError}
          </Typography.Text>
        )}
      </Modal>
    </div>
  )
}
