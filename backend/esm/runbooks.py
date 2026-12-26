"""The DBA team's runbooks and scripts, read from a .zip of their git repository (portals cannot reach git).

A runbook is a Markdown file that starts with a header:

    ---
    topic: Filebeat          # runbooks with the same topic are grouped together
    platform: vms            # vms or kubernetes (without it: from the folder, rhel-vms/ or kubernetes/)
    kind: runbook            # runbook (steps), explainer, reference or troubleshooting (also on that page)
    order: 6                 # place in the list (optional)
    ---

Markdown without a `topic` is not a runbook (READMEs stay in git). A runbook in another language sits next
to it with the language before the extension: `01-deploy.he.md` is the Hebrew of `01-deploy.md`. It needs no
header (its first heading is its title; a `topic:` line names the topic in that language), and the portal
shows a choice of language on the runbook. The files next to the runbooks (the folder of each runbook and its
subfolders, without `archive/`) come too: scripts, templates and settings, as text.

The variables of the runbooks (`export HARBOR=harbor.example.local  # comment`, in their code blocks and in
`env*.sh` files) become one form: the values filled in show in every command. Passwords are never kept.
"""

import hashlib
import io
import posixpath
import re
import shlex
import zipfile
from dataclasses import dataclass, field

from esm.guides import decode_text, slugify, split_title
from esm.i18n import t

MAX_ZIP = 50 * 1024 * 1024  # the upload
MAX_UNPACKED = 100 * 1024 * 1024
MAX_FILES = 2000  # in the archive
MAX_RUNBOOK = 1024 * 1024
MAX_FILE = 512 * 1024  # a script, template or settings file
PLATFORMS = ("kubernetes", "vms", "any")
KINDS = ("runbook", "explainer", "reference", "troubleshooting")
LANGUAGES = ("he",)  # besides English, the language of the runbook itself
TRANSLATION = re.compile(r"^(?P<base>.+)\.(?P<lang>he)\.(?P<ext>md|markdown)$", re.I)
RESERVED = frozenset({"files", "variables", "import", "versions", "builtin"})
SKIP_FOLDERS = frozenset({"archive", ".git", "node_modules", "__pycache__", "__MACOSX"})

FRONT = re.compile(r"\A﻿?---[ \t]*\n(.*?)\n---[ \t]*(?:\n|\Z)", re.S)
FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})[^\n]*\n(.*?)^ {0,3}\1[ \t]*$", re.S | re.M)
EXPORT = re.compile(r"^\s*export\s+([A-Za-z_][A-Za-z0-9_]*)=(.*)$")
ASSIGN = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)=(.*)$")  # in an env file: `NAME=value`, no export needed
SECTION = re.compile(r"^#\s*-{2,}\s*(.+?)\s*-*\s*$")
LINK = re.compile(r"!?\[[^\]]*\]\(\s*<?([^\s)<>]+)>?(?:\s+\"[^\"]*\")?\s*\)")
REFERENCE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)[}:]|\$([A-Za-z_][A-Za-z0-9_]*)")
REQUIRED = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*):\?")
POSITIONAL = re.compile(r"\$\{(\d)(?::-([^}]*))?\}|\$(\d)")
SECRET = re.compile(r"PASSWORD|PASSWD|SECRET|TOKEN|API_?KEY|(?:^|_)PW$|(?:^|_)PASS$", re.I)

SCRIPT_TYPES = {".sh": "bash", ".bash": "bash", ".py": "python", ".ps1": "powershell"}
TEXT_TYPES = {
    ".yaml": "yaml",
    ".yml": "yaml",
    ".json": "json",
    ".service": "ini",
    ".conf": "ini",
    ".cfg": "ini",
    ".ini": "ini",
    ".properties": "ini",
    ".http": "http",
    ".txt": "text",
    ".env": "bash",
    ".j2": "text",
    ".tpl": "text",
    ".xml": "xml",
    ".sql": "sql",
    ".toml": "ini",
}
TEXT_NAMES = {"dockerfile": "dockerfile", "makefile": "makefile"}


class ImportError_(ValueError):
    pass


# ------------------------------------------------------------------ reading a .zip


def unpack(data: bytes) -> dict[str, bytes]:
    """The files of a .zip in memory (nothing is written to disk), without the one folder every path starts
    with (GitHub's "Download ZIP" puts the repository in `<repo>-<branch>/`)."""
    if len(data) > MAX_ZIP:
        raise ImportError_(t("Import at most {size} MB at once", size=MAX_ZIP // (1024 * 1024)))
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise ImportError_(t("{file}: not a valid .zip", file="zip")) from exc
    infos = [i for i in archive.infolist() if not i.is_dir()]
    if len(infos) > MAX_FILES:
        raise ImportError_(t("{file}: more than {count} files", file="zip", count=MAX_FILES))
    if sum(i.file_size for i in infos) > MAX_UNPACKED:
        raise ImportError_(
            t("{file}: more than {size} MB unpacked", file="zip", size=MAX_UNPACKED // (1024 * 1024))
        )
    out: dict[str, bytes] = {}
    for info in infos:
        path = posixpath.normpath(info.filename.replace("\\", "/")).lstrip("/")
        parts = path.split("/")
        if path.startswith("..") or any(p in SKIP_FOLDERS or p.startswith(".") for p in parts):
            continue
        out[path] = archive.read(info)
    tops = {path.split("/", 1)[0] for path in out}
    if len(tops) == 1 and all("/" in path for path in out):
        top = next(iter(tops))
        out = {path[len(top) + 1 :]: content for path, content in out.items()}
    return out


# ------------------------------------------------------------------ runbooks


def front_matter(text: str) -> tuple[dict[str, str], str]:
    """The header's `key: value` lines (comments after `#` dropped) and the text after it."""
    match = FRONT.match(text)
    if not match:
        return {}, text
    header: dict[str, str] = {}
    for line in match[1].splitlines():
        if ":" not in line or line.lstrip().startswith("#"):
            continue
        key, value = line.split(":", 1)
        value = re.sub(r"\s+#.*$", "", value).strip().strip("\"'")
        header[key.strip().lower()] = value
    return header, text[match.end() :]


def platform_of(value: str, path: str) -> str:
    value = value.strip().lower()
    if value in ("vm", "vms", "rhel", "linux", "rhel-vms"):
        return "vms"
    if value in ("k8s", "kubernetes", "tanzu", "eck"):
        return "kubernetes"
    if value in PLATFORMS:
        return value
    folders = {part.lower() for part in path.split("/")[:-1]}
    if folders & {"kubernetes", "k8s"}:
        return "kubernetes"
    if folders & {"rhel-vms", "vms", "vm", "rhel"}:
        return "vms"
    return "any"


@dataclass
class ParsedRunbook:
    path: str
    title: str
    topic: str
    platform: str
    kind: str
    order: int | None
    body: str
    sha256: str
    # Other languages: {"he": {"title", "topic", "body"}} ("topic" only when the file names one).
    translations: dict[str, dict[str, str]] = field(default_factory=dict)
    others: list[str] = field(default_factory=list)  # the paths of its translations in the repository


@dataclass
class ParsedFile:
    path: str
    kind: str  # script | template | env | config
    language: str
    content: str
    sha256: str


@dataclass
class Library:
    runbooks: list[ParsedRunbook] = field(default_factory=list)
    files: list[ParsedFile] = field(default_factory=list)
    skipped: list[tuple[str, str]] = field(default_factory=list)  # (path, why)


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def read_runbook(path: str, data: bytes) -> ParsedRunbook | None:
    """A runbook, or None for Markdown without a topic."""
    text = decode_text(data).replace("\r\n", "\n")
    header, rest = front_matter(text)
    topic = header.get("topic", "").strip()
    if not topic:
        return None
    name = posixpath.splitext(posixpath.basename(path))[0]
    title, body = split_title(rest, header.get("title") or name.replace("-", " ").replace("_", " ").strip())
    if header.get("title"):
        title = header["title"][:200]
    kind = header.get("kind", "").strip().lower()
    order = header.get("order", "").strip()
    return ParsedRunbook(
        path=path,
        title=title,
        topic=topic[:80],
        platform=platform_of(header.get("platform", ""), path),
        kind=kind if kind in KINDS else "runbook",
        order=int(order) if re.fullmatch(r"-?\d{1,6}", order) else None,
        body=body,
        sha256=_sha(data),
    )


def read_translation(path: str, data: bytes, fallback_title: str) -> dict[str, str]:
    """A runbook's text in another language: its title, its body, and the topic when its header names one."""
    text = decode_text(data).replace("\r\n", "\n")
    header, rest = front_matter(text)
    title, body = split_title(rest, header.get("title") or fallback_title)
    if header.get("title"):
        title = header["title"]
    out = {"title": title[:200], "body": body}
    if header.get("topic", "").strip():
        out["topic"] = header["topic"].strip()[:80]
    return out


def file_type(path: str, content: str) -> tuple[str, str] | None:
    """(kind, language) of a file next to the runbooks, or None for one the portal does not show."""
    name = posixpath.basename(path).lower()
    suffix = posixpath.splitext(name)[1]
    if suffix in (".sh", ".bash") and re.match(r"^env([._-].*)?\.(sh|bash)$", name):
        return "env", "bash"
    if suffix in SCRIPT_TYPES:
        return "script", SCRIPT_TYPES[suffix]
    language = TEXT_TYPES.get(suffix) or TEXT_NAMES.get(name)
    if language is None:
        return None
    return ("template" if re.search(r"\$\{[A-Za-z_]", content) else "config"), language


def read_library(entries: dict[str, bytes]) -> Library:
    """The runbooks of an unpacked repository, and the files in their folders."""
    library = Library()
    translations: dict[
        str, list[tuple[str, str]]
    ] = {}  # the runbook's path -> (language, path) of its translations
    for path in sorted(p for p in entries if p.lower().endswith((".md", ".markdown"))):
        data = entries[path]
        if len(data) > MAX_RUNBOOK:
            library.skipped.append((path, t("larger than {size} KB", size=MAX_RUNBOOK // 1024)))
            continue
        other = TRANSLATION.match(path)
        if other:
            translations.setdefault(f"{other['base']}.{other['ext']}", []).append(
                (other["lang"].lower(), path)
            )
            continue
        runbook = read_runbook(path, data)
        if runbook:
            library.runbooks.append(runbook)
    by_path = {r.path: r for r in library.runbooks}
    for base, others in translations.items():
        for language, path in others:
            runbook = by_path.get(base)
            if runbook is None:
                library.skipped.append(
                    (path, t("a translation of {runbook}, which is not a runbook", runbook=base))
                )
                continue
            runbook.translations[language] = read_translation(path, entries[path], runbook.title)
            runbook.others.append(path)
    for runbook in library.runbooks:
        if runbook.translations:  # a change in any language is a new version of the runbook
            parts = [entries[runbook.path]] + [entries[p] for _, p in sorted(translations[runbook.path])]
            runbook.sha256 = _sha(b"\0".join(parts))
    folders = {posixpath.dirname(r.path) for r in library.runbooks}
    for path in sorted(entries):
        if path.lower().endswith((".md", ".markdown")):
            continue
        if not any(folder == "" or path.startswith(f"{folder}/") for folder in folders):
            continue
        data = entries[path]
        if len(data) > MAX_FILE:
            library.skipped.append((path, t("larger than {size} KB", size=MAX_FILE // 1024)))
            continue
        if b"\x00" in data[:8192]:
            library.skipped.append((path, t("not a text file")))
            continue
        content = decode_text(data).replace("\r\n", "\n")
        found = file_type(path, content)
        if found is None:
            library.skipped.append((path, t("not a script, template or settings file")))
            continue
        library.files.append(ParsedFile(path, found[0], found[1], content, _sha(data)))
    return library


def unique_slugs(paths: list[str], taken: set[str]) -> dict[str, str]:
    """A short name per runbook: its file name ("01-deploy"), with its folder ("elk-airgap-01-deploy")
    when two share one or an earlier one has it (the earlier one keeps its name, so links to it stay)."""
    stems: dict[str, list[str]] = {}
    for path in paths:
        stems.setdefault(slugify(posixpath.splitext(posixpath.basename(path))[0], "runbook"), []).append(path)
    out: dict[str, str] = {}
    for stem, group in stems.items():
        for path in group:
            base = stem
            if len(group) > 1 or stem in taken:
                folder = posixpath.basename(posixpath.dirname(path))
                base = slugify(f"{folder}-{stem}", stem)
            if base in RESERVED:
                base = f"{base}-runbook"
            slug, n = base, 1
            while slug in taken:
                n += 1
                slug = f"{base[:110]}-{n}"
            taken.add(slug)
            out[path] = slug
    return out


# ------------------------------------------------------------------ variables


def code_blocks(markdown: str) -> list[str]:
    return [match[2] for match in FENCE.finditer(markdown)]


@dataclass
class Variable:
    name: str
    example: str  # the value written in git (fake), or the command that works it out
    comment: str
    group: str
    computed: bool  # worked out on the server ($(kubectl ...)): shown, not filled in
    secret: bool  # a password or key: never kept by the portal
    array: bool = False  # a bash array, `ES_IPS=(10.0.0.11 10.0.0.12)`: the value is its words


def _value_and_comment(raw: str) -> tuple[str, str]:
    """`harbor.example.local   # Harbor address` -> ("harbor.example.local", "Harbor address"), minding quotes
    and $( ... )."""
    quote: str | None = None
    depth = 0
    for i, c in enumerate(raw):
        if quote:
            if c == quote:
                quote = None
        elif c in "'\"":
            quote = c
        elif c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
        elif c == "#" and depth <= 0 and (i == 0 or raw[i - 1] in " \t"):
            return raw[:i].strip(), raw[i + 1 :].strip()
    return raw.strip(), ""


def _unquote(value: str) -> str:
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
        return value[1:-1]
    return value


def _array(value: str) -> list[str] | None:
    """The words of `(a b 'c d')`, or None when the value is not a bash array."""
    if not (value.startswith("(") and value.endswith(")")) or value.startswith("$("):
        return None
    try:
        return shlex.split(value[1:-1])
    except ValueError:
        return None


def assignment(line: str, plain: bool = False) -> re.Match[str] | None:
    """`export NAME=value`, and with `plain` (env files) `NAME=value` at the start of a line too."""
    return EXPORT.match(line) or (ASSIGN.match(line) if plain else None)


def exports(text: str, group: str, plain: bool = False) -> list[Variable]:
    """The `export NAME=value  # comment` lines of a shell text, in order (with `plain`, the `NAME=value`
    lines too); `# --- Section ---` lines name the group of the lines under them."""
    out: list[Variable] = []
    for line in text.splitlines():
        section = SECTION.match(line.strip())
        if section:
            group = section[1].strip()[:120]
            continue
        match = assignment(line, plain)
        if not match:
            continue
        value, comment = _value_and_comment(match[2])
        words = _array(value)
        out.append(
            Variable(
                name=match[1],
                example=(" ".join(words) if words is not None else _unquote(value))[:1000],
                comment=comment[:300],
                group=group,
                computed="$(" in value or "`" in value,
                secret=bool(SECRET.search(match[1])),
                array=words is not None,
            )
        )
    return out


def catalog(env_files: list[tuple[str, str]], runbooks: list[tuple[str, str]]) -> list[Variable]:
    """Every variable once: from the env files first (their comments and sections), then from the runbooks'
    code blocks, in the runbooks' order. `env_files` and `runbooks` are (name, text)."""
    seen: dict[str, Variable] = {}
    sources = [(name, text) for name, text in env_files] + [
        (title, "\n".join(code_blocks(body))) for title, body in runbooks
    ]
    for n, (name, text) in enumerate(sources):
        for variable in exports(text, name, plain=n < len(env_files)):
            seen.setdefault(variable.name, variable)
    return list(seen.values())


def names_used(text: str, known: set[str]) -> list[str]:
    """The known variables a text sets or uses, in the order they first show."""
    found: dict[str, None] = {}
    for line in text.splitlines():
        match = assignment(line, plain=True)
        if match and match[1] in known:
            found.setdefault(match[1])
        for ref in REFERENCE.finditer(line):
            name = ref[1] or ref[2]
            if name in known:
                found.setdefault(name)
    return list(found)


# ------------------------------------------------------------------ scripts


@dataclass
class Argument:
    name: str
    example: str


@dataclass
class ScriptInfo:
    doc: str  # its opening comment or docstring
    usage: str  # "python3 serve-models.py <port> <folder>"
    arguments: list[Argument]
    environment: list[str]  # variables it requires (${NAME:?...})


def _docstring(content: str) -> str:
    match = re.match(
        r'(?:#![^\n]*\n)?(?:#[^\n]*\n|\s*\n)*\s*(?:[rubf]{0,2})("""|\'\'\')(.*?)\1', content, re.S
    )
    return match[2].strip("\n") if match else ""


def _comment_block(content: str) -> str:
    lines = content.splitlines()
    out: list[str] = []
    for n, line in enumerate(lines):
        if n == 0 and line.startswith("#!"):
            continue
        stripped = line.strip()
        if stripped.startswith("#"):
            out.append(re.sub(r"^#\s?", "", stripped))
        elif stripped == "" and not out:
            continue
        else:
            break
    return "\n".join(out).strip("\n")


def script_info(path: str, language: str, content: str) -> ScriptInfo:
    """What a script says about itself: its opening comment (or docstring), its usage line and arguments, and
    the variables it needs."""
    doc = _docstring(content) if language == "python" else ""
    doc = doc or _comment_block(content)
    usage = ""
    example = ""
    for line in doc.splitlines():
        found = re.match(r"^\s*usage:\s*(.+)$", line, re.I)
        if found and not usage:
            usage = found[1].strip()
        found = re.match(r"^\s*example:\s*(.+)$", line, re.I)
        if found and not example:
            example = found[1].strip()
    arguments: list[Argument] = []
    if usage:
        names = re.findall(r"<([^<>]+)>", usage)
        examples: list[str] = []
        if example:
            base = posixpath.basename(path)
            words = example.split()
            if base in [posixpath.basename(w) for w in words]:
                index = [posixpath.basename(w) for w in words].index(base)
                examples = words[index + 1 :]
        arguments = [
            Argument(name.strip()[:60], examples[i] if i < len(examples) else "")
            for i, name in enumerate(names[:9])
        ]
    elif language == "bash":
        positions: dict[int, str] = {}
        for match in POSITIONAL.finditer(content):
            number = int(match[1] or match[3])
            if number >= 1:
                positions.setdefault(number, match[2] or "")
        arguments = [
            Argument(t("argument {number}", number=n), positions[n]) for n in sorted(positions) if n <= 9
        ]
    environment = list(dict.fromkeys(REQUIRED.findall(content)))
    return ScriptInfo(doc[:4000], usage[:300], arguments, environment)


# ------------------------------------------------------------------ links


def links(body: str, path: str, targets: dict[str, str]) -> dict[str, str]:
    """The relative links of a runbook that point at another runbook or file of the library, as portal paths:
    `01-deploy.md#step-2` -> `/runbooks/01-deploy#step-2`. `targets` maps library paths to portal paths."""
    out: dict[str, str] = {}
    folder = posixpath.dirname(path)
    for match in LINK.finditer(body):
        href = match[1]
        if re.match(r"^[a-z][a-z0-9+.-]*:", href, re.I) or href.startswith(("/", "#")):
            continue
        target, _, fragment = href.partition("#")
        resolved = posixpath.normpath(posixpath.join(folder, target)) if target else path
        portal = targets.get(resolved) or targets.get(resolved.rstrip("/") + "/README.md")
        if portal:
            out[href] = f"{portal}#{fragment}" if fragment else portal
    return out


def files_of(body: str, path: str, file_paths: list[str]) -> list[str]:
    """The files of the library a runbook uses, in the order it first names them: the ones it links to, and
    the ones in its folder it names in its text (`preflight.sh`, `scripts/check.sh`)."""
    folder = posixpath.dirname(path)
    found: dict[str, int] = {}
    for match in LINK.finditer(body):
        target = match[1].partition("#")[0]
        if not target or re.match(r"^[a-z][a-z0-9+.-]*:", target, re.I) or target.startswith("/"):
            continue
        resolved = posixpath.normpath(posixpath.join(folder, target))
        if resolved in file_paths:
            found.setdefault(resolved, match.start())
    for file_path in file_paths:
        if folder and not file_path.startswith(f"{folder}/"):
            continue
        relative = file_path[len(folder) + 1 :] if folder else file_path
        for name in dict.fromkeys([relative, posixpath.basename(file_path)]):
            mention = re.search(rf"(?<![\w.-]){re.escape(name)}(?![\w-])", body)
            if mention:
                found[file_path] = min(found.get(file_path, mention.start()), mention.start())
    return sorted(found, key=lambda p: found[p])


def summary_line(doc: str) -> str:
    """The first sentence-like line of a script's description, without its own file name in front."""
    for line in doc.splitlines():
        line = line.strip()
        if not line or re.match(r"^(usage|example)s?:", line, re.I) or set(line) <= set("-=#* "):
            continue
        line = re.sub(r"^[\w.-]+\.(?:sh|bash|py|ps1)\s*[-:\u2014\u2013]+\s*", "", line)
        line = re.sub(r",?\s*(?:in this order|as follows|like this)?\s*:$", ".", line)
        return line[:200]
    return ""
