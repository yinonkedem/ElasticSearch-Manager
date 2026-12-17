"""What else works with a cluster (Components scan), from answers shaped like Elasticsearch's."""

from esm import components

# GET _nodes/stats/http: Filebeat 9 says only "beats" (seen on a real 9.5.6), Logstash names itself and its
# version, the nodes' own health checks run curl on localhost, the portal is es-manager.
HTTP = {
    "n1": {
        "name": "es-01",
        "http": {
            "clients": [
                {
                    "agent": "beats",
                    "remote_address": "10.0.0.21:53664",
                    "opened_time_millis": 1_797_499_734_556,
                    "last_request_time_millis": 1_797_499_735_559,
                    "request_count": 27,
                },
                {
                    "agent": "Logstash/8.19.2 (OS=Linux-5.14.0-amd64; JVM=Eclipse Adoptium 21.0.6) "
                    "logstash-output-elasticsearch/12.0.2",
                    "remote_address": "10.0.0.30:40000",
                    "opened_time_millis": 1_797_499_000_000,
                    "request_count": 500,
                },
                {"agent": "curl/7.76.1", "remote_address": "[::1]:49402", "closed_time_millis": 1},
                {"agent": "es-manager/2.3.1", "remote_address": "10.0.0.5:1000", "x_opaque_id": "es-manager"},
                {"agent": "python-requests/2.32", "remote_address": "10.0.0.9:2000", "request_count": 3},
            ]
        },
    },
    "n2": {
        "name": "es-02",
        "http": {
            "clients": [
                {
                    "agent": "Logstash/8.19.2 (OS=Linux)",
                    "remote_address": "10.0.0.30:40001",
                    "request_count": 20,
                    "closed_time_millis": 1_797_499_800_000,
                },
                {
                    "agent": "elastic-transport-js/8.15",
                    "x_opaque_id": "abc;kibana:task manager",
                    "remote_address": "10.0.0.40:1",
                },
            ]
        },
    },
}

ACTIVITY = {
    "aggregations": {
        "hosts": {
            "buckets": [
                {
                    "key": "web-01.corp.local",
                    "doc_count": 900,
                    "agents": {
                        "buckets": [
                            {
                                "key": "filebeat",
                                "doc_count": 800,
                                "versions": {"buckets": [{"key": "8.19.2"}]},
                                "last": {"value_as_string": "2026-12-17T10:00:00.000Z"},
                            },
                            {
                                "key": "metricbeat",
                                "doc_count": 100,
                                "versions": {"buckets": [{"key": "8.19.2"}]},
                                "last": {"value_as_string": "2026-12-17T10:00:05.000Z"},
                            },
                        ]
                    },
                    "os_name": {"buckets": [{"key": "Red Hat Enterprise Linux"}]},
                    "os_version": {"buckets": [{"key": "9.4 (Plow)"}]},
                },
                {
                    "key": "ES-01",
                    "doc_count": 50,
                    "agents": {
                        "buckets": [{"key": "metricbeat", "doc_count": 50, "versions": {"buckets": []}}]
                    },
                },
            ]
        }
    }
}


def test_each_program_is_known_by_its_user_agent() -> None:
    assert components.client_kind("beats") == ("beats", None)
    assert components.client_kind("Elastic-Filebeat/7.17.0 (linux; amd64)") == ("filebeat", "7.17.0")
    assert components.client_kind("Logstash/8.19.2 (OS=Linux)") == ("logstash", "8.19.2")
    assert components.client_kind("elastic-transport-js/8.15", "x;kibana:alerting") == ("kibana", None)
    assert components.client_kind("Kibana/8.19.2") == ("kibana", "8.19.2")
    assert components.client_kind("es-manager/2.3.1")[0] == "es-manager"
    assert components.client_kind("python-requests/2.32") == ("other", None)
    assert components.ip_of("[::1]:49402") == "::1" and components.ip_of("10.0.0.21:53664") == "10.0.0.21"


def test_connections_leave_out_the_portal_and_local_health_checks() -> None:
    found = {(c["kind"], c["ip"]): c for c in components.connections(HTTP)}
    assert set(found) == {
        ("beats", "10.0.0.21"),
        ("logstash", "10.0.0.30"),
        ("kibana", "10.0.0.40"),
        ("other", "10.0.0.9"),
    }
    logstash = found[("logstash", "10.0.0.30")]
    # One Logstash server talking to two nodes: one line, both nodes, all its requests.
    assert logstash["nodes"] == ["es-01", "es-02"] and logstash["requests"] == 520 and logstash["open"]
    assert logstash["version"] == "8.19.2" and logstash["last"].startswith("2026-12-")


def test_index_names_tell_the_beats_versions_and_monitoring() -> None:
    names = components.from_names(
        {
            "data_streams": ["filebeat-8.19.2", "metricbeat-8.19.2", "logs-system.syslog-default", "logs-x"],
            "indices": [
                ".ds-filebeat-8.17.0-2026.12.01-000001",
                ".monitoring-logstash-7-2026.12.17",
                ".monitoring-es-7-mb-2026.12.17",
                "logstash-2026.12.17",
                ".kibana_8.19.2_001",
            ],
        }
    )
    assert names["beats"] == {"filebeat": ["8.17.0", "8.19.2"], "metricbeat": ["8.19.2"]}
    assert names["monitoring"] == ["es", "logstash"] and names["logstash_indices"] == 1
    assert names["kibana"] and not names["fleet"] and names["agent_streams"] == 1


def test_llms_and_models() -> None:
    inference = components.from_inference(
        [
            {
                "inference_id": ".elser-2-elasticsearch",
                "task_type": "sparse_embedding",
                "service": "elasticsearch",
                "service_settings": {"model_id": ".elser_model_2"},
            },
            {
                "inference_id": "nomic",
                "task_type": "text_embedding",
                "service": "openai",
                "service_settings": {
                    "model_id": "nomic-embed-text",
                    "url": "http://10.0.0.50:8000/v1/embeddings",
                },
            },
            {
                "inference_id": "chat",
                "task_type": "chat_completion",
                "service": "openai",
                "service_settings": {},
            },
        ]
    )
    assert [(m["id"], m["kind"], m["built_in"]) for m in inference] == [
        ("nomic", "embedding", False),
        ("chat", "llm", False),
        (".elser-2-elasticsearch", "embedding", True),
    ]
    assert inference[0]["url"] == "http://10.0.0.50:8000/v1/embeddings"
    models = components.from_models(
        [
            {"model_id": "lang_ident_model_1"},
            {
                "model_id": ".multilingual-e5-small",
                "deployment_stats": {"state": "started", "number_of_allocations": 1},
            },
        ]
    )
    assert models == [{"id": ".multilingual-e5-small", "state": "started", "allocations": 1}]


def test_servers_join_nodes_connections_and_data() -> None:
    nodes = [
        {
            "name": "es-01",
            "host": "10.0.0.11",
            "ip": "10.0.0.21",
            "version": "8.19.2",
            "roles": ["data_hot", "master"],
            "os": "Red Hat Enterprise Linux 9.4 (Plow)",
            "left_at": None,
        }
    ]
    found = {
        "connections": components.connections(HTTP),
        "activity": {"servers": components.from_activity(ACTIVITY)},
    }
    rows = components.servers(nodes, found)
    by = {(r["name"], r["ip"]): r for r in rows}
    node = by[("es-01", "10.0.0.21")]
    # The Beat connecting from the node's address and the Metricbeat data with its name (any case) are on it.
    assert [(c["kind"], c["how"]) for c in node["components"]] == [
        ("beats", "connects"),
        ("metricbeat", "sends data"),
    ]
    assert node["node"]["version"] == "8.19.2" and node["os"].startswith("Red Hat")
    logstash = by[(None, "10.0.0.30")]
    assert logstash["node"] is None and logstash["components"][0]["detail"] == "es-01, es-02"
    web = by[("web-01.corp.local", None)]
    assert web["os"] == "Red Hat Enterprise Linux 9.4 (Plow)"
    assert [(c["kind"], c["version"]) for c in web["components"]] == [
        ("filebeat", "8.19.2"),
        ("metricbeat", "8.19.2"),
    ]
    assert (None, "10.0.0.9") not in by  # a script is not a component
