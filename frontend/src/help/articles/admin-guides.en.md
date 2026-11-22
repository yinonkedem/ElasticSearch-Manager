---
title: Write guides and runbooks
summary: The editor and its Markdown, pictures, who reads a guide, tags that show it in requests, versions, and moving guides between portals.
audience: admin
order: 250
---
**Guides** are for everyone who signs in; **runbooks** are the DBA team's own procedures (deploy a cluster, connect S3, install Metricbeat or Filebeat), and only admins see them.

## Write one

1. **Guides** → **New guide**.
2. **Title**, **Summary** (one sentence: when to use it), **Who reads it**: **Everyone (a guide)** or **DBA team only (a runbook)**, **Category**, **Tags**.
3. Write on the left; the right side shows the page as readers see it. The toolbar adds a heading, bold, code, a code block, numbered steps, a checklist, a link, a table, a note and a warning.
4. Pictures: paste a screenshot into the text, or use the picture button (PNG, JPEG, GIF or WebP, up to 2 MB). They are kept in the portal.
5. **Save**.

## Markdown in short

| Write | To get |
|---|---|
| `## Steps` | A heading (it shows in **Contents**) |
| `**bold**`, `*italic*`, `` `code` `` | Bold, italic, code |
| `1. Open the firewall` | Numbered steps |
| `- [ ] FW ticket opened` | A checklist readers tick |
| ```` ``` ```` on the lines before and after | A code block with a **Copy** button |
| `> [!NOTE]`, `> [!TIP]`, `> [!WARNING]` | A note, a tip, a warning |
| `\| a \| b \|` then `\|---\|---\|` | A table |
| `[text](https://...)` | A link |

## Show a guide in requests

Tag a guide `logstash`, `beats`, `kafka`, `fluent_bit` or `application`: it shows to teams that choose that way of writing in a request, and in their request's **Guide** tab.

## Versions

Every save is a version. **Versions** lists them; **View** one, then **Restore this version** brings it back as the newest (nothing is lost). If someone saved while you were editing, the portal says so instead of overwriting their text.

## Import and export

- **Import files…**: Word (`.docx`), Markdown (`.md`) or text (`.txt`) files, or a `.zip` of a folder with its pictures. A Word document becomes a guide with its headings, numbered steps, lists, tables, bold, links and pictures; its title is the document's title (or first heading), and the document itself stays with the guide for readers to download (**Made from**). In Markdown files, the first `# heading` becomes the title. A folder becomes the category, and the pictures the text links to are stored with it. Imported files are runbooks unless you choose **Everyone who signs in**. Old `.doc` files: save them as `.docx` first.
- **Export all (.zip)**: every guide and runbook with its pictures. Import that file in another environment's portal (with **Update guides that have the same short name…**) to have the same guides there.
