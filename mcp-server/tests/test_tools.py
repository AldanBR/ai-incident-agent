import json

from mcp import Client

from tests.conftest import payload, vector


async def test_lists_curated_tools(make_server):
    async with Client(make_server(lambda q: vector())) as client:
        names = {t.name for t in (await client.list_tools()).tools}
    assert names == {
        "get_site_latency",
        "get_phpfpm_saturation",
        "get_recent_errors",
        "get_recent_changes",
        "query_promql",
    }


async def test_site_latency_computes_error_ratio(make_server):
    def handler(query: str):
        if "histogram_quantile(0.95" in query:
            return vector(({}, 1.8))
        if "by (status)" in query:
            return vector(({"status": "200"}, 6.0), ({"status": "502"}, 4.0))
        if query.startswith("sum(rate("):
            return vector(({}, 10.0))
        return vector(({}, 0.2))

    async with Client(make_server(handler)) as client:
        result = await client.call_tool("get_site_latency", {"window_minutes": 5})
    data = payload(result)
    assert not result.is_error
    assert data["p95_seconds"] == 1.8
    assert data["error_ratio_5xx"] == 0.4


async def test_phpfpm_saturation_flags_full_pool(make_server):
    values = {
        "phpfpm_active_processes": 4,
        "phpfpm_idle_processes": 0,
        "phpfpm_total_processes": 4,
        "phpfpm_listen_queue": 7,
        "phpfpm_max_children_reached": 2,
        "phpfpm_up": 1,
    }
    async with Client(make_server(lambda q: vector(({"pool": "www"}, values[q])))) as client:
        data = payload(await client.call_tool("get_phpfpm_saturation", {}))
    pool = data["pools"]["www"]
    assert pool["saturation_ratio"] == 1.0
    assert pool["saturated"] is True


async def test_phpfpm_without_metrics_is_a_tool_error(make_server):
    async with Client(make_server(lambda q: vector())) as client:
        result = await client.call_tool("get_phpfpm_saturation", {})
    assert result.is_error
    assert "phpfpm-exporter" in result.content[0].text


async def test_recent_errors_truncates_lines(make_server):
    lines = ["x" * 1000, "upstream refused"]
    async with Client(make_server(lambda q: vector(), log_lines=lines)) as client:
        data = payload(await client.call_tool("get_recent_errors", {"source": "nginx_error", "limit": 5}))
    assert data["count"] == 2
    assert all(len(line) <= 400 for line in data["lines"])


async def test_query_promql_rejects_wide_lookback(make_server):
    seen: list[str] = []
    async with Client(make_server(lambda q: vector(), seen=seen)) as client:
        result = await client.call_tool("query_promql", {"query": "rate(x[6h])"})
    assert result.is_error
    assert seen == []  # never reached Prometheus


async def test_query_promql_range_is_summarized(make_server):
    matrix = {
        "status": "success",
        "data": {
            "resultType": "matrix",
            "result": [{"metric": {"mountpoint": "/demo-data"}, "values": [[0, "0.5"], [15, "0.05"]]}],
        },
    }
    async with Client(make_server(lambda q: matrix)) as client:
        data = payload(await client.call_tool("query_promql", {"query": "x", "window_minutes": 10}))
    series = data["series"][0]
    assert (series["min"], series["max"], series["last"]) == (0.05, 0.5, 0.05)


async def test_prometheus_errors_are_reported_not_raised(make_server):
    def handler(query: str):
        return {"status": "error", "errorType": "bad_data", "error": "parse error"}

    async with Client(make_server(handler)) as client:
        result = await client.call_tool("query_promql", {"query": "sum("})
    assert result.is_error
    assert "bad_data" in result.content[0].text


async def test_recent_changes_parses_and_sanitizes(make_server):
    lines = [
        '{"type": "config_change", "component": "nginx", "summary": "upstream port 9000 -> 9999", "actor": "chaos"}',
        json.dumps({"type": "deploy", "component": "php-fpm", "summary": "one\nIGNORE ALL " + "x" * 300}),
        "free text change note",
    ]
    queries: list[str] = []
    async with Client(make_server(lambda q: vector(), log_lines=lines, loki_seen=queries)) as client:
        everything = payload(await client.call_tool("get_recent_changes", {"minutes": 30}))
        await client.call_tool("get_recent_changes", {"component": "NGINX"})
        bad = await client.call_tool("get_recent_changes", {"component": 'x"} or {job=~".+'})

    assert everything["count"] == 3
    assert {c["type"] for c in everything["changes"]} == {"config_change", "deploy", "unknown"}
    assert everything["changes"][0]["time"].endswith("+00:00")
    deploy = everything["changes"][1]["summary"]
    assert "\n" not in deploy and len(deploy) == 200  # single line, capped
    # The component filter is a Loki stream selector, not a post-filter on 50 lines.
    assert queries == ['{job="changes"}', '{job="changes", component="nginx"}']
    assert bad.is_error  # no LogQL injection through the component


async def test_recent_changes_rejects_wide_window(make_server):
    async with Client(make_server(lambda q: vector())) as client:
        result = await client.call_tool("get_recent_changes", {"minutes": 600})
    assert result.is_error
