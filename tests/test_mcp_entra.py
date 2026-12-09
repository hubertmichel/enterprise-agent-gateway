import io
import json
import unittest
import xml.etree.ElementTree as ET
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

import mcp_e2e as suite
from test_foundry_e2e import ENDPOINT, PROJECT_ID, response


ROOT = Path(__file__).resolve().parents[1]
PILOT_APIM = "eag-mcp-abcdefghijklm"
MCP_URL = f"https://{PILOT_APIM}.azure-api.net/enterprise-mcp-entra/mcp"
APP_ID = "00000000-0000-0000-0000-000000000001"


class EntraMcpAcceptanceChecks(unittest.TestCase):
    def test_policy_validates_entra_identity_before_injecting_the_rest_key(self):
        inbound = ET.parse(ROOT / "infra/mcp-pilot/mcp-entra-policy.xml").getroot().find("inbound")
        validator = inbound.find("validate-azure-ad-token")
        self.assertEqual(validator.get("tenant-id"), "{{enterprise-mcp-entra-tenant}}")
        self.assertEqual(validator.get("failed-validation-httpcode"), "401")
        self.assertEqual(validator.findtext("client-application-ids/application-id"),
                         "{{enterprise-mcp-entra-client}}")
        self.assertEqual([node.text for node in validator.findall("audiences/audience")],
                         ["{{enterprise-mcp-entra-app}}", "api://{{enterprise-mcp-entra-app}}"])
        auth = inbound.find("set-header[@name='Authorization']")
        self.assertEqual(auth.get("exists-action"), "delete")
        rest_key = inbound.find(f"set-header[@name='{suite.KEY_HEADER}']")
        self.assertEqual(rest_key.findtext("value"), "{{enterprise-mcp-rest-key}}")
        self.assertLess(list(inbound).index(validator), list(inbound).index(auth))
        self.assertLess(list(inbound).index(auth), list(inbound).index(rest_key))

    def test_gateway_requires_a_401_for_each_negative_probe(self):
        for invalid_status, expected in ((401, True), (200, False)):
            with self.subTest(invalid_status=invalid_status), patch.object(
                suite, "mcp_request", side_effect=[(401, {}, None), (invalid_status, {}, None)],
            ) as request:
                result = suite.probe_entra_gateway(MCP_URL)
                self.assertEqual(result["passed"], expected)
                self.assertEqual(result["missing_token_http"], 401)
                self.assertEqual(result["invalid_token_http"], invalid_status)
                self.assertEqual(request.call_args_list[0].args[1], {})
                self.assertEqual(set(request.call_args_list[1].args[1]), {"Authorization"})

    def test_gateway_only_defaults_to_the_v02_subscription(self):
        args = [
            "mcp_e2e.py", "--pilot-apim", PILOT_APIM, "--project-id", PROJECT_ID,
            "--project-endpoint", ENDPOINT, "--gateway-only",
        ]
        with patch("sys.argv", args), redirect_stdout(io.StringIO()), patch.object(
            suite, "azure_token", return_value="arm-token",
        ), patch.object(
            suite, "http", side_effect=[
                (200, {"sku": {"name": "Developer"}, "tags": {"purpose": "mcp-pilot"}}),
                (200, {"primaryKey": "v02-test-key"}),
            ],
        ) as http, patch.object(suite, "probe_gateway", return_value={"passed": True}) as probe:
            self.assertEqual(suite.main(), 0)
        self.assertIn("/subscriptions/enterprise-mcp-pilot/listSecrets", http.call_args.args[1])
        self.assertIn("/resourceGroups/rg-eag-mcp-pilot/", http.call_args_list[0].args[1])
        probe.assert_called_once_with(f"https://{PILOT_APIM}.azure-api.net/enterprise-mcp/mcp", "v02-test-key")

    def test_entra_recipe_uses_project_identity_and_removes_temporary_objects(self):
        args = [
            "mcp_e2e.py", "--pilot-apim", PILOT_APIM, "--pilot-group", "rg-eag-mcp-pilot-entra",
            "--project-id", PROJECT_ID,
            "--project-endpoint", ENDPOINT, "--entra-app-id", APP_ID,
        ]
        answer = "1 240 000 EUR en 2026. 4 commandes dont 3 en retard. 86 500 EUR impayés."
        openapi = response(answer, suite.EXPECTED_TOOLS)
        mcp = response(answer)
        mcp["output"].extend({
            "type": "mcp_call", "name": tool, "status": "completed", "output": "Contoso",
        } for tool in suite.EXPECTED_TOOLS)
        out = io.StringIO()
        with patch("sys.argv", args), redirect_stdout(out), patch.object(
            suite, "azure_token", side_effect=["arm-token", "foundry-token"],
        ), patch.object(
            suite, "mcp_request", side_effect=[(401, {}, None), (401, {}, None)],
        ), patch.object(
            suite, "respond", side_effect=[(200, openapi), (200, mcp)],
        ), patch.object(
            suite, "http", side_effect=[
                (200, {"sku": {"name": "Developer"}, "tags": {"purpose": "mcp-pilot"}}),
                (200, {"definition": {"model": "demo", "instructions": "Lecture seule avec les outils OpenAPI"}}),
                (201, {}), (201, {}),
                (200, {}), (404, {}), (200, {}), (404, {}),
            ],
        ) as http:
            self.assertEqual(suite.main(), 0)
        calls = http.call_args_list
        self.assertIn("/resourceGroups/rg-eag-mcp-pilot-entra/", calls[0].args[1])
        connection = calls[2]
        self.assertTrue(connection.args[1].endswith(suite.ENTRA_CONNECTION_QUERY))
        self.assertEqual(connection.kwargs["body"]["properties"], {
            "category": "RemoteTool", "authType": "ProjectManagedIdentity", "target": MCP_URL,
            "isSharedToAll": False, "audience": f"api://{APP_ID}",
            "metadata": {"type": "generic_mcp", "audience": f"api://{APP_ID}"},
        })
        self.assertFalse(any("listSecrets" in item.args[1] for item in calls))
        self.assertEqual(calls[-2].args, ("DELETE", connection.args[1]))
        self.assertIn("/agents/eag-mcp-pilot-agent-", calls[-4].args[1])
        receipts = [json.loads(line) for line in out.getvalue().splitlines()]
        self.assertEqual(receipts[2]["scenario"], "foundry-mcp-entra-contoso")
        self.assertTrue(receipts[2]["checks"]["temporary_objects_removed"])
        self.assertEqual(receipts[-1], {"passed": 3, "total": 3})


if __name__ == "__main__":
    unittest.main()
