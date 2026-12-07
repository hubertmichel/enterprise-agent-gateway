#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
: "${RESOURCE_GROUP:?Set RESOURCE_GROUP to a dedicated lab resource group}"
: "${PUBLISHER_EMAIL:?Set PUBLISHER_EMAIL}"
LOCATION="${LOCATION:-westeurope}"
PREFIX="${PREFIX:-eag}"
[[ "$PREFIX" =~ ^[a-z][a-z0-9]{2,15}$ ]] || { echo 'PREFIX: 3–16 lowercase letters/digits, start with a letter'; exit 1; }
for cmd in az python3; do command -v "$cmd" >/dev/null || { echo "Missing $cmd"; exit 1; }; done
az account show --query '{subscription:name,id:id}' -o table
if [[ "${CONFIRM_DEPLOY:-}" != yes ]]; then echo 'Review subscription and cost, then set CONFIRM_DEPLOY=yes'; exit 1; fi
az group create -n "$RESOURCE_GROUP" -l "$LOCATION" -o none
mkdir -p .generated
az deployment group create -g "$RESOURCE_GROUP" -n eag-base -f infra/base.bicep --parameters location="$LOCATION" prefix="$PREFIX" publisherEmail="$PUBLISHER_EMAIL" --query properties.outputs -o json > .generated/base.json
read_output() { python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))[sys.argv[2]]["value"])' "$1" "$2"; }
ACR=$(read_output .generated/base.json registryName)
ENV_NAME=$(read_output .generated/base.json environmentName)
IDENTITY=$(read_output .generated/base.json identityName)
APIM=$(read_output .generated/base.json apimName)
az acr build -r "$ACR" -t enterprise-api:0.1.0 src/Enterprise.Api
# Keep the deployment secret in a mode-0600 ignored parameter file, not in command arguments.
# Reuse it for repeat deployments; deleting the file rotates the shared secret on the next deployment.
(umask 077; python3 - "$LOCATION" "$PREFIX" "$ACR" "$ENV_NAME" "$IDENTITY" "$APIM" <<'PY'
import json,sys,secrets
from pathlib import Path
p=Path('.generated/runtime.secret.json')
secret=json.loads(p.read_text())['parameters']['backendSecret']['value'] if p.exists() else secrets.token_hex(32)
values=dict(zip(['location','prefix','registryName','environmentName','identityName','apimName'],sys.argv[1:]))
values['backendSecret']=secret
p.write_text(json.dumps({'$schema':'https://schema.management.azure.com/schemas/2019-04-01/deploymentParameters.json#','contentVersion':'1.0.0.0','parameters':{k:{'value':v} for k,v in values.items()}}))
p.chmod(0o600)
PY
)
az deployment group create -g "$RESOURCE_GROUP" -n eag-runtime -f infra/runtime.bicep --parameters @.generated/runtime.secret.json --query properties.outputs -o json > .generated/runtime.json
GATEWAY=$(read_output .generated/runtime.json gatewayUrl)
python3 scripts/render_spec.py "$GATEWAY"
printf '\nGateway: %s\nBackend: %s\nAPIM: %s\n' "$GATEWAY" "$(read_output .generated/runtime.json backendUrl)" "$APIM"
echo 'In Azure portal > API Management > Subscriptions, copy the primary key for enterprise-agent into Foundry project connection. Do not commit the key.'
