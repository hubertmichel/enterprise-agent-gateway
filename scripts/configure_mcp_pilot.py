"""Configure the isolated APIM Developer gateway using the lab's existing backend."""

import argparse
import json
from pathlib import Path
import re
import secrets
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from agent.foundry_client import azure_token, http


ARM = "https://management.azure.com"
PILOT_GROUP = "rg-eag-mcp-pilot"
PILOT_GROUP_NAME = re.compile(r"rg-eag-mcp-pilot(?:-[a-z0-9][a-z0-9-]{0,62})?")
DEPLOYMENT = "eag-mcp-pilot-config"
APIM_VERSION = "?api-version=2024-05-01"
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._()-]{0,88}")
SUBSCRIPTION = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", re.I)
GATEWAY_NAME = re.compile(r"eag-mcp-[a-z0-9]{13}")
BACKEND_HOST = re.compile(r"[a-z0-9-]+(?:\.[a-z0-9-]+)+\.azurecontainerapps\.io")
CUSTOMER_SCOPES = ("C001", "C002", "C003")


def checked_get(route, token, label):
    status, payload = http("GET", ARM + route, token=token)
    if status != 200:
        raise ValueError(f"{label}: HTTP {status}.")
    return payload


def apim_scope(subscription, group, name):
    return f"/subscriptions/{subscription}/resourceGroups/{group}/providers/Microsoft.ApiManagement/service/{name}"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--subscription", required=True)
    parser.add_argument("--pilot-apim", required=True)
    parser.add_argument("--pilot-group", default=PILOT_GROUP)
    parser.add_argument("--source-group", default="rg-enterprise-agent-lab")
    parser.add_argument("--source-apim", required=True)
    parser.add_argument("--backend-app", default="eag-api")
    parser.add_argument(
        "--entra", nargs=3, metavar=("TENANT_ID", "MCP_APP_ID", "FOUNDRY_CLIENT_ID"),
        help="Create the Entra MCP endpoint using the tenant, API app and Foundry project client IDs.",
    )
    parser.add_argument(
        "--customer-scope", choices=CUSTOMER_SCOPES,
        help="Create a separate Entra MCP endpoint restricted to this lab customer.",
    )
    args = parser.parse_args()
    if not SUBSCRIPTION.fullmatch(args.subscription) or not GATEWAY_NAME.fullmatch(args.pilot_apim):
        parser.error("The subscription and isolated pilot gateway name are required.")
    if not PILOT_GROUP_NAME.fullmatch(args.pilot_group):
        parser.error("Use rg-eag-mcp-pilot or an isolated group with the rg-eag-mcp-pilot- prefix.")
    if args.source_group.casefold() == args.pilot_group or not all(NAME.fullmatch(v) for v in (
        args.source_group, args.source_apim, args.backend_app,
    )):
        parser.error("Use the existing separate lab resource group and known resource names.")
    if args.entra and not all(SUBSCRIPTION.fullmatch(value) for value in args.entra):
        parser.error("--entra requires three GUIDs. Use the Foundry identity's client ID for FOUNDRY_CLIENT_ID.")
    if args.customer_scope and not args.entra:
        parser.error("--customer-scope requires --entra.")
    deployment = f"{DEPLOYMENT}-{args.customer_scope.lower()}" if args.customer_scope else DEPLOYMENT

    arm_token = azure_token(ARM, args.subscription)
    pilot = checked_get(apim_scope(args.subscription, args.pilot_group, args.pilot_apim) + APIM_VERSION,
                        arm_token, "Read pilot gateway")
    if pilot.get("sku", {}).get("name") != "Developer" or pilot.get("tags", {}).get("purpose") != "mcp-pilot":
        raise ValueError("The target must be the dedicated tagged Developer gateway.")
    backend = checked_get(
        f"/subscriptions/{args.subscription}/resourceGroups/{args.source_group}/providers/Microsoft.App/"
        f"containerApps/{args.backend_app}?api-version=2024-03-01", arm_token, "Read lab Container App",
    )
    host = backend["properties"]["configuration"]["ingress"]["fqdn"]
    if not BACKEND_HOST.fullmatch(host):
        raise ValueError("Expected the HTTPS hostname of the Container Apps lab backend.")
    source = apim_scope(args.subscription, args.source_group, args.source_apim)
    status, secret = http("POST", ARM + source + "/namedValues/enterprise-backend-key/listValue" + APIM_VERSION,
                          token=arm_token)
    if status != 200 or not isinstance(secret.get("value"), str) or len(secret["value"]) < 32:
        raise ValueError(f"Read lab backend named value: HTTP {status}, expected a valid secret.")
    values = {
        "backendUrl": {"value": "https://" + host},
        "backendSecret": {"value": secret["value"]},
        "restToolKey": {"value": secrets.token_hex(16)},
    }
    if args.entra:
        tenant_id, app_id, client_id = args.entra
        identity = {"tenantId": tenant_id, "appId": app_id, "projectClientId": client_id}
        if args.customer_scope:
            identity["customerId"] = args.customer_scope
        values["entraIdentity"] = {"value": identity}
    with tempfile.TemporaryDirectory(prefix="eag-mcp-parameters-") as temp_dir:
        parameters = Path(temp_dir) / "parameters.json"
        parameters.touch(mode=0o600)
        parameters.write_text(json.dumps({
            "$schema": "https://schema.management.azure.com/schemas/2019-04-01/deploymentParameters.json#",
            "contentVersion": "1.0.0.0",
            "parameters": values,
        }))
        done = subprocess.run([
            "az", "deployment", "group", "create", "--subscription", args.subscription,
            "--resource-group", args.pilot_group, "--name", deployment,
            "--template-file", str(ROOT / "infra/mcp-pilot/configure.bicep"),
            "--parameters", f"@{parameters}", "--query", "properties.provisioningState", "-o", "tsv",
        ], capture_output=True, text=True, timeout=360, check=False)
    if done.returncode or done.stdout.strip() != "Succeeded":
        print(json.dumps({"configuration": "failed", "deployment": deployment, "exit_code": done.returncode,
                          "azure_error_codes": re.findall(r"\(([A-Za-z0-9_.-]+)\)", done.stderr)[:8]}))
        return 1
    print(json.dumps({"configuration": "Succeeded", "deployment": deployment}))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, KeyError, TypeError, OSError, RuntimeError, subprocess.TimeoutExpired) as error:
        # The Azure responses and local parameter file may hold credentials.
        print(json.dumps({"configuration": "failed", "error": type(error).__name__,
                          "detail": str(error) if isinstance(error, ValueError) else None}))
        sys.exit(1)
