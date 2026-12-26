"""Runbooks from a .zip of the DBA repository: headers, files next to them, variables, scripts, links."""

import io
import zipfile

import pytest

from esm import runbooks

DEPLOY = """---
topic: Deploy a cluster   # grouped by this
platform: kubernetes
kind: runbook
order: 1
---

# Deploy Elasticsearch on ECK

See [the script](scripts/push-images.sh), [upgrade](03-upgrade.md#step-2), [web](https://example.com)
and [missing](nothing.md).

```bash
export HARBOR=harbor.example.local          # Harbor address
export AD_BIND_DN='svc-elastic@corp.example.com'   # AD service account
export ES_IP=$(kubectl -n ${ES_NS} get svc x -o jsonpath='{.a}')   # worked out
export HARBOR_PW=changeme
kubectl create secret --docker-server=${HARBOR} --user "$AD_BIND_DN"
```
"""

UPGRADE = """---
topic: Upgrade
---
# Upgrade
Text.
"""

ENV = """# env.example.sh
# --- Deploy (01-deploy.md) ----------
export HARBOR=registry.example     # from the env file
export ES_NS=elastic
"""

PUSH = """#!/usr/bin/env bash
# push-images.sh - load every image archive and push it.
#
# Needs: HARBOR exported.
set -euo pipefail
: "${HARBOR:?export HARBOR first}"
OUT=${1:-bundle}
"""

SERVE = '''#!/usr/bin/env python3
"""serve-models.py - serve the E5 files.

Usage:   python3 serve-models.py <port> <folder>
Example: python3 serve-models.py 8080 /data/ml-models
"""
import sys
'''


def make_zip(files: dict[str, str | bytes], top: str = "elasticsearch-main/") -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for path, content in files.items():
            archive.writestr(top + path, content)
    return buffer.getvalue()


def library() -> runbooks.Library:
    data = make_zip(
        {
            "README.md": "# Elasticsearch\nNo header: not a runbook.",
            "k8s/simple/01-deploy.md": DEPLOY,
            "rhel-vms/03-upgrade.md": UPGRADE,
            "k8s/simple/scripts/push-images.sh": PUSH,
            "k8s/simple/scripts/serve-models.py": SERVE,
            "k8s/simple/scripts/env.example.sh": ENV,
            "k8s/simple/manifests/kibana.yaml": "image: ${HARBOR}/kibana:${ES_VERSION}\n",
            "k8s/simple/manifests/plain.yaml": "a: 1\n",
            "k8s/simple/archive/old.yaml": "old: ${HARBOR}\n",
            "k8s/simple/picture.png": b"\x89PNG\r\n\x1a\n\x00\x00",
            "k8s/simple/.env.local": "SECRET=1",
            "other/tool.sh": "echo not next to a runbook",
        }
    )
    return runbooks.read_library(runbooks.unpack(data))


def test_runbooks_are_markdown_with_a_topic() -> None:
    lib = library()
    by_path = {r.path: r for r in lib.runbooks}
    assert set(by_path) == {"k8s/simple/01-deploy.md", "rhel-vms/03-upgrade.md"}  # the GitHub folder is gone
    deploy = by_path["k8s/simple/01-deploy.md"]
    assert (deploy.title, deploy.topic, deploy.platform, deploy.kind, deploy.order) == (
        "Deploy Elasticsearch on ECK",
        "Deploy a cluster",
        "kubernetes",
        "runbook",
        1,
    )
    assert not deploy.body.startswith("---") and "# Deploy" not in deploy.body
    upgrade = by_path["rhel-vms/03-upgrade.md"]
    assert (upgrade.platform, upgrade.kind, upgrade.order) == ("vms", "runbook", None)  # from its folder


def test_files_next_to_the_runbooks_come_as_text() -> None:
    lib = library()
    kinds = {f.path: f.kind for f in lib.files}
    assert kinds == {
        "k8s/simple/scripts/push-images.sh": "script",
        "k8s/simple/scripts/serve-models.py": "script",
        "k8s/simple/scripts/env.example.sh": "env",
        "k8s/simple/manifests/kibana.yaml": "template",
        "k8s/simple/manifests/plain.yaml": "config",
    }
    skipped = dict(lib.skipped)
    assert (
        "k8s/simple/picture.png" in skipped
    )  # not text; archive/, hidden and far-away files are not even listed
    assert not any(p.startswith(("other/", "k8s/simple/archive")) or ".env" in p for p in skipped)


def test_a_zip_without_a_shared_folder_keeps_its_paths() -> None:
    data = make_zip({"a/01.md": UPGRADE, "b/x.md": "# x"}, top="")
    assert set(runbooks.unpack(data)) == {"a/01.md", "b/x.md"}
    with pytest.raises(runbooks.ImportError_):
        runbooks.unpack(b"not a zip")


def test_variables_come_from_env_files_then_runbooks() -> None:
    lib = library()
    env = [("env.example.sh", f.content) for f in lib.files if f.kind == "env"]
    variables = {v.name: v for v in runbooks.catalog(env, [(r.title, r.body) for r in lib.runbooks])}
    assert list(variables) == ["HARBOR", "ES_NS", "AD_BIND_DN", "ES_IP", "HARBOR_PW"]
    assert variables["HARBOR"].example == "registry.example"  # the env file wins
    assert variables["HARBOR"].group == "Deploy (01-deploy.md)"
    assert variables["AD_BIND_DN"].example == "svc-elastic@corp.example.com"
    assert variables["AD_BIND_DN"].comment == "AD service account"
    assert variables["ES_IP"].computed and "$(kubectl" in variables["ES_IP"].example
    assert variables["ES_IP"].comment == "worked out"
    assert variables["HARBOR_PW"].secret
    body = next(r.body for r in lib.runbooks if r.topic == "Deploy a cluster")
    used = runbooks.names_used("\n".join(runbooks.code_blocks(body)), set(variables))
    assert used == ["HARBOR", "AD_BIND_DN", "ES_IP", "ES_NS", "HARBOR_PW"]


VM_ENV = """# env.example.sh - every value the scripts use. Every script loads env.sh by itself.
# --- The 5 VMs ----------
CLUSTER_NAME=es-prod
ES_IPS=(10.0.0.11 10.0.0.12 '10.0.0.13')        # same order as ES_NAMES
KIBANA_URL=http://${KIBANA_IP}:5601   # the address users type
ES_SNAPSHOT_DIR=                      # optional
SSH_USER="admin"                      # a user with sudo
  INDENTED=no
# OLD=commented
"""


def test_env_files_without_export_and_with_arrays() -> None:
    variables = {v.name: v for v in runbooks.catalog([("env.example.sh", VM_ENV)], [])}
    assert list(variables) == ["CLUSTER_NAME", "ES_IPS", "KIBANA_URL", "ES_SNAPSHOT_DIR", "SSH_USER"]
    ips = variables["ES_IPS"]
    assert (ips.array, ips.example, ips.comment, ips.group) == (
        True,
        "10.0.0.11 10.0.0.12 10.0.0.13",
        "same order as ES_NAMES",
        "The 5 VMs",
    )
    assert variables["SSH_USER"].example == "admin" and not variables["SSH_USER"].array
    kibana = variables["KIBANA_URL"]
    assert kibana.example == "http://${KIBANA_IP}:5601" and not kibana.computed
    # In a runbook's commands a plain `NAME=value` is not a variable of the runbooks.
    assert runbooks.catalog([], [("Deploy", "```bash\nv=9.3.3\n```")]) == []
    assert runbooks.names_used(VM_ENV, set(variables)) == list(variables)


def test_scripts_describe_themselves() -> None:
    push = runbooks.script_info("scripts/push-images.sh", "bash", PUSH)
    assert push.doc.startswith("push-images.sh - load every image archive")
    assert push.environment == ["HARBOR"]
    assert [(a.name, a.example) for a in push.arguments] == [("argument 1", "bundle")]
    serve = runbooks.script_info("scripts/serve-models.py", "python", SERVE)
    assert serve.usage == "python3 serve-models.py <port> <folder>"
    assert [(a.name, a.example) for a in serve.arguments] == [("port", "8080"), ("folder", "/data/ml-models")]


def test_links_to_other_runbooks_and_files_open_in_the_portal() -> None:
    targets = {
        "k8s/simple/scripts/push-images.sh": "/runbooks/files/3",
        "k8s/simple/03-upgrade.md": "/runbooks/upgrade",
    }
    assert runbooks.links(DEPLOY, "k8s/simple/01-deploy.md", targets) == {
        "scripts/push-images.sh": "/runbooks/files/3",
        "03-upgrade.md#step-2": "/runbooks/upgrade#step-2",
    }


def test_a_runbook_uses_the_files_it_links_to_or_names() -> None:
    body = (
        "Run `preflight.sh` first, then [check](scripts/check.sh) and\n"
        "```bash\nsudo scripts/check-network.sh\n```\n"
        "Copy env.example.sh to env.sh. Not mylib.sh."
    )
    files = [
        "vms/elk/scripts/check.sh",
        "vms/elk/scripts/check-network.sh",
        "vms/elk/scripts/preflight.sh",
        "vms/elk/scripts/env.example.sh",
        "vms/elk/scripts/lib.sh",
        "k8s/scripts/preflight.sh",  # another runbook's folder
    ]
    assert runbooks.files_of(body, "vms/elk/01-deploy.md", files) == [
        "vms/elk/scripts/preflight.sh",
        "vms/elk/scripts/check.sh",
        "vms/elk/scripts/check-network.sh",
        "vms/elk/scripts/env.example.sh",
    ]


def test_a_script_says_what_it_is_for_in_one_line() -> None:
    assert runbooks.summary_line(runbooks.script_info("s/push-images.sh", "bash", PUSH).doc) == (
        "load every image archive and push it."
    )
    assert runbooks.summary_line("# ------\nUsage: x.sh <a>\n") == ""
    upgrade = "upgrade.sh - upgrade this VM. Run as root, one VM at a time, in this order:"
    assert runbooks.summary_line(upgrade) == "upgrade this VM. Run as root, one VM at a time."


def test_short_names_are_unique() -> None:
    slugs = runbooks.unique_slugs(["a/01-deploy.md", "b/01-deploy.md", "c/files.md"], {"01-deploy"})
    assert slugs == {
        "a/01-deploy.md": "a-01-deploy",
        "b/01-deploy.md": "b-01-deploy",
        "c/files.md": "files-runbook",
    }
    # A later import: the first 01-deploy keeps its name, the new one gets its folder.
    assert runbooks.unique_slugs(["rhel-vms/elk-airgap/01-deploy.md"], {"01-deploy"}) == {
        "rhel-vms/elk-airgap/01-deploy.md": "elk-airgap-01-deploy"
    }


DEPLOY_HE = """---
topic: פריסת cluster
---

# פריסת Elasticsearch על ECK

ראו [את הסקריפט](scripts/push-images.sh).

```bash
export HARBOR=harbor.example.local          # כתובת Harbor
```
"""


def test_a_runbook_in_hebrew_sits_next_to_it_and_is_the_same_runbook() -> None:
    files = {"k8s/01-deploy.md": DEPLOY, "k8s/01-deploy.he.md": DEPLOY_HE, "k8s/09-lost.he.md": DEPLOY_HE}
    lib = runbooks.read_library(runbooks.unpack(make_zip(files)))
    assert [r.path for r in lib.runbooks] == ["k8s/01-deploy.md"]  # one runbook, not two
    deploy = lib.runbooks[0]
    assert deploy.title == "Deploy Elasticsearch on ECK" and deploy.topic == "Deploy a cluster"
    hebrew = deploy.translations["he"]
    assert (hebrew["title"], hebrew["topic"]) == ("פריסת Elasticsearch על ECK", "פריסת cluster")
    assert hebrew["body"].lstrip().startswith("ראו") and not hebrew["body"].startswith("---")
    assert [path for path, _ in lib.skipped] == ["k8s/09-lost.he.md"]  # a translation of nothing
    # A change in the Hebrew alone is a new version of the runbook.
    changed = runbooks.read_library(
        runbooks.unpack(make_zip({**files, "k8s/01-deploy.he.md": DEPLOY_HE + "\nעוד שורה.\n"}))
    )
    assert changed.runbooks[0].sha256 != deploy.sha256
    english_only = runbooks.read_library(runbooks.unpack(make_zip({"k8s/01-deploy.md": DEPLOY})))
    assert english_only.runbooks[0].translations == {}
