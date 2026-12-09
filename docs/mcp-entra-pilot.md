# Pilote MCP avec Microsoft Entra ID

Le premier jalon de la v0.3 vérifie que l’identité managée du projet Foundry peut appeler les quatre outils Contoso sur un serveur MCP natif APIM. La [recette v0.2](mcp-pilot.md) fournit le bilan OpenAPI de référence et le déploiement temporaire APIM Developer.

Le serveur `/enterprise-mcp-entra/mcp` valide le tenant, l’audience du jeton et l’ID client de l’identité managée du projet. Il retire le jeton avant l’appel à l’API REST. La passerelle utilise toujours la souscription REST interne, puis la politique REST injecte le secret attendu par Container Apps. [Authentification MCP dans Foundry](https://learn.microsoft.com/azure/foundry/agents/how-to/mcp-authentication) et [protection MCP dans APIM](https://learn.microsoft.com/azure/api-management/secure-mcp-servers).

## Préparer l’identité du pilote

Dans le tenant du lab, préparer une inscription d’application dédiée à l’API MCP et déclarer l’URI d’application `api://<ID-client-de-l-API>`. L’ID client de cette inscription identifie l’audience. L’ID client du principal de service de l’identité managée du projet identifie l’appelant. APIM accepte l’audience URI des jetons v1 ou le GUID de la même API pour les jetons v2. [Validation de l’audience et des revendications Entra](https://learn.microsoft.com/entra/identity-platform/claims-validation).

Activer l’identité managée sur le projet Foundry et appliquer les autorisations requises par la politique du tenant pour cette API de test. Utiliser l’ID d’objet du principal du projet pour retrouver son **ID client** dans Entra.

```bash
export FOUNDRY_PROJECT_ID='<identifiant ARM du projet Foundry du lab>'
export FOUNDRY_PROJECT_ENDPOINT='<endpoint HTTPS du même projet>'
MCP_APP_ID='<ID client de l’application MCP>'
SUBSCRIPTION_ID=$(az account show --query id -o tsv)
TENANT_ID=$(az account show --query tenantId -o tsv)
PROJECT_PRINCIPAL_ID=$(az resource show \
  --ids "$FOUNDRY_PROJECT_ID" --api-version 2025-10-01-preview \
  --query identity.principalId -o tsv)
FOUNDRY_CLIENT_ID=$(az ad sp show --id "$PROJECT_PRINCIPAL_ID" --query appId -o tsv)
```

Le compte de recette doit pouvoir lire le principal de service, configurer la passerelle et créer puis supprimer des agents et des connexions de projet temporaires.

## Configurer le serveur MCP Entra

Simuler puis créer la passerelle Developer dédiée en suivant la [procédure Bicep v0.2](mcp-pilot.md#simuler-et-créer-linstance-developer). Sur les deux commandes, ajouter `pilotResourceGroupName="$PILOT_GROUP"` à `--parameters`. Choisir un suffixe différent pour rejouer la recette si Azure conserve encore le nom issu du groupe précédent. [Rétention des instances APIM supprimées](https://learn.microsoft.com/azure/api-management/soft-delete).

```bash
PILOT_GROUP="rg-eag-mcp-pilot-entra-$(date -u +%Y%m%d%H%M)"
```

Le nom APIM renvoyé par Bicep dépend du groupe. Le conserver dans `PILOT_APIM` et passer le même `PILOT_GROUP` à la configuration et aux tests.

```bash
SOURCE_APIM='<instance APIM OpenAPI du lab>'
python3 scripts/configure_mcp_pilot.py \
  --subscription "$SUBSCRIPTION_ID" \
  --pilot-apim "$PILOT_APIM" \
  --pilot-group "$PILOT_GROUP" \
  --source-apim "$SOURCE_APIM" \
  --entra "$TENANT_ID" "$MCP_APP_ID" "$FOUNDRY_CLIENT_ID"
```

Vérifier que le déploiement renvoie `Succeeded`. Le modèle crée un serveur MCP à l’adresse `https://<PILOT_APIM>.azure-api.net/enterprise-mcp-entra/mcp`. Les quatre outils sont attachés après installation de la politique Entra et de la politique REST.

## Rejouer Contoso de bout en bout

```bash
python3 tests/mcp_e2e.py --pilot-apim "$PILOT_APIM" \
  --pilot-group "$PILOT_GROUP" \
  --entra-app-id "$MCP_APP_ID" --gateway-only

python3 tests/mcp_e2e.py --pilot-apim "$PILOT_APIM" \
  --pilot-group "$PILOT_GROUP" \
  --entra-app-id "$MCP_APP_ID"
```

| Scénario | Critère attendu |
|---|---|
| `apim-mcp-entra-auth` | `initialize` renvoie `401` sans jeton et avec un jeton invalide. |
| `foundry-openapi-contoso` | L’agent de référence retrouve le bilan et les quatre appels attendus. |
| `foundry-mcp-entra-contoso` | Un agent temporaire utilise une connexion `ProjectManagedIdentity` pour retrouver le même bilan par MCP. La connexion et l’agent temporaires sont supprimés et leur absence est vérifiée. |

Le bilan de référence contient **1 240 000 EUR de chiffre d’affaires pour 2026**, **4 commandes dont 3 en retard** et **86 500 EUR d’impayés**. Une réussite renvoie trois scénarios conformes et un code de sortie `0`.

Le script Entra utilise une connexion Foundry `RemoteTool` dont l’audience est `api://<ID-client-de-l-API>`. Il vérifie la suppression des objets de test via l’API Foundry et Azure Resource Manager. À la fin de la recette, appliquer le [nettoyage du groupe Azure temporaire](mcp-pilot.md#supprimer-linstance-du-pilote) avec `"$PILOT_GROUP"` comme groupe cible et vérifier sa disparition. Supprimer l’inscription Entra créée pour cette exécution et vérifier son absence ainsi que celle de son principal de service.

## État de validation

La recette Azure du **9 décembre 2026** a réussi les **3 scénarios sur 3** sur la révision [`e74ebd4`](https://github.com/hubertmichel/enterprise-agent-gateway/commit/e74ebd489681a53b894db3f100c63a26e037abd3). L’instance APIM Developer isolée en Europe de l’Ouest a été disponible à 12 h 29 min 59 s, après 29 min 40 s de provisionnement. La recette a tourné de 12 h 30 min 40 s à 12 h 31 min 59 s, heure de Paris.

| Scénario | Résultat observé |
|---|---|
| `apim-mcp-entra-auth` | HTTP `401` pour `initialize` sans jeton et HTTP `401` avec un jeton invalide. |
| `foundry-openapi-contoso` | HTTP `200`, réponse complète, quatre outils exécutés et bilan attendu. |
| `foundry-mcp-entra-contoso` | HTTP `200`, quatre appels MCP réussis via `ProjectManagedIdentity` et même bilan Contoso. Suppression de l’agent et de la connexion confirmée par HTTP `404`. |

Les deux scénarios Foundry ont exécuté `search_customers`, `get_customer_revenue`, `get_customer_orders` et `get_unpaid_invoices`. Ils ont confirmé le chiffre d’affaires 2026 de **1 240 000 EUR**, **4 commandes dont 3 en retard** et **86 500 EUR d’impayés**.

La [CI de la révision testée](https://github.com/hubertmichel/enterprise-agent-gateway/actions/runs/48286283390) a validé les 14 tests Python, les tests HTTP locaux et la compilation Bicep. La recette Azure valide le premier jalon v0.3, l’authentification du projet Foundry auprès du serveur MCP APIM avec l’identité managée.

Azure a confirmé à **12 h 36 min 33 s**, heure de Paris, la suppression du groupe pilote, de l’inscription Entra dédiée et de son principal de service. Le groupe du lab de référence était présent lors de cette vérification.

[Relevé JSON de la recette](test-results/mcp-entra-pilot-2026-12-09.json)
