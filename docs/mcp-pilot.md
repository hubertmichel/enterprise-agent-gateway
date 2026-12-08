# Pilote MCP de la v0.2

Le pilote compare OpenAPI et MCP sur le bilan fictif de Contoso. La version OpenAPI de référence est le [tag v0.1.0](https://github.com/hubertmichel/enterprise-agent-gateway/tree/v0.1.0).

Le lab en Europe de l’Ouest utilise APIM Consumption. L’export natif d’une API en serveur MCP est disponible sur l’offre Developer, qui convient à une évaluation. Azure n’offre pas de changement de niveau depuis Consumption. Le pilote prévoit donc une instance Developer distincte dans `rg-eag-mcp-pilot`. Sources [compatibilité MCP](https://learn.microsoft.com/azure/api-management/api-management-gateways-overview#backend-apis) et [changement de niveau](https://learn.microsoft.com/azure/api-management/upgrade-and-scale).

Le compteur public **Developer Unit** en Europe de l’Ouest valait **0,06 EUR par heure** d’après l’API Retail Prices Azure consultée le 8 décembre 2026. Pour 24 heures, l’estimation de l’instance APIM est de **1,44 EUR**, hors appels Foundry et autres ressources. Le prix de l’abonnement peut différer. Le pilote propose une fenêtre de 24 heures et un nettoyage dès la fin des tests.

## Examiner le socle

Depuis la racine du dépôt, saisir l’adresse de contact APIM localement et simuler le déploiement.

```bash
read -r -p 'Contact APIM du lab : ' PUBLISHER_EMAIL
az deployment sub what-if \
  --location westeurope \
  --template-file infra/mcp-pilot/main.bicep \
  --parameters publisherEmail="$PUBLISHER_EMAIL"
```

La compilation Bicep et Azure What-If ont réussi le 8 décembre 2026 sur `ec6c1eb`. La simulation prévoit deux créations, le groupe `rg-eag-mcp-pilot` et son instance APIM Developer `eag-mcp-e464fivlhvisg`. Confirmer le budget et la durée du pilote avant de créer les ressources facturées.

## Comparer les deux parcours

1. Importer le contrat `apim/openapi.json` dans le pilote, avec le backend Container Apps du lab. Appliquer le contrôle de souscription et l’injection du secret backend de la politique v0.1, en fournissant la valeur sous forme de paramètre sécurisé.
2. Exposer comme outils MCP uniquement `search_customers`, `get_customer_revenue`, `get_customer_orders` et `get_unpaid_invoices`. Restreindre la souscription du pilote à cette API. Tester la liste des outils et le refus sans clé avant la connexion à Foundry. [Exporter une API REST en MCP](https://learn.microsoft.com/azure/api-management/export-rest-mcp-server).
3. Créer une connexion de projet avec la souscription dédiée et un agent de test qui utilise le même modèle. Lancer le bilan Contoso avec le prompt exact de `tests/foundry_e2e.py`. [Authentification MCP dans Foundry](https://learn.microsoft.com/azure/foundry/agents/how-to/mcp-authentication).
4. Retrouver **1 240 000 EUR de CA pour 2026**, **4 commandes dont 3 en retard** et **86 500 EUR de factures impayées**. Conserver les appels d’outil et leurs identifiants. Tester le refus avec une clé fictive et vérifier la réponse à l’appelant.
5. Supprimer l’agent et la connexion de test, puis supprimer le groupe `rg-eag-mcp-pilot` après vérification de son contenu. Rejouer le bilan OpenAPI de référence et publier les deux résultats dans `docs/validation.md`.

Les deux parcours restent sur le jeu de données fictif en lecture seule.
