# Pilote MCP de la v0.2

Le 9 décembre 2026, la recette Azure a validé **4 scénarios sur 4**. L’agent Foundry utilisant MCP natif sur API Management Developer a interrogé les données fictives de Contoso dans Container Apps. Il a produit le même bilan que l’agent OpenAPI du [lab v0.1.0](https://github.com/hubertmichel/enterprise-agent-gateway/tree/v0.1.0) via APIM Consumption.

## Résultats observés

L’exécution sur [`f57573e`](https://github.com/hubertmichel/enterprise-agent-gateway/commit/f57573e1f2dd8a916afbc5b13ca0835dd36bc9dd) a duré de **09:34:21 à 09:35:10**, heure de Paris. Elle s’est terminée avec le code de sortie `0`. Voir les [preuves JSON de la recette](test-results/mcp-pilot-2026-12-09.json) et la [CI GitHub Actions](https://github.com/hubertmichel/enterprise-agent-gateway/actions/runs/48261593718).

| Scénario | Résultat observé |
|---|---|
| Passerelle MCP | `initialize`, `tools/list` et `tools/call` renvoient HTTP `200` avec la clé valide. Quatre outils exposés. La recherche retourne le client `C001`. HTTP `401` pour la clé absente, la clé fictive et la clé MCP utilisée directement sur l’API REST. |
| Foundry avec OpenAPI | HTTP `200`. Les quatre appels d’outil et le bilan attendu sont vérifiés. |
| Foundry avec MCP | HTTP `200`. Les quatre appels MCP et le même bilan sont vérifiés. |
| Foundry avec une clé fictive | HTTP `400` de l’API Responses, code `tool_user_error`. Aucun montant, aucun appel d’outil terminé et aucun message conversationnel. |

Les deux agents ont retrouvé **1 240 000 EUR de chiffre d’affaires en 2026**, **4 commandes dont 3 en retard** et **86 500 EUR de factures impayées**. Les quatre outils exercés sont `search_customers`, `get_customer_revenue`, `get_customer_orders` et `get_unpaid_invoices`.

Le test à clé fictive vérifie le refus d’accès. Une interface qui présente directement la réponse Foundry reçoit une erreur d’API pour ce cas.

## Configuration Azure

Le lab OpenAPI d’Europe de l’Ouest utilise APIM Consumption. L’export natif d’une API en serveur MCP est disponible sur l’offre Developer, adaptée au pilote. Azure ne permet pas de convertir l’instance Consumption en Developer. Une instance a été créée dans le groupe dédié `rg-eag-mcp-pilot`. Sources [compatibilité MCP](https://learn.microsoft.com/azure/api-management/api-management-gateways-overview#backend-apis) et [changement de niveau](https://learn.microsoft.com/azure/api-management/upgrade-and-scale).

Trois points ont été corrigés pendant la recette.

1. Les références aux opérations REST emploient les identifiants importés par APIM, qui conservent les caractères `_`.
2. Les quatre outils sont attachés successivement avec `@batchSize(1)`. Les mises à jour concurrentes provoquaient des conflits de version sur le serveur MCP.
3. La politique MCP fournit une clé REST dédiée à l’appel interne. Avant ce changement, `tools/call` renvoyait HTTP `200` avec l’erreur `401` de l’API REST dans son contenu. Les clés des deux API sont limitées à leur propre périmètre.

La première exécution après le dernier changement a dépassé le délai d’attente. Le contrôle direct suivant a réussi, puis la recette complète a passé ses quatre scénarios.

## Nettoyage du pilote

L’instance est restée active pendant la nuit après l’échec du premier paramétrage. La demande de suppression de `rg-eag-mcp-pilot` a été envoyée à **09:35:31**, 21 secondes après la fin des tests. La suppression du groupe et de son instance APIM Developer a été confirmée à **09:39:43** le 9 décembre, heure de Paris. `az group exists` a renvoyé `false` pour le pilote et `true` pour `rg-enterprise-agent-lab`. Environ **10 h 38** se sont écoulées entre la demande de création et la confirmation de suppression, dans la fenêtre approuvée de 24 heures.

Les deux agents de test temporaires et leurs deux connexions ont été supprimés. Pour chacun, la suppression a renvoyé HTTP `200` et la vérification d’absence HTTP `404`.

Le prix public du compteur **Developer Unit** en Europe de l’Ouest était de **0,06 EUR par heure** d’après Azure Retail Prices le 8 décembre 2026. La fenêtre de 24 heures représentait une estimation de **1,44 EUR** pour l’APIM Developer. Les appels Foundry et les tarifs propres à l’abonnement peuvent modifier le coût total.

## Rejouer le pilote

Exécuter les commandes avec Azure CLI et Python 3.10+ depuis la racine du dépôt. Le projet Foundry et l’API métier du lab doivent être accessibles au compte connecté. La variante MCP réutilise le modèle et les instructions de l’agent OpenAPI du lab.

### Simuler et créer l’instance Developer

La compilation Bicep et Azure What-If ont réussi le 8 décembre 2026 sur `ec6c1eb`. La simulation prévoit la création du groupe `rg-eag-mcp-pilot` et de son instance APIM Developer. Confirmer le budget et la durée avant de créer l’instance facturée.

```bash
read -r -p 'Contact APIM du lab ' PUBLISHER_EMAIL
az deployment sub what-if \
  --location westeurope \
  --template-file infra/mcp-pilot/main.bicep \
  --parameters publisherEmail="$PUBLISHER_EMAIL"

PILOT_APIM=$(az deployment sub create \
  --name eag-mcp-pilot-v02 \
  --location westeurope \
  --template-file infra/mcp-pilot/main.bicep \
  --parameters publisherEmail="$PUBLISHER_EMAIL" \
  --query properties.outputs.apimName.value -o tsv)
```

### Configurer les API et lancer les tests

```bash
SUBSCRIPTION_ID=$(az account show --query id -o tsv)
export FOUNDRY_PROJECT_ENDPOINT='<point-de-terminaison-HTTPS-du-projet>'
export FOUNDRY_PROJECT_ID='<identifiant-ARM-du-même-projet>'
python3 scripts/configure_mcp_pilot.py \
  --subscription "$SUBSCRIPTION_ID" \
  --pilot-apim "$PILOT_APIM" \
  --source-apim '<instance-APIM-du-lab>'

python3 tests/mcp_e2e.py --pilot-apim "$PILOT_APIM"
```

Le script de configuration récupère le secret du backend du lab et crée une souscription REST interne. Il transmet les deux secrets à Bicep via un fichier de paramètres temporaire à accès restreint. La [politique MCP](../infra/mcp-pilot/mcp-policy.xml) fournit la clé REST à l’appel d’outil. La [politique REST](../apim/policy.xml) retire la clé APIM et injecte le secret attendu par Container Apps.

Le [script de recette MCP](../tests/mcp_e2e.py) vérifie l’API, lance le bilan de référence, puis exerce le parcours MCP avec une clé valide et avec une clé fictive. L’option `--gateway-only` s’arrête après les contrôles APIM. La sortie JSON par scénario indique les statuts, assertions et identifiants de réponse disponibles. Le code de sortie vaut `1` lorsqu’une assertion échoue. Le script supprime dans un bloc `finally` les agents et connexions de test qu’il a créés, puis vérifie leur absence.

### Supprimer l’instance du pilote

Vérifier que `rg-eag-mcp-pilot` porte les tags `purpose=mcp-pilot` et `workload=enterprise-agent-gateway` et contient uniquement l’instance APIM Developer créée pour le pilote.

```bash
az group show --name rg-eag-mcp-pilot --query tags -o json
az resource list --resource-group rg-eag-mcp-pilot --query '[].{nom:name,type:type}' -o table
az group delete --name rg-eag-mcp-pilot --yes --no-wait
az group wait --name rg-eag-mcp-pilot --deleted --timeout 1200
az group exists --name rg-eag-mcp-pilot
```

Le dernier contrôle doit retourner `false`.
