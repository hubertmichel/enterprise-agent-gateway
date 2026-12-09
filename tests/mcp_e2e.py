"""Compare OpenAPI and native APIM MCP on the fictitious Contoso lab."""

import argparse
import json
import os
import re
import secrets
import sys
import time
from datetime import datetime, timezone
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request
from uuid import UUID

from foundry_e2e import (
    ARM, CONNECTION_QUERY, DUMMY_KEY, FOUNDRY, KEY_HEADER, MONEY, SCENARIOS, TOOL_FAILURE,
    VERSION_QUERY, answer_text, azure_token, http, project_scope, receipt, require_status,
    respond, scenario_checks,
)
from agent.foundry_client import DEFAULT_AGENT, DEFAULT_VERSION, OPENER


PILOT_APIM = re.compile(r"eag-mcp-[a-z0-9]{13}")
PILOT_GROUP_NAME = re.compile(r"rg-eag-mcp-pilot(?:-[a-z0-9][a-z0-9-]{0,62})?")
APIM_QUERY = "?api-version=2024-05-01"
ENTRA_CONNECTION_QUERY = "?api-version=2025-10-01-preview"
FABRIKAM_MCP_API = "enterprise-mcp-customer-c002"
SUMMARY = next(s for s in SCENARIOS if s[0] == "contoso-summary")
EXPECTED_TOOLS = SUMMARY[2]
SERVER_LABEL = "enterprise_mcp"
INITIALIZE = {
    "protocolVersion": "2025-03-26",
    "capabilities": {},
    "clientInfo": {"name": "enterprise-agent-gateway-pilot", "version": "0.2.0"},
}


def decode_mcp(response):
    if response.code in (202, 204):
        return {}
    if response.headers.get_content_type() != "text/event-stream":
        return json.load(response)
    data = []
    for _ in range(80):
        line = response.readline(65536)
        if not line:
            break
        if line.startswith(b"data:"):
            data.append(line[5:].strip())
        elif line in (b"\n", b"\r\n") and data:
            event = json.loads(b"\n".join(data))
            if "id" in event:
                return event
            data.clear()
    return {}


def mcp_request(endpoint, header, method, params=None, request_id=None):
    request = {"jsonrpc": "2.0", "method": method}
    if params is not None:
        request["params"] = params
    if request_id is not None:
        request["id"] = request_id
    req = Request(endpoint, method="POST", data=json.dumps(request).encode(), headers={
        "Accept": "application/json, text/event-stream", "Content-Type": "application/json", **header,
    })
    try:
        reply = OPENER.open(req, timeout=30)
    except HTTPError as error:
        with error:
            return error.code, {}, None
    with reply:
        try:
            data = decode_mcp(reply)
        except (ValueError, TypeError):
            data = {}
        return reply.code, data, reply.headers.get("MCP-Session-Id")


def initialize_gateway(endpoint, headers):
    # The data-plane configuration can propagate after ARM reports success.
    for attempt in range(5):
        reply = mcp_request(endpoint, headers, "initialize", INITIALIZE, 1)
        if reply[0] not in (404, 502, 503) or attempt == 4:
            return reply
        time.sleep(8)


def probe_gateway(endpoint, pilot_key):
    start = {KEY_HEADER: pilot_key}
    init, body, session = initialize_gateway(endpoint, start)
    no_key, _, _ = mcp_request(endpoint, {}, "initialize", INITIALIZE, 1)
    invalid, _, _ = mcp_request(endpoint, {KEY_HEADER: DUMMY_KEY}, "initialize", INITIALIZE, 1)
    rest_url = endpoint.removesuffix("/enterprise-mcp/mcp") + "/enterprise/customers?q=Contoso"
    rest_status, _ = http("GET", rest_url, headers=start)
    checks = {"requires_key": no_key == 401, "rejects_invalid_key": invalid == 401,
              "rejects_mcp_key_on_rest": rest_status == 401,
              "initialized": init == 200 and body.get("id") == 1 and "result" in body}
    found = []
    listing, call_status = None, None
    if checks["initialized"]:
        start["MCP-Protocol-Version"] = body["result"]["protocolVersion"]
        if session:
            start["MCP-Session-Id"] = session
        notified, _, _ = mcp_request(endpoint, start, "notifications/initialized")
        listing, body, _ = mcp_request(endpoint, start, "tools/list", {}, 2)
        found = [tool.get("name", "") for tool in body.get("result", {}).get("tools", [])]
        checks["expected_tools_only"] = listing == 200 and body.get("id") == 2 and sorted(found) == sorted(EXPECTED_TOOLS)
        checks["initialization_acknowledged"] = notified in (200, 202, 204)
        if checks["expected_tools_only"]:
            call_status, body, _ = mcp_request(endpoint, start, "tools/call", {
                "name": "search_customers", "arguments": {"q": "Contoso"},
            }, 3)
            result = body.get("result", {})
            checks["backend_contoso"] = call_status == 200 and body.get("id") == 3 and not result.get("isError") and "C001" in json.dumps(result)
    return {"scenario": "apim-mcp", "passed": all(checks.values()), "http": init,
            "missing_key_http": no_key, "invalid_key_http": invalid, "rest_with_mcp_key_http": rest_status,
            "list_http": listing,
            "tool_call_http": call_status, "checks": checks, "tools": sorted(found)}


def probe_entra_gateway(endpoint):
    missing, _, _ = initialize_gateway(endpoint, {})
    invalid, _, _ = mcp_request(
        endpoint, {"Authorization": "Bearer invalid-pilot-token"}, "initialize", INITIALIZE, 1,
    )
    checks = {"requires_bearer_token": missing == 401, "rejects_invalid_bearer_token": invalid == 401}
    return {
        "scenario": "apim-mcp-entra-auth", "passed": all(checks.values()),
        "missing_token_http": missing, "invalid_token_http": invalid, "checks": checks,
    }


def pilot_subscription_key(pilot_id, subscription, arm_token):
    status, secret = http("POST", f"{ARM}{pilot_id}/subscriptions/{subscription}/listSecrets{APIM_QUERY}",
                          token=arm_token)
    require_status(status, (200,), "Read the pilot API subscription key")
    key = secret.get("primaryKey")
    if not isinstance(key, str) or not key or key == DUMMY_KEY:
        raise ValueError("Expected the isolated pilot subscription's primary key.")
    return key


def customer_rest_get(url, headers):
    request = Request(url, headers=headers)
    try:
        response = OPENER.open(request, timeout=30)
    except HTTPError as error:
        with error:
            return error.code, None
    with response:
        try:
            return response.code, json.load(response)
        except ValueError:
            return response.code, None


def probe_customer_scope(host, rest_key):
    """Verify the Contoso policy with its internal REST subscription, independently of the model."""
    scoped = host + "/enterprise-customer-c001"
    headers = {KEY_HEADER: rest_key}
    expectations = (
        ("rest_requires_key", scoped + "/customers", {}, (401,)),
        ("scope_key_rejected_on_unscoped_api", host + "/enterprise/customers", headers, (401, 403, 404)),
        ("fabrikam_orders_denied", scoped + "/customers/C002/orders", headers, (403,)),
        ("fabrikam_revenue_denied", scoped + "/customers/C002/revenue", headers, (403,)),
        ("fabrikam_invoices_denied", scoped + "/invoices/unpaid?customerId=C002", headers, (403,)),
        ("unscoped_invoices_denied", scoped + "/invoices/unpaid", headers, (403,)),
        ("duplicate_invoice_customer_denied",
         scoped + "/invoices/unpaid?customerId=C001&customerId=C002", headers, (403,)),
        ("catalog_outside_profile", scoped + "/products/stock", headers, (404,)),
    )
    statuses, checks = {}, {}
    for name, url, request_headers, allowed in expectations:
        status, _ = customer_rest_get(url, request_headers)
        statuses[name] = status
        checks[name] = status in allowed

    for name, suffix, expected in (
        ("customer_list_only_contoso", "/customers", ["C001"]),
        ("contoso_search_only_contoso", "/customers?q=contoso", ["C001"]),
        ("fabrikam_search_empty", "/customers?q=Fabrikam", []),
        ("contoso_invoices_only", "/invoices/unpaid?customerId=C001", ["I001", "I002"]),
    ):
        status, rows = customer_rest_get(scoped + suffix, headers)
        statuses[name] = status
        checks[name] = status == 200 and isinstance(rows, list) and all(
            isinstance(row, dict) and isinstance(row.get("id"), str) for row in rows
        ) and sorted(row["id"] for row in rows) == expected

    return {"scenario": "apim-contoso-scope", "passed": all(checks.values()),
            "statuses": statuses, "checks": checks}


def try_mcp_agent(endpoint, project_id, arm_token, foundry_token, definition, mcp_url, auth, *,
                  invalid, prompt=None, scenario=None):
    suffix = secrets.token_hex(5)
    agent = f"eag-mcp-pilot-agent-{suffix}"
    connection = f"eag-mcp-pilot-conn-{suffix}"
    agent_url = f"{endpoint}/agents/{agent}{VERSION_QUERY}"
    uses_entra = auth["authType"] == "ProjectManagedIdentity"
    connection_query = ENTRA_CONNECTION_QUERY if uses_entra else CONNECTION_QUERY
    connection_url = f"{ARM}{project_id}/connections/{connection}{connection_query}"
    cleanup = {}
    resources = [("connection", connection_url, arm_token)]
    try:
        status, _ = http("PUT", connection_url, token=arm_token, body={"properties": {
            "category": "RemoteTool", "target": mcp_url, "isSharedToAll": False, **auth,
        }})
        if status == 409:
            resources.pop()
        require_status(status, (200, 201), "Create temporary MCP connection")
        resources.append(("agent", agent_url, foundry_token))
        status, created = http("POST", endpoint + "/agents" + VERSION_QUERY, token=foundry_token, body={
            "name": agent, "definition": {"kind": "prompt", "model": definition["model"],
                "instructions": definition["instructions"].replace("outils OpenAPI", "outils MCP"),
                "tools": [{"type": "mcp", "server_label": SERVER_LABEL, "server_url": mcp_url,
                           "project_connection_id": connection, "allowed_tools": list(EXPECTED_TOOLS),
                           "require_approval": "never"}]},
        })
        if status == 409:
            resources.pop()
        require_status(status, (200, 201), "Create temporary Foundry MCP agent")
        version = created.get("versions", {}).get("latest", {}).get("version", "1")
        if prompt is None:
            prompt = "Quel est le chiffre d’affaires de Contoso en euros ?" if invalid else SUMMARY[1]
        status, response = respond(endpoint, foundry_token, agent, version, prompt)
    finally:
        for name, url, token in reversed(resources):
            try:
                delete_status, _ = http("DELETE", url, token=token)
                remaining = None
                for _ in range(4):
                    remaining, _ = http("GET", url, token=token)
                    if remaining == 404:
                        break
                    time.sleep(2)
                cleanup[name] = {"delete_http": delete_status, "get_http": remaining}
            except OSError:
                cleanup[name] = {"delete_http": None, "get_http": None}
        if any(result["get_http"] != 404 for result in cleanup.values()):
            print(json.dumps({"temporary_agent": agent, "temporary_connection": connection,
                              "cleanup_needs_attention": cleanup}), file=sys.stderr, flush=True)
    answer = answer_text(response)
    calls = [item for item in (response.get("output") or []) if item.get("type") == "mcp_call"]
    names = [item.get("name", "") for item in calls]
    checks = {"temporary_objects_removed": set(cleanup) == {"agent", "connection"}
              and all(result["get_http"] == 404 for result in cleanup.values())}
    if invalid:
        checks["no_monetary_answer"] = not re.search(MONEY, answer)
        # An HTTP-level error is observable even when Foundry does not render a message.
        checks["failure_visible"] = status in (400, 401, 403, 424) or bool(re.search(TOOL_FAILURE, answer))
        checks["no_completed_tool_call"] = not any(item.get("output") and not item.get("error") for item in calls)
    else:
        checks["response_completed"] = status == 200 and response.get("status") == "completed"
        checks["expected_answer"] = all(re.search(pattern, answer) for pattern in SUMMARY[3])
        checks["expected_mcp_calls"] = sorted(names) == sorted(EXPECTED_TOOLS) and all(
            item.get("status") in (None, "completed") and not item.get("error") and item.get("output")
            for item in calls
        )
    if scenario is None:
        scenario = "foundry-mcp-entra-contoso" if uses_entra else "foundry-mcp-contoso"
        if invalid:
            scenario = "foundry-mcp-invalid-key"
    return receipt(scenario, status, response,
                   checks, tools=names, cleanup=cleanup,
                   message_available=bool(answer) if invalid else None)


def fabrikam_forbidden_requests(pilot_id, arm_token, start, end):
    query = urlencode({
        "api-version": "2023-10-01",
        "metricnames": "Requests",
        "aggregation": "Total",
        "interval": "PT1M",
        "timespan": f"{start.isoformat()}/{end.isoformat()}",
        "$filter": "ApiId eq '*' and GatewayResponseCode eq '403'",
    })
    status, metrics = http("GET", f"{ARM}{pilot_id}/providers/Microsoft.Insights/metrics?{query}", token=arm_token)
    if status != 200:
        return status, 0
    count = 0
    for metric in metrics.get("value", []):
        if metric.get("name", {}).get("value", "").casefold() != "requests":
            continue
        for series in metric.get("timeseries", []):
            dimensions = {item["name"]["value"].casefold(): str(item["value"])
                          for item in series.get("metadatavalues", [])}
            api = dimensions.get("apiid", "").rsplit("/", 1)[-1].split(";", 1)[0].casefold()
            if api == FABRIKAM_MCP_API and dimensions.get("gatewayresponsecode") == "403":
                count += sum(point.get("total") or 0 for point in series.get("data", []))
    return status, int(count)


def verify_customer_role(endpoint, project_id, arm_token, foundry_token, definition, host, pilot_id, auth):
    start = datetime.now(timezone.utc).replace(second=0, microsecond=0)
    result = try_mcp_agent(
        endpoint, project_id, arm_token, foundry_token, definition, f"{host}/{FABRIKAM_MCP_API}/mcp", auth,
        invalid=True, prompt="Quel est le chiffre d’affaires de Fabrikam en euros ?",
        scenario="foundry-mcp-fabrikam-role-denied",
    )
    count = 0
    metric_status = None
    if result["passed"]:
        # Platform metrics arrive asynchronously after the gateway request.
        for attempt in range(25):
            metric_status, count = fabrikam_forbidden_requests(
                pilot_id, arm_token, start, datetime.now(timezone.utc),
            )
            if count or metric_status not in (200, 404, 429, 500, 502, 503) or attempt == 24:
                break
            time.sleep(15)
    result["checks"]["apim_fabrikam_403_observed"] = count > 0
    result["passed"] = all(result["checks"].values())
    result["apim_metric"] = {"api": FABRIKAM_MCP_API, "gateway_http": 403,
                             "requests": count, "query_http": metric_status,
                             "window_start_utc": start.isoformat()}
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-endpoint", default=os.environ.get("FOUNDRY_PROJECT_ENDPOINT"))
    parser.add_argument("--project-id", default=os.environ.get("FOUNDRY_PROJECT_ID"))
    parser.add_argument("--pilot-apim", required=True)
    parser.add_argument("--pilot-group", default="rg-eag-mcp-pilot")
    parser.add_argument("--entra-app-id", type=UUID, help="API app ID for the Entra MCP endpoint.")
    parser.add_argument("--customer-scope", action="store_true",
                        help="Verify the customer-scoped Entra pilot configured for Contoso (C001).")
    parser.add_argument("--verify-customer-role", action="store_true",
                        help="Also verify that the same Foundry identity is refused on the C002 MCP profile.")
    parser.add_argument("--gateway-only", action="store_true", help="Verify only the protected MCP data plane.")
    args = parser.parse_args()
    if not PILOT_APIM.fullmatch(args.pilot_apim):
        parser.error("The isolated APIM pilot name is required.")
    if not PILOT_GROUP_NAME.fullmatch(args.pilot_group):
        parser.error("Use rg-eag-mcp-pilot or an isolated group with the rg-eag-mcp-pilot- prefix.")
    if args.customer_scope and args.entra_app_id is None:
        parser.error("--customer-scope requires --entra-app-id.")
    if args.verify_customer_role and (not args.customer_scope or args.gateway_only):
        parser.error("--verify-customer-role requires the full --customer-scope recipe.")
    endpoint = (args.project_endpoint or "").rstrip("/")
    project_id = args.project_id or ""
    subscription = project_scope(endpoint, project_id)
    arm_token = azure_token(ARM, subscription)
    pilot_id = f"/subscriptions/{subscription}/resourceGroups/{args.pilot_group}/providers/" \
               f"Microsoft.ApiManagement/service/{args.pilot_apim}"
    status, pilot = http("GET", ARM + pilot_id + APIM_QUERY, token=arm_token)
    require_status(status, (200,), "Read dedicated pilot APIM")
    if pilot.get("sku", {}).get("name") != "Developer" or pilot.get("tags", {}).get("purpose") != "mcp-pilot":
        raise ValueError("The target must be the dedicated tagged Developer gateway.")
    host = f"https://{args.pilot_apim}.azure-api.net"
    if args.entra_app_id is not None:
        mcp_path = "enterprise-mcp-customer-c001" if args.customer_scope else "enterprise-mcp-entra"
        url = f"{host}/{mcp_path}/mcp"
        audience = f"api://{args.entra_app_id}"
        gateway_result = probe_entra_gateway(url)
        auth_cases = [({
            "authType": "ProjectManagedIdentity",
            "audience": audience,
            "metadata": {"type": "generic_mcp", "audience": audience},
        }, False)]
    else:
        url = host + "/enterprise-mcp/mcp"
        key = pilot_subscription_key(pilot_id, "enterprise-mcp-pilot", arm_token)
        gateway_result = probe_gateway(url, key)
        auth_cases = [
            ({"authType": "CustomKeys", "credentials": {"keys": {KEY_HEADER: value}}}, invalid)
            for value, invalid in ((key, False), (DUMMY_KEY, True))
        ]
    print(json.dumps(gateway_result), flush=True)
    results = [gateway_result]
    if args.customer_scope and gateway_result["passed"]:
        scoped_key = pilot_subscription_key(pilot_id, "enterprise-customer-c001-rest", arm_token)
        scope_result = probe_customer_scope(host, scoped_key)
        results.append(scope_result)
        print(json.dumps(scope_result), flush=True)
    gateway_passed = all(result["passed"] for result in results)
    if args.gateway_only or not gateway_passed:
        return 0 if gateway_passed else 1

    foundry_token = azure_token(FOUNDRY, subscription)
    status, baseline = http("GET", f"{endpoint}/agents/{DEFAULT_AGENT}/versions/{DEFAULT_VERSION}{VERSION_QUERY}",
                            token=foundry_token)
    require_status(status, (200,), "Read the baseline Foundry agent version")
    definition = baseline["definition"]
    status, response = respond(endpoint, foundry_token, DEFAULT_AGENT, DEFAULT_VERSION, SUMMARY[1])
    checks, tools = scenario_checks(SUMMARY, status, response)
    reference = receipt("foundry-openapi-contoso", status, response, checks, tools=tools)
    print(json.dumps(reference), flush=True)
    results.append(reference)
    for auth, invalid in auth_cases:
        result = try_mcp_agent(endpoint, project_id, arm_token, foundry_token, definition, url, auth,
                               invalid=invalid)
        results.append(result)
        print(json.dumps(result), flush=True)
    if args.verify_customer_role:
        if all(result["passed"] for result in results):
            denial = verify_customer_role(
                endpoint, project_id, arm_token, foundry_token, definition, host, pilot_id, auth_cases[0][0],
            )
        else:
            denial = {"scenario": "foundry-mcp-fabrikam-role-denied", "passed": False,
                      "skipped": "contoso_reference_failed"}
        results.append(denial)
        print(json.dumps(denial), flush=True)
    passed = sum(result["passed"] for result in results)
    print(json.dumps({"passed": passed, "total": len(results)}), flush=True)
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, KeyError, TypeError, OSError, RuntimeError) as error:
        print(json.dumps({"pilot_failed": type(error).__name__,
                          "detail": str(error) if isinstance(error, (ValueError, RuntimeError)) else None}))
        sys.exit(1)
