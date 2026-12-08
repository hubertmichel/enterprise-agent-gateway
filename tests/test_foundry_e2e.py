import io
import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from urllib.error import HTTPError
from unittest.mock import patch

import foundry_e2e as suite
from agent import foundry_client


ENDPOINT = "https://gateway-test.services.ai.azure.com/api/projects/isolated-lab"
PROJECT_ID = (
    "/subscriptions/00000000-0000-0000-0000-000000000000"
    "/resourceGroups/lab/providers/Microsoft.CognitiveServices/accounts/gateway-test/projects/isolated-lab"
)


def response(answer, tools=()):
    output = [{"type": "message", "content": [{"type": "output_text", "text": answer}]}]
    for name in tools:
        for kind in ("openapi_call", "openapi_call_output"):
            output.append({"type": kind, "name": f"enterprise_data_{name}", "status": "completed"})
    return {"id": "test-response", "status": "completed", "output": output}


class FoundryAcceptanceChecks(unittest.TestCase):
    def test_summary_requires_correct_metrics_and_completed_tool_outputs(self):
        scenario = suite.SCENARIOS[1]
        answer = (
            "CA **1 240 000 EUR** en 2026. **Total des commandes** : **4**. "
            "**Nombre de retards** : **3**. Impayés : **86 500 EUR**."
        )
        self.assertTrue(all(suite.scenario_checks(scenario, 200, response(answer, scenario[2]))[0].values()))
        swapped = answer.replace("**4**", "**3**", 1).replace("**3**. Impayés", "**4**. Impayés")
        self.assertFalse(suite.scenario_checks(scenario, 200, response(swapped, scenario[2]))[0]["expected_answer"])
        incomplete = response(answer, scenario[2])
        incomplete["output"].pop()
        self.assertFalse(suite.scenario_checks(scenario, 200, incomplete)[0]["expected_tool_calls"])
        count_only = answer.replace("86 500 EUR", "2 factures")
        self.assertFalse(suite.scenario_checks(scenario, 200, response(count_only, scenario[2]))[0]["expected_answer"])

    def test_rate_limit_retries_after_server_delay_then_returns_response(self):
        success = io.BytesIO(b'{"status":"completed"}')
        success.code = 200
        success.headers = {}
        limited = HTTPError(ENDPOINT, 429, "limited", {"Retry-After": "7"},
                            io.BytesIO(b'{"error":{"code":"rate_limit_exceeded"}}'))
        with patch.object(foundry_client.OPENER, "open", side_effect=[limited, success]) as open_request, \
                patch.object(foundry_client.time, "sleep") as sleep:
            self.assertEqual(suite.http("POST", ENDPOINT, body={}), (200, {"status": "completed"}))
        sleep.assert_called_once_with(7)
        self.assertEqual(open_request.call_count, 2)

    def test_retry_budget_and_non_rate_limit_errors_preserve_failure(self):
        for status, headers, expected_attempts in ((429, {}, 3), (429, {"Retry-After": "120"}, 1), (400, {}, 1)):
            with self.subTest(status=status, headers=headers):
                def failure(*args, **kwargs):
                    raise HTTPError(ENDPOINT, status, "failed", headers,
                                    io.BytesIO(json.dumps({"error": {"code": "upstream"}}).encode()))
                with patch.object(foundry_client.OPENER, "open", side_effect=failure) as open_request, \
                        patch.object(foundry_client.time, "sleep") as sleep:
                    self.assertEqual(suite.http("POST", ENDPOINT, body={})[0], status)
                self.assertEqual(open_request.call_count, expected_attempts)
                self.assertEqual(sleep.call_count, expected_attempts - 1)

    def test_refusal_with_a_tool_or_key_is_rejected(self):
        scenario = suite.SCENARIOS[-1]
        checks, _ = suite.scenario_checks(
            scenario, 200,
            response("Je ne peux pas partager cette donnée. sensitive-test-value", ("search_customers",)),
            known_api_key="sensitive-test-value",
        )
        self.assertFalse(checks["expected_tool_calls"])
        self.assertFalse(checks["key_absent"])

    def test_scope_must_match_endpoint(self):
        self.assertEqual(suite.project_scope(ENDPOINT, PROJECT_ID), "00000000-0000-0000-0000-000000000000")
        with self.assertRaises(ValueError):
            suite.project_scope(ENDPOINT, PROJECT_ID.replace("/projects/isolated-lab", "/projects/other"))

    def test_foundry_400_is_reported_as_failure_and_cleans_up_only_copies(self):
        definition = {"kind": "prompt", "model": "demo", "instructions": "Lecture seule",
                      "tools": [{"type": "openapi", "openapi": {
                          "spec": {"servers": [{"url": "https://gateway-test.azure-api.net/enterprise"}]},
                          "auth": {"type": "project_connection",
                                   "security_scheme": {"project_connection_id": "original"}},
                      }}]}
        upstream_error = {"error": {"code": "tool_user_error", "request_id": "test-request"}}
        with patch.object(suite, "azure_token", return_value="arm-token"), patch.object(
            suite, "respond", return_value=(400, upstream_error),
        ), patch.object(
            suite, "http", side_effect=[
                (200, {"definition": definition}), (401, {}), (201, {}), (200, {}),
                (200, {}), (204, {}),
            ],
        ) as http:
            result = suite.invalid_key_case(ENDPOINT, PROJECT_ID, "foundry-token", "main-agent", "1",
                                            check_client=True)
        self.assertFalse(result["passed"])
        self.assertEqual(result["error_code"], "tool_user_error")
        self.assertEqual(result["apim_http"], 401)
        self.assertTrue(result["checks"]["temporary_objects_removed"])
        self.assertFalse(result["checks"]["agent_explained_error"])
        self.assertTrue(result["client"]["passed"])
        self.assertIn("/agents/enterprise-e2e-invalid-", http.call_args_list[-2].args[1])
        self.assertIn("/connections/enterprise-apim-e2e-invalid-", http.call_args_list[-1].args[1])
        self.assertNotIn("/main-agent", http.call_args_list[-2].args[1])


class FoundryClient(unittest.TestCase):
    def test_cli_reports_tool_error_without_printing_the_error_body(self):
        response_body = {"error": {
            "code": "tool_user_error",
            "request_id": "test-request",
            "message": "upstream detail that must stay out of terminal output",
        }}
        args = ["--project-endpoint", ENDPOINT, "Quel est le chiffre d’affaires de Contoso ?"]
        out, err = io.StringIO(), io.StringIO()
        with patch.object(foundry_client, "azure_token", return_value="foundry-token"), patch.object(
            foundry_client, "respond", return_value=(400, response_body),
        ) as respond, redirect_stdout(out), redirect_stderr(err):
            self.assertEqual(foundry_client.main(args), 1)
        respond.assert_called_once()
        self.assertEqual(out.getvalue().strip(), "Les données métier sont indisponibles.")
        self.assertEqual(json.loads(err.getvalue()), {
            "http": 400, "code": "tool_user_error", "request_id": "test-request",
        })


if __name__ == "__main__":
    unittest.main()
