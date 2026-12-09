# Enterprise Agent Gateway Accelerator — v0.1.0

Atelier : Microsoft Foundry → OpenAPI → Azure API Management → ASP.NET Core 10 sur Azure Container Apps. Sept opérations métier en lecture seule. Jeu de données fictif versionné, sans base SQL.

**Statut du laboratoire :** déploiement Azure, recette HTTP APIM et scénario Contoso dans Foundry validés le 8 décembre 2026. La [recette détaillée](docs/validation.md) présente les scénarios exécutés et l’écart de restitution dans Foundry avec une clé APIM invalide. Ne pas utiliser avec des données réelles : authentification par secret partagé, ingress backend public, aucune autorisation métier par utilisateur. Aucun MCP dans cette version.

## 1. Architecture

```mermaid
flowchart TD
  U[Utilisateur] --> F[Agent Microsoft Foundry]
  F -->|OpenAPI + clé APIM| G[Azure API Management Consumption]
  G -->|HTTPS + X-Backend-Key| A[Azure Container Apps / .NET 10]
  A --> D[Données JSON fictives]
  R[Azure Container Registry] -->|AcrPull - identité managée| A
```

La clé APIM est propre à une souscription limitée à l'API métier. APIM remplace le header backend, supprime sa propre clé avant transmission ; l'API refuse les requêtes métier sans le secret backend. Le backend reste joignable sur Internet et `/health` est public. Ce n'est pas une isolation réseau, et une fuite du secret backend permet un accès direct. L'identité managée du registre sert uniquement à télécharger l'image.

## 2. Prérequis

- Azure CLI récent + Bicep, Bash (Linux/macOS/WSL), Python 3, abonnement Azure.
- Droit de créer des ressources et d'attribuer le rôle AcrPull (Owner ou droits équivalents). Vérifier l'inscription des fournisseurs Microsoft.App, Microsoft.ContainerRegistry, Microsoft.ManagedIdentity et Microsoft.ApiManagement ainsi que leurs disponibilités régionales.
- Projet Microsoft Foundry existant (nouveau portail, pas classique), avec modèle compatible outils OpenAPI et droit de créer une connexion de projet. Le nom de déploiement est choisi dans le portail. La création du projet et le déploiement du modèle ne font pas partie de Bicep v0.1.
- Pour l'exécution locale : SDK .NET 10. Les services Azure sont facturables (ACR Basic, appels APIM, Container Apps, Foundry/modèle) ; vérifier les prix et les quotas avant déploiement. Créer un groupe dédié, séparé du projet Foundry existant.

## 3. Tester localement

Depuis la racine, dans Bash :

```bash
export BackendSecret=$(python3 -c 'import secrets; print(secrets.token_hex(32))')
export API_KEY="$BackendSecret"
export API_BASE_URL=http://localhost:5080
python3 -m unittest discover -s tests -p 'test_*.py' -v
dotnet run --project src/Enterprise.Api --no-launch-profile -- --urls "$API_BASE_URL" &
API_PID=$!
# Attendre que le serveur écoute et que /health réponde 200.
curl -fsS "$API_BASE_URL/health"
python3 tests/smoke.py
kill "$API_PID"
unset BackendSecret API_KEY
```

Un appel sans clé doit échouer en 401 ; les réponses métier ne sont disponibles qu'avec le secret. Les 3 tests statiques ne remplacent pas les tests HTTP.

## 4. Déployer l'infrastructure

```bash
az login
az account set --subscription '<ID-ou-nom-abonnement>'
export RESOURCE_GROUP=rg-enterprise-agent-lab
export LOCATION=westeurope
export PREFIX=eag
export PUBLISHER_EMAIL='votre-adresse@example.com'
export CONFIRM_DEPLOY=yes
bash scripts/deploy.sh
```

Le script crée d'abord ACR, l'identité de téléchargement, l'environnement Container Apps et APIM Consumption. Il construit l'image .NET sur ACR, puis déploie Container Apps, importe l'API OpenAPI dans APIM, applique les politiques, crée une souscription dédiée et produit `.generated/foundry-openapi.json` avec l'URL de la Gateway. Le secret aléatoire du backend est transmis par paramètre sécurisé et stocké dans un fichier local ignoré par Git (permissions 0600) ; conserver ce fichier hors partage et hors sauvegarde non sécurisée. Il est réutilisé aux redéploiements. Ne pas le copier dans Foundry. En cas de propagation lente du rôle AcrPull ou d'initialisation APIM, vérifier l'état des ressources et relancer après propagation. Ne pas lancer deux déploiements simultanés.

Bicep en deux phases : `infra/base.bicep`, `infra/runtime.bicep`. Aucun déploiement automatique par GitHub Actions : le workflow ne fait que valider le code.

## 5. Tester la Gateway

Dans Azure Portal → API Management → Subscriptions, repérer `Enterprise Agent v0.1` (`enterprise-agent`) et copier la clé primaire dans un terminal local, sans la mettre dans l'historique :

```bash
export MODE=gateway
export API_BASE_URL=$(python3 -c 'import json; print(json.load(open(".generated/runtime.json"))["gatewayUrl"]["value"])')
export BACKEND_URL=$(python3 -c 'import json; print(json.load(open(".generated/runtime.json"))["backendUrl"]["value"])')
read -rs -p 'Clé APIM : ' API_KEY; echo; export API_KEY
python3 tests/smoke.py
unset API_KEY
```

Vérifier notamment le refus des appels directs à `/customers` sur le backend, même avec la clé APIM. Le endpoint public `/health` ne renvoie aucune donnée métier.

## 6. Créer l'agent Foundry

1. Ouvrir https://ai.azure.com et le projet existant. Créer un prompt agent `enterprise-data-agent-v01`, sélectionner le modèle déployé compatible OpenAPI.
2. Copier `agent/instructions.md` dans Instructions.
3. Dans Tools > Custom > OpenAPI, créer un outil `enterprise-data`. Selon l'interface, le créer dans la liste des outils du projet puis l'attacher à l'agent. Choisir l'authentification API key et créer une connexion de projet dédiée `enterprise-apim-v01`. Renseigner l'URL de la Gateway (avec `/enterprise`), le nom de clé `Ocp-Apim-Subscription-Key` et la valeur primaire de la souscription APIM. La connexion doit correspondre au même projet Foundry.
4. Coller le contenu de `.generated/foundry-openapi.json` dans le champ du schéma OpenAPI. Ce fichier contient l'URL APIM et le nom du header, jamais sa valeur. Enregistrer l'outil et l'ajouter à l'agent ; enregistrer la version de l'agent.
5. Dans le Playground, demander « Fais un bilan commercial de Contoso : CA, commandes en retard et factures impayées ». Contrôler les appels et leur réponse dans les traces.

Le jeu de données fictif contient 1 240 000 EUR de CA pour 2026, 4 commandes dont 3 en retard et 86 500 EUR de factures impayées. Voir [la recette Azure](docs/validation.md) pour les résultats observés.

### Interroger l’agent depuis un terminal

Depuis la racine du dépôt, avec Python 3.10+ et Azure CLI connecté au lab :

```bash
export FOUNDRY_PROJECT_ENDPOINT='<point-de-terminaison-HTTPS-du-projet>'
python3 agent/foundry_client.py "Fais le bilan commercial de Contoso. Donne le chiffre d’affaires et son année, le nombre de commandes et de retards, et le montant total des factures impayées en euros."
```

Le client affiche le texte de la réponse sur la sortie standard. Si l’API Responses renvoie `400 tool_user_error`, le client affiche « Les données métier sont indisponibles. », écrit le statut, le code et l’identifiant de requête disponible sur la sortie d’erreur et retourne `1`. Les options `--agent` et `--agent-version` sélectionnent la version du lab.

## 7. Nettoyage et sécurité

Supprimer l'agent et la connexion de projet créés pour le lab (ne pas supprimer le projet partagé). Vérifier que le groupe cible ne contient que les ressources de cet atelier, puis lancer `az group delete --name "$RESOURCE_GROUP"` et confirmer la suppression. Effacer `.generated/runtime.secret.json` après nettoyage. Révoquer les clés si elles ont été exposées. Ne pas activer de tracing de secrets dans APIM ni journaliser les en-têtes. Surveiller les coûts en cas de conservation du lab.

## 8. Roadmap

- v0.1 : OpenAPI, lecture seule et clés de lab.
- **v0.2** Serveur MCP natif sur une instance APIM Developer isolée. [Recette Azure et procédure de rejeu](docs/mcp-pilot.md).
- **v0.3** Entra ID, contrôle d’accès métier et réseau privé. [Authentification Foundry vers APIM](docs/mcp-entra-pilot.md) et [pilote de contrôle d’accès par client](docs/mcp-customer-scope.md).
- v0.4 : observabilité, corrélation des appels et évaluation agentique.
- v1.0 : données persistantes, gouvernance et industrialisation du déploiement.

## Documentation officielle

- Foundry OpenAPI : https://learn.microsoft.com/en-us/azure/foundry/agents/how-to/tools/openapi
- APIM import : https://learn.microsoft.com/en-us/azure/api-management/import-api-from-oas
- APIM named values : https://learn.microsoft.com/en-us/azure/api-management/api-management-howto-properties
- ACA pull avec identité managée : https://learn.microsoft.com/en-us/azure/container-apps/managed-identity-image-pull
