/**
 * What the visual editor can hold: exactly what a guide's Markdown can say (components/Markdown.tsx), so nothing
 * written in the editor is lost when it is saved. No underline (Markdown has none), table cells hold text only,
 * pictures come from the portal only, links go where the page lets them go.
 */
import { Image } from '@tiptap/extension-image'
import { TaskItem, TaskList } from '@tiptap/extension-list'
import { Table, TableCell, TableHeader, TableRow } from '@tiptap/extension-table'
import { Placeholder } from '@tiptap/extensions'
import type { Node as ProseMirrorNode } from '@tiptap/pm/model'
import { Plugin, PluginKey } from '@tiptap/pm/state'
import { Decoration, DecorationSet } from '@tiptap/pm/view'
import { Extension, type Extensions, mergeAttributes, Node } from '@tiptap/react'
import { StarterKit } from '@tiptap/starter-kit'

import { t } from '../../i18n'
import { type AlertKind, alertLabel, blockDirection, direction, safeHref, safeImage } from '../Markdown'

declare module '@tiptap/core' {
  interface Commands<ReturnType> {
    callout: {
      /** Puts the selected blocks in a note box of this kind (or changes the kind of the box they are in). */
      setCallout: (kind: AlertKind) => ReturnType
      /** Takes the selected blocks out of their note box. */
      unsetCallout: () => ReturnType
    }
  }
}

/** A note, tip, important, warning or caution box: "> [!WARNING]" in Markdown. */
const Callout = Node.create({
  name: 'callout',
  group: 'block',
  content: 'block+',
  defining: true,
  addAttributes() {
    return {
      kind: {
        default: 'note',
        parseHTML: (element: HTMLElement) => element.getAttribute('data-callout') ?? 'note',
        renderHTML: (attributes: Record<string, unknown>) => ({ 'data-callout': String(attributes.kind) }),
      },
    }
  },
  parseHTML() {
    return [{ tag: 'div[data-callout]' }]
  },
  renderHTML({ node, HTMLAttributes }) {
    return ['div', mergeAttributes(HTMLAttributes, { class: 'esm-callout', 'data-label': alertLabel(node.attrs.kind as AlertKind) }), 0]
  },
  addCommands() {
    return {
      setCallout:
        (kind) =>
        ({ commands, editor }) =>
          editor.isActive(this.name) ? commands.updateAttributes(this.name, { kind }) : commands.wrapIn(this.name, { kind }),
      unsetCallout:
        () =>
        ({ commands }) =>
          commands.lift(this.name),
    }
  },
})

const ALIGNMENTS = ['left', 'right', 'center']

/** A table column's alignment (":---:" in Markdown), kept on its cells. */
const align = {
  default: null,
  parseHTML: (element: HTMLElement) => {
    const value = element.style.textAlign || element.getAttribute('align') || ''
    return ALIGNMENTS.includes(value) ? value : null
  },
  renderHTML: (attributes: Record<string, unknown>) => (attributes.align ? { style: `text-align: ${String(attributes.align)}` } : {}),
}

const Cell = TableCell.extend({
  content: 'paragraph+',
  addAttributes() {
    return { ...this.parent?.(), align }
  },
})

const HeaderCell = TableHeader.extend({
  content: 'paragraph+',
  addAttributes() {
    return { ...this.parent?.(), align }
  },
})

/** Checklists; a numbered one ("1. [ ] step") keeps its numbers in the Markdown. */
const Checklist = TaskList.extend({
  addAttributes() {
    return {
      ...this.parent?.(),
      ordered: { default: false, rendered: false },
      start: { default: 1, rendered: false },
    }
  },
})

/** Pictures stored in the portal; one from anywhere else shows as its name, as on the page. */
const Picture = Image.extend({
  parseHTML() {
    return [{ tag: 'img[src]', getAttrs: (element: HTMLElement) => (safeImage(element.getAttribute('src') ?? '') ? null : false) }]
  },
  renderHTML({ node, HTMLAttributes }) {
    const src = String(node.attrs.src ?? '')
    if (!safeImage(src)) return ['span', { class: 'esm-md-missing' }, t('[picture: {name}]', { name: String(node.attrs.alt || src) })]
    return ['img', mergeAttributes(this.options.HTMLAttributes, HTMLAttributes)]
  },
}).configure({ inline: true, allowBase64: false })

const LOOK = new PluginKey<{ dir: 'rtl' | 'ltr' | undefined; decorations: DecorationSet }>('esm-page-look')
const OWN_DIRECTION = new Set(['heading', 'paragraph', 'bulletList', 'orderedList', 'taskList', 'blockquote', 'callout', 'table'])
const CONTAINERS = new Set(['blockquote', 'callout', 'bulletList', 'orderedList', 'taskList', 'listItem', 'taskItem'])

/** The words of a part of the guide, as the page counts them for its direction (code is left out). */
function words(node: ProseMirrorNode): string {
  let out = ''
  node.descendants((child) => {
    if (child.type.name === 'codeBlock') return false
    if (child.isText) {
      if (!child.marks.some((mark) => mark.type.name === 'code')) out += child.text ?? ''
    } else if (child.isBlock) {
      out += ' '
    }
    return true
  })
  return out
}

/** Each block's direction as the page finds it, and the language of code blocks, shown above them. */
function pageLook(doc: ProseMirrorNode) {
  const dir = direction(words(doc))
  const decorations: Decoration[] = []
  const visit = (node: ProseMirrorNode, pos: number, inItem: boolean) => {
    const name = node.type.name
    if (name === 'codeBlock') {
      if (node.attrs.language) decorations.push(Decoration.node(pos, pos + node.nodeSize, { 'data-language': String(node.attrs.language) }))
      return
    }
    if (OWN_DIRECTION.has(name) && !(inItem && name === 'paragraph')) {
      const own = blockDirection(words(node), dir)
      if (own) decorations.push(Decoration.node(pos, pos + node.nodeSize, { dir: own }))
    }
    if (CONTAINERS.has(name)) {
      node.forEach((child, offset) => visit(child, pos + 1 + offset, inItem || name === 'listItem' || name === 'taskItem'))
    }
  }
  doc.forEach((child, offset) => visit(child, offset, false))
  return { dir, decorations: DecorationSet.create(doc, decorations) }
}

const PageLook = Extension.create({
  name: 'pageLook',
  addProseMirrorPlugins() {
    return [
      new Plugin({
        key: LOOK,
        state: {
          init: (_, state) => pageLook(state.doc),
          apply: (tr, value) => (tr.docChanged ? pageLook(tr.doc) : value),
        },
        props: {
          decorations: (state) => LOOK.getState(state)?.decorations,
          attributes: (state): Record<string, string> => {
            const dir = LOOK.getState(state)?.dir
            return dir ? { dir } : {}
          },
        },
      }),
    ]
  },
})

/** The editor's extensions (one set per editor). */
export function guideExtensions(): Extensions {
  return [
    StarterKit.configure({
      underline: false,
      heading: { levels: [1, 2, 3, 4, 5, 6] },
      codeBlock: { enableTabIndentation: true, tabSize: 2 },
      link: {
        openOnClick: false,
        autolink: true,
        linkOnPaste: true,
        defaultProtocol: 'https',
        isAllowedUri: (url) => safeHref(url) !== null,
        HTMLAttributes: { target: null, rel: 'noopener noreferrer' },
      },
    }),
    Checklist,
    TaskItem.configure({ nested: true }),
    Table.configure({ resizable: false }),
    TableRow,
    HeaderCell,
    Cell,
    Picture,
    Callout,
    PageLook,
    Placeholder.configure({ placeholder: () => t('Write here. The toolbar adds headings, lists, tables, notes and pictures.') }),
  ]
}
