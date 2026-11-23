"""Demo projects in a running dev portal (make seed-portal). Safe to run again.

Creates the teams of the dev clusters as projects (payments owns its patterns through _meta, the others
through rules), two developer accounts that see only their own projects, and leaves a few index patterns
unowned on purpose, so the portal can suggest their owners. The two local portals link to each other.

    uv run --project backend python scripts/seed_portal.py --url http://127.0.0.1:8081
"""

import argparse
import socket
from pathlib import Path
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parent.parent
CA = ROOT / "deploy" / "compose" / ".dev" / "certs" / "ca" / "ca.crt"
# The two local portals (make run, make run-prod) link to each other; each leaves its own address out.
DEV_PORTALS = [
    {"name": "Development", "url": "http://localhost:8080", "color": "#067647"},
    {"name": "Production", "url": "http://127.0.0.1:8081", "color": "#b42318"},
]
# The dev stack's stand-in for Active Directory (OpenLDAP: uid and groupOfNames instead of AD's attributes).
DEV_DIRECTORY = {
    "enabled": True,
    "urls": ["ldaps://localhost:1636"],
    "bind_dn": "cn=svc-esm,ou=Service,dc=example,dc=local",
    "bind_password": "svc-esm-pass",
    "user_base": "dc=example,dc=local",
    "user_filter": "(&(objectClass=inetOrgPerson)(uid={username}))",
    "username_attribute": "uid",
    "group_mode": "filter",
    "group_filter": "(&(objectClass=groupOfNames)(member={user_dn}))",
    "tls_mode": "strict",
    "role_mappings": [{"group": "ES-DBA", "role": "admin"}],
}
PROJECT_GROUPS = {"payments": ["ES-Payments"]}

DEVELOPER_PASSWORD = "dev-portal-pass"  # noqa: S105 - dev-only demo accounts
PROJECTS: list[dict[str, Any]] = [
    {
        "slug": "payments",
        "name": "Payments API",
        "team": "Payments",
        "criticality": "critical",
        "classification": "confidential",
        "description": "Card payment requests and their outcome, kept 30 days for troubleshooting.",
        "aliases": ["pay"],
        "contacts": [
            {"role": "lead", "name": "Dana Levi", "email": "dana.levi@example.local"},
            {"role": "on_call", "name": "Payments on-call", "phone": "+972-3-555-0101"},
        ],
        "rules": [],  # owned through _meta.project in its index template
    },
    {
        "slug": "orders",
        "name": "Orders",
        "team": "Commerce",
        "criticality": "high",
        "classification": "confidential",
        "description": "Customer orders and their items.",
        "contacts": [{"role": "lead", "name": "Noa Cohen", "email": "noa.cohen@example.local"}],
        "rules": [],  # left to the suggestions: its name, and the role orders_writer
    },
    {
        "slug": "knowledge-base",
        "name": "Knowledge base",
        "team": "Support",
        "criticality": "low",
        "classification": "internal",
        "description": "Help articles with semantic search.",
        "aliases": ["kb"],
        "contacts": [{"role": "technical", "name": "Tamar Shani", "email": "tamar.shani@example.local"}],
        "rules": [],  # suggested through its other name "kb"
    },
    {
        "slug": "catalog",
        "name": "Product catalog",
        "team": "Commerce",
        "criticality": "medium",
        "classification": "internal",
        "description": "Product search for the web shop.",
        "contacts": [{"role": "technical", "name": "Omer Katz", "email": "omer.katz@example.local"}],
        "rules": ["catalog-products*"],
    },
    {
        "slug": "legacy-jobs",
        "name": "Legacy batch jobs",
        "team": "Operations",
        "criticality": "low",
        "classification": "internal",
        "description": "Daily job logs of the old batch system (to be retired).",
        "aliases": ["legacy"],
        "contacts": [{"role": "lead", "name": "Bob Mizrahi", "email": "bob.mizrahi@example.local"}],
        "rules": ["app-legacy-*"],
    },
    {
        "slug": "iot",
        "name": "IoT sensors",
        "team": "R&D",
        "criticality": "medium",
        "classification": "internal",
        "description": "Temperature and humidity of the sites, every minute.",
        "contacts": [{"role": "technical", "name": "Yael Ben-David", "email": "yael.bd@example.local"}],
        "rules": ["metrics-iot.*"],
    },
    {
        "slug": "dba",
        "name": "DBA team",
        "team": "Infrastructure",
        "criticality": "high",
        "classification": "internal",
        "description": "ES Manager's own history and the clusters' audit logs.",
        "contacts": [{"role": "lead", "name": "DBA team", "email": "dba@example.local"}],
        "rules": ["esm-*", "logs-elasticsearch.*"],
    },
]
DEVELOPERS = {"alice": ("Alice (Payments)", "payments"), "bob": ("Bob (Legacy jobs)", "legacy-jobs")}
# Where the dev stack's audit logs go (deploy/compose/filebeat): es-dev for the central zone, prod-a for prod.
AUDIT_HOLDERS = ("dev", "prod-a")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--url", default="http://localhost:8080")
    parser.add_argument("--user", default="admin")
    parser.add_argument("--password", default="admin-dev-password")
    args = parser.parse_args()

    portal = httpx.Client(base_url=args.url, timeout=30)
    signed_in = portal.post("/api/auth/login", json={"username": args.user, "password": args.password})
    signed_in.raise_for_status()
    portal.headers["X-CSRF-Token"] = signed_in.json()["csrf_token"]

    existing = {p["slug"]: p["id"] for p in portal.get("/api/projects").json()}
    for spec in PROJECTS:
        rules = spec["rules"]
        body = {k: v for k, v in spec.items() if k != "rules"}
        if spec["slug"] not in existing:
            created = portal.post("/api/projects", json=body)
            created.raise_for_status()
            existing[spec["slug"]] = created.json()["id"]
        project_id = existing[spec["slug"]]
        have = {r["pattern"] for r in portal.get(f"/api/projects/{project_id}").json()["rules"]}
        for pattern in rules:
            if pattern not in have:
                portal.post(f"/api/projects/{project_id}/rules", json={"pattern": pattern}).raise_for_status()

    users = {u["username"]: u["id"] for u in portal.get("/api/admin/users").json()}
    for username, (display_name, slug) in DEVELOPERS.items():
        if username not in users:
            created = portal.post(
                "/api/admin/users",
                json={
                    "username": username,
                    "display_name": display_name,
                    "password": DEVELOPER_PASSWORD,
                    "roles": ["developer"],
                },
            )
            created.raise_for_status()
            users[username] = created.json()["id"]
        member = portal.put(
            f"/api/projects/{existing[slug]}/members/{users[username]}", json={"role": "member"}
        )
        member.raise_for_status()

    # Sign-in with the dev directory, when it runs (make dev-up starts it): ES-DBA are admins.
    with socket.socket() as probe:
        directory_up = probe.connect_ex(("127.0.0.1", 1636)) == 0
    if directory_up and CA.exists():
        portal.put("/api/admin/directory", json=DEV_DIRECTORY | {"ca_pem": CA.read_text()}).raise_for_status()
        for slug, groups in PROJECT_GROUPS.items():
            portal.patch(
                f"/api/projects/{existing[slug]}", json={"directory_groups": groups}
            ).raise_for_status()

    # Who did what: each dev zone's Filebeat ships its audit logs into one cluster of the zone.
    clusters = {c["slug"]: c["id"] for c in portal.get("/api/admin/clusters").json()}
    holder = next((clusters[slug] for slug in AUDIT_HOLDERS if slug in clusters), None)
    connected = portal.get("/api/admin/audit/sources").json()["sources"]
    if holder and not any(source["cluster_id"] == holder for source in connected):
        portal.post("/api/admin/audit/sources", json={"cluster_id": holder, "history_days": 7}).raise_for_status()

    if not portal.get("/api/system/portal-links").json():
        portal.put("/api/system/portal-links", json={"links": DEV_PORTALS}).raise_for_status()

    projects = portal.get("/api/projects").json()
    unowned = portal.get("/api/ownership/unowned").json()
    print(f"{args.url}: {len(projects)} projects")
    for p in projects:
        print(f"  {p['slug']:12} {p['patterns']} index pattern(s)")
    print(f"  unowned: {', '.join(f['name'] for f in unowned) or 'none'}")
    print(f"Developers alice and bob sign in with {DEVELOPER_PASSWORD} and see only their project.")
    if directory_up:
        print(
            "AD sign-in (dev directory): yoni / yoni-ad-pass (ES-DBA, admin), dana / dana-ad-pass (payments)."
        )


if __name__ == "__main__":
    main()
