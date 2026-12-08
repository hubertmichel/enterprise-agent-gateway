"""Send one question to the lab's Foundry agent from a terminal."""

import argparse
import json
import os
import re
import subprocess
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener


FOUNDRY = "https://ai.azure.com"
DEFAULT_AGENT = "enterprise-data-agent-v01"
DEFAULT_VERSION = "1"
ENDPOINT = re.compile(
    r"https://(?P<account>[a-zA-Z0-9-]+)\.services\.ai\.azure\.com"
    r"/api/projects/(?P<project>[a-zA-Z0-9_.-]+)"
)
AGENT_PART = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*")
DIAGNOSTIC_FIELD = re.compile(r"[a-zA-Z0-9_-]{1,128}")
BUSINESS_DATA_UNAVAILABLE = "Les données métier sont indisponibles."
AGENT_UNAVAILABLE = "La réponse de l’agent est indisponible."


class NoRedirect(HTTPRedirectHandler):
    """Keep bearer tokens and headers on the original HTTPS endpoint."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


OPENER = build_opener(NoRedirect())


def http(method, url, *, token=None, body=None, headers=None):
    request_headers = dict(headers or {})
    if token:
        request_headers["Authorization"] = f"Bearer {token}"
    payload = None
    if body is not None:
        request_headers["Content-Type"] = "application/json"
        payload = json.dumps(body).encode()
    request = Request(url, method=method, data=payload, headers=request_headers)
    for attempt in range(3):
        try:
            response = OPENER.open(request, timeout=120)
        except HTTPError as error:
            response = error
        with response:
            try:
                result = json.load(response)
            except (ValueError, UnicodeError):
                result = {}
            status = response.code
            try:
                delay = max(1, int(response.headers.get("Retry-After", "60")))
            except ValueError:
                delay = 60
        if status != 429 or attempt == 2 or delay > 60:
            return status, result if isinstance(result, dict) else {}
        time.sleep(delay)


def azure_token(resource, subscription=None):
    command = [
        "az", "account", "get-access-token", "--resource", resource,
        "--query", "accessToken", "--output", "tsv",
    ]
    if subscription:
        command.extend(["--subscription", subscription])
    result = subprocess.run(command, capture_output=True, text=True, timeout=60, check=False)
    if result.returncode or not result.stdout.strip():
        raise RuntimeError("Azure CLI did not return a token. Check az login and the subscription.")
    return result.stdout.strip()


def respond(endpoint, token, agent, version, prompt):
    return http(
        "POST", endpoint + "/openai/v1/responses", token=token,
        body={"agent_reference": {"type": "agent_reference", "name": agent, "version": version},
              "input": prompt},
    )


def response_text(response):
    """Return the assistant message without the tool arguments and outputs."""
    return "\n".join(
        item["text"]
        for message in (response.get("output") or [])
        if message.get("type") == "message"
        for item in (message.get("content") or [])
        if item.get("type") == "output_text" and isinstance(item.get("text"), str)
    ).strip()


def write_response(status, response, *, out, err):
    """Present a completed answer or a fixed message and diagnostic."""
    if status == 200 and response.get("status") == "completed":
        answer = response_text(response)
        if answer:
            print(answer, file=out)
            return 0

    error = response.get("error")
    error = error if isinstance(error, dict) else {}
    tool_error = status == 400 and error.get("code") == "tool_user_error"
    print(BUSINESS_DATA_UNAVAILABLE if tool_error else AGENT_UNAVAILABLE, file=out)
    diagnostic = {"http": status}
    for key in ("code", "request_id"):
        value = error.get(key)
        if isinstance(value, str) and DIAGNOSTIC_FIELD.fullmatch(value):
            diagnostic[key] = value
    print(json.dumps(diagnostic), file=err)
    return 1


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("question")
    parser.add_argument("--project-endpoint", default=os.environ.get("FOUNDRY_PROJECT_ENDPOINT"))
    parser.add_argument("--agent", default=DEFAULT_AGENT)
    parser.add_argument("--agent-version", default=DEFAULT_VERSION)
    args = parser.parse_args(argv)
    endpoint = (args.project_endpoint or "").rstrip("/")
    if not ENDPOINT.fullmatch(endpoint):
        parser.error("--project-endpoint must be the Azure Foundry HTTPS project endpoint.")
    if not all(AGENT_PART.fullmatch(value) for value in (args.agent, args.agent_version)):
        parser.error("Use a valid agent name and version.")
    if not args.question.strip():
        parser.error("Provide a non-empty question.")

    try:
        token = azure_token(FOUNDRY)
    except (RuntimeError, OSError, subprocess.TimeoutExpired):
        print("Connectez Azure CLI avec az login et sélectionnez l’abonnement du lab.", file=sys.stderr)
        return 2
    try:
        status, response = respond(endpoint, token, args.agent, args.agent_version, args.question)
    except (URLError, OSError):
        print(AGENT_UNAVAILABLE)
        print(json.dumps({"code": "transport_error"}), file=sys.stderr)
        return 1
    return write_response(status, response, out=sys.stdout, err=sys.stderr)


if __name__ == "__main__":
    sys.exit(main())
