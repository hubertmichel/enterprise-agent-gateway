# Pilote MCP avec un périmètre client

Le deuxième jalon de la v0.3 applique un droit métier à l’identité managée du projet Foundry. Pour la recette, cette identité accède à **Contoso (`C001`)**. Fabrikam (`C002`) sert de cas de refus. Le périmètre dépend de la configuration de la passerelle.

## Contrôles sur le trajet des outils

| Point de contrôle | Règle |
|---|---|
| MCP `/enterprise-mcp-customer-c001/mcp` | APIM valide le tenant, l’audience et l’ID client du projet. Il vérifie ensuite le rôle applicatif `Enterprise.Customer.C001.Read` dans le jeton validé. |
| REST interne `/enterprise-customer-c001` | La souscription dédiée donne accès aux quatre opérations client. La politique exige l’identifiant autorisé pour les commandes, les revenus et les factures. |
| Recherche de clients | APIM demande uniquement la fiche du client autorisé au backend et applique le filtre de nom à cette fiche. |
| Factures impayées | APIM exige un seul `customerId` égal au client autorisé et réécrit la requête avec cette valeur. |

APIM retire le jeton à l’entrée du trajet REST et fournit la clé de la souscription interne. La politique REST injecte le secret attendu par le backend de données fictives. Les routes et la souscription utilisent le suffixe du client autorisé. Un profil pour `C002` demande son propre rôle `Enterprise.Customer.C002.Read`. [Authentification MCP dans APIM](https://learn.microsoft.com/azure/api-management/secure-mcp-servers).

## Préparer le droit Entra

Préparer la passerelle Developer isolée et l’inscription dédiée à l’API selon le [pilote Entra](mcp-entra-pilot.md#préparer-lidentité-du-pilote). Utiliser les variables `MCP_APP_ID`, `PROJECT_PRINCIPAL_ID`, `FOUNDRY_CLIENT_ID`, `TENANT_ID` et `SUBSCRIPTION_ID` de ce guide.

Dans l’inscription dédiée, déclarer un rôle d’application `Enterprise.Customer.C001.Read` avec **Applications** comme type de membre autorisé. L’attribuer au principal de service de l’identité managée du projet. L’administrateur qui effectue l’attribution doit disposer des droits Microsoft Graph correspondants. [Affectation d’un rôle applicatif à une identité d’application](https://learn.microsoft.com/entra/identity/enterprise-apps/assign-agent-identities-to-applications).

Pour une inscription dédiée créée pour cette recette, les commandes suivantes déclarent le rôle puis l’attribuent au seul principal du projet.

```bash
ROLE_ID=$(python3 -c 'import uuid; print(uuid.uuid4())')
role_file=$(mktemp)
python3 - "$ROLE_ID" > "$role_file" <<'PY'
import json
import sys

json.dump([{
    "allowedMemberTypes": ["Application"],
    "description": "Read the customer configured for the Enterprise Agent Gateway pilot.",
    "displayName": "Enterprise Contoso Read",
    "id": sys.argv[1],
    "isEnabled": True,
    "value": "Enterprise.Customer.C001.Read",
}], sys.stdout)
PY
az ad app update --id "$MCP_APP_ID" --app-roles "@$role_file"
rm -- "$role_file"

API_PRINCIPAL_ID=$(az ad sp show --id "$MCP_APP_ID" --query id -o tsv)
assignment_body=$(python3 - "$PROJECT_PRINCIPAL_ID" "$API_PRINCIPAL_ID" "$ROLE_ID" <<'PY'
import json
import sys

print(json.dumps(dict(zip(("principalId", "resourceId", "appRoleId"), sys.argv[1:]))))
PY
)
ASSIGNMENT_ID=$(az rest --method post \
  --url "https://graph.microsoft.com/v1.0/servicePrincipals/$API_PRINCIPAL_ID/appRoleAssignedTo" \
  --body "$assignment_body" --query id -o tsv)
```

## Configurer les deux profils et lancer la recette

Récupérer `PILOT_APIM` après création de la [passerelle temporaire](mcp-entra-pilot.md#configurer-le-serveur-mcp-entra). Pointer `SOURCE_APIM` vers la passerelle OpenAPI du lab de référence.

```bash
for customer_id in C001 C002; do
  python3 scripts/configure_mcp_pilot.py \
    --subscription "$SUBSCRIPTION_ID" \
    --pilot-apim "$PILOT_APIM" --pilot-group "$PILOT_GROUP" \
    --source-apim "$SOURCE_APIM" \
    --entra "$TENANT_ID" "$MCP_APP_ID" "$FOUNDRY_CLIENT_ID" \
    --customer-scope "$customer_id"
done

python3 tests/mcp_e2e.py \
  --pilot-apim "$PILOT_APIM" --pilot-group "$PILOT_GROUP" \
  --entra-app-id "$MCP_APP_ID" --customer-scope --verify-customer-role
```

Pour contrôler APIM avant d’appeler le modèle, utiliser `--gateway-only` à la place de `--verify-customer-role`. La recette lit la souscription REST interne via Azure Resource Manager. Le relevé contient les statuts HTTP et les résultats des contrôles.

| Scénario | Résultat attendu |
|---|---|
| Authentification MCP | HTTP `401` pour un jeton absent ou invalide. La politique renvoie HTTP `403` à un jeton valide de l’identité du projet qui ne porte pas le rôle. |
| Recherche sur l’API REST du pilote | La liste et la recherche « contoso » retournent uniquement `C001`. La recherche « Fabrikam » renvoie une liste vide. |
| Requêtes hors périmètre | Les commandes, revenus et factures de `C002` sont refusés. Les factures sans identifiant ou avec deux identifiants sont refusées. |
| Bornes de la souscription | L’API REST exige sa clé interne. La clé du profil client ne donne pas accès à l’API REST générale. Le catalogue est absent du profil. |
| Foundry de bout en bout | Le bilan Contoso concorde entre OpenAPI et MCP, avec les quatre appels attendus. La recette confirme la suppression de l’agent et de la connexion temporaires. |
| Refus du profil Fabrikam | La connexion au profil `C002` emploie la même identité Foundry et la même audience que celle de Contoso. La métrique APIM `Requests` confirme un HTTP `403` sur l’API MCP de Fabrikam. |

La recette complète attend cinq scénarios conformes. Le principal reçoit le seul rôle `Enterprise.Customer.C001.Read` avant son premier appel. Les deux profils utilisent cette attribution pendant toute la recette. La métrique APIM peut apparaître avec un délai de quelques minutes. [Métriques d’API Management](https://learn.microsoft.com/azure/azure-monitor/reference/supported-metrics/microsoft-apimanagement-service-metrics).

Après la recette, supprimer l’affectation créée pour le pilote, puis suivre le [nettoyage du groupe Azure et de l’inscription dédiée](mcp-entra-pilot.md#rejouer-contoso-de-bout-en-bout).

## État de validation

Les 21 tests Python ont réussi et les quatre modèles Bicep compilent. Les instantanés Bicep des profils `C001` et `C002` confirment que chaque profil génère ses propres routes, clés et souscription, avec quatre outils. Les instantanés des variantes par clé et Entra existantes correspondent à ceux de la branche `main`.

La recette Azure de ce profil reste à jouer. La [recette Azure du premier jalon](mcp-entra-pilot.md#état-de-validation) concerne le trajet MCP avec l’identité managée.
