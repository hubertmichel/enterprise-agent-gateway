import io
import json
import subprocess
import unittest
import xml.etree.ElementTree as ET
from contextlib import redirect_stdout
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

import mcp_e2e as suite
from scripts import configure_mcp_pilot as deploy
from test_foundry_e2e import ENDPOINT, PROJECT_ID


ROOT = Path(__file__).resolve().parents[1]
POLICIES = ROOT / "infra" / "mcp-pilot"
PILOT_APIM = "eag-mcp-abcdefghijklm"
PILOT_GROUP = "rg-eag-mcp-pilot-customer"
HOST = f"https://{PILOT_APIM}.azure-api.net"
APP_ID = "00000000-0000-0000-0000-000000000001"


class CustomerScopeChecks(unittest.TestCase):
    def test_metrics_count_only_fabrikam_gateway_denials(self):
        def series(api, code, count):
            return {"metadatavalues": [
                {"name": {"value": "ApiId"}, "value": api},
                {"name": {"value": "GatewayResponseCode"}, "value": code},
            ], "data": [{"total": count}, {"total": None}]}

        payload = {"value": [{"name": {"value": "Requests"}, "timeseries": [
            series("enterprise-mcp-customer-c001", "403", 7),
            series("enterprise-mcp-customer-c002", "401", 3),
            series("/apis/enterprise-mcp-customer-c002;rev=1", "403", 2),
        ]}]}
        start = datetime(2026, 12, 9, 12, 0, tzinfo=timezone.utc)
        end = start.replace(minute=1)
        with patch.object(suite, "http", return_value=(200, payload)) as http:
            self.assertEqual(suite.fabrikam_forbidden_requests("/pilot", "token", start, end), (200, 2))
        self.assertIn("/pilot/providers/Microsoft.Insights/metrics?", http.call_args.args[1])
        self.assertEqual(http.call_args.kwargs["token"], "token")

    def test_role_denial_reuses_foundry_auth_and_requires_apim_403(self):
        auth = {"authType": "ProjectManagedIdentity", "audience": f"api://{APP_ID}"}
        scenario = {"passed": True, "checks": {"no_completed_tool_call": True}}
        with patch.object(suite, "try_mcp_agent", return_value=scenario) as agent, patch.object(
            suite, "fabrikam_forbidden_requests", return_value=(200, 1),
        ):
            result = suite.verify_customer_role(
                ENDPOINT, PROJECT_ID, "arm", "foundry", {}, HOST, "/pilot", auth,
            )
        self.assertTrue(result["passed"])
        self.assertEqual(result["apim_metric"]["requests"], 1)
        self.assertEqual(agent.call_args.args[-2:], (HOST + "/enterprise-mcp-customer-c002/mcp", auth))
        self.assertTrue(agent.call_args.kwargs["invalid"])
        self.assertIn("Fabrikam", agent.call_args.kwargs["prompt"])

        with patch.object(suite, "try_mcp_agent", return_value=scenario), patch.object(
            suite, "fabrikam_forbidden_requests", return_value=(403, 0),
        ):
            self.assertFalse(suite.verify_customer_role(
                ENDPOINT, PROJECT_ID, "arm", "foundry", {}, HOST, "/pilot", auth,
            )["passed"])

    def test_role_gate_precedes_forwarding_to_the_scoped_subscription(self):
        inbound = ET.parse(POLICIES / "mcp-customer-policy.xml").getroot().find("inbound")
        validator = inbound.find("validate-azure-ad-token")
        gate = inbound.find("choose")
        rest_key = inbound.find(f"set-header[@name='{suite.KEY_HEADER}']")
        self.assertEqual(validator.get("failed-validation-httpcode"), "401")
        self.assertEqual(validator.findtext("client-application-ids/application-id"),
                         "{{enterprise-customer-client}}")
        self.assertIn(validator.get("output-token-variable-name"), gate.find("when").get("condition"))
        self.assertIn('"Enterprise.Customer.{{enterprise-customer-id}}.Read"', gate.find("when").get("condition"))
        self.assertEqual(gate.find("when/return-response/set-status").get("code"), "403")
        self.assertEqual(rest_key.findtext("value"), "{{enterprise-customer-rest-key}}")
        self.assertLess(list(inbound).index(validator), list(inbound).index(gate))
        self.assertLess(list(inbound).index(gate), list(inbound).index(rest_key))

    def test_rest_policy_rewrites_only_authorized_operations_and_defaults_to_denial(self):
        policy = ET.parse(POLICIES / "customer-rest-policy.xml").getroot()
        inbound = policy.find("inbound")
        allowed = inbound.findall("choose/when")
        self.assertEqual(len(allowed), 3)
        search, customer_detail, invoices = allowed
        self.assertEqual(search.find("rewrite-uri").get("template"), "/customers/{{enterprise-customer-id}}")
        self.assertIn('path["id"] == "{{enterprise-customer-id}}"', customer_detail.get("condition"))
        self.assertIn('query["customerId"].Length == 1', invoices.get("condition"))
        self.assertEqual(invoices.findtext("set-query-parameter/value"), "{{enterprise-customer-id}}")
        for branch in allowed:
            self.assertEqual(branch.find("rewrite-uri").get("copy-unmatched-params"), "false")
        self.assertEqual(inbound.find("choose/otherwise/return-response/set-status").get("code"), "403")
        self.assertEqual(inbound.findtext("set-header[@name='X-Backend-Key']/value"),
                         "{{enterprise-customer-backend-key}}")

    def test_probe_rejects_an_out_of_scope_result_even_with_a_successful_http_response(self):
        scoped = HOST + "/enterprise-customer-c001"
        responses = {
            HOST + "/enterprise/customers": (401, None),
            scoped + "/customers": (200, [{"id": "C001"}]),
            scoped + "/customers?q=contoso": (200, [{"id": "C001"}]),
            scoped + "/customers?q=Fabrikam": (200, []),
            scoped + "/invoices/unpaid?customerId=C001": (200, [{"id": "I001"}, {"id": "I002"}]),
            scoped + "/products/stock": (404, None),
        }

        def rest_get(url, headers):
            if not headers:
                return 401, None
            return responses.get(url, (403, None))

        with patch.object(suite, "customer_rest_get", side_effect=rest_get):
            self.assertTrue(suite.probe_customer_scope(HOST, "scoped-rest-key")["passed"])
            responses[scoped + "/customers"] = (200, [{"id": "C001"}, {"id": "C002"}])
            responses[scoped + "/customers/C002/revenue"] = (200, {})
            result = suite.probe_customer_scope(HOST, "scoped-rest-key")
        self.assertFalse(result["passed"])
        self.assertFalse(result["checks"]["customer_list_only_contoso"])
        self.assertFalse(result["checks"]["fabrikam_revenue_denied"])

    def test_gateway_only_selects_the_scoped_endpoint_and_internal_subscription(self):
        args = [
            "mcp_e2e.py", "--pilot-apim", PILOT_APIM, "--pilot-group", PILOT_GROUP,
            "--project-id", PROJECT_ID, "--project-endpoint", ENDPOINT,
            "--entra-app-id", APP_ID, "--customer-scope", "--gateway-only",
        ]
        with patch("sys.argv", args), redirect_stdout(io.StringIO()), patch.object(
            suite, "azure_token", return_value="arm-token",
        ), patch.object(
            suite, "http", side_effect=[
                (200, {"sku": {"name": "Developer"}, "tags": {"purpose": "mcp-pilot"}}),
                (200, {"primaryKey": "scoped-rest-key"}),
            ],
        ) as http, patch.object(
            suite, "probe_entra_gateway", return_value={"passed": True},
        ) as probe_entra, patch.object(
            suite, "probe_customer_scope", return_value={"passed": False},
        ) as probe_customer:
            self.assertEqual(suite.main(), 1)
        self.assertIn("/subscriptions/enterprise-customer-c001-rest/listSecrets", http.call_args.args[1])
        probe_entra.assert_called_once_with(HOST + "/enterprise-mcp-customer-c001/mcp")
        probe_customer.assert_called_once_with(HOST, "scoped-rest-key")

    def test_configuration_transmits_customer_scope_with_entra_settings(self):
        args = [
            "configure_mcp_pilot.py", "--subscription", APP_ID, "--pilot-apim", PILOT_APIM,
            "--pilot-group", PILOT_GROUP, "--source-apim", "eag-reference",
            "--customer-scope", "C001",
        ]
        with patch("sys.argv", args), patch.object(deploy, "azure_token") as token:
            with patch("sys.stderr", new_callable=io.StringIO), self.assertRaises(SystemExit) as error:
                deploy.main()
            self.assertEqual(error.exception.code, 2)
            token.assert_not_called()

        def run(command, **_):
            self.assertEqual(command[command.index("--name") + 1], "eag-mcp-pilot-config-c001")
            path = Path(command[command.index("--parameters") + 1][1:])
            params = json.loads(path.read_text())["parameters"]
            self.assertEqual(params["entraIdentity"]["value"], {
                "tenantId": APP_ID, "appId": APP_ID, "projectClientId": APP_ID, "customerId": "C001",
            })
            return subprocess.CompletedProcess(command, 0, stdout="Succeeded\n", stderr="")

        with patch("sys.argv", args + ["--entra", APP_ID, APP_ID, APP_ID]), redirect_stdout(
            io.StringIO(),
        ), patch.object(deploy, "azure_token", return_value="arm-token"), patch.object(
            deploy, "http", side_effect=[
                (200, {"sku": {"name": "Developer"}, "tags": {"purpose": "mcp-pilot"}}),
                (200, {"properties": {"configuration": {"ingress": {"fqdn": "eag.env.azurecontainerapps.io"}}}}),
                (200, {"value": "a" * 32}),
            ],
        ), patch.object(deploy.subprocess, "run", side_effect=run):
            self.assertEqual(deploy.main(), 0)
