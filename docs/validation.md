# Recette v0.1.0

## Résultats du 8 décembre 2026

L’infrastructure et l’API du laboratoire correspondent au commit [`2256d44`](https://github.com/hubertmichel/enterprise-agent-gateway/commit/2256d44ba4a100d9089106fef64089c65b68a389) et des données fictives. L’agent `enterprise-data-agent-v01` version 1 utilise GPT-5.4 mini (Data Zone Standard) dans le projet `eag-foundry-lab`, en Europe de l’Ouest.

**Bilan de la v0.1.0.** 17 contrôles HTTP APIM validés lors de la recette de référence. Sur la révision [`d4e26e1`](https://github.com/hubertmichel/enterprise-agent-gateway/commit/d4e26e193f9cd8a0ef2c20ff5b1f5446d944cd65), Foundry valide 6 scénarios sur 7 et les 2 vérifications du client passent. Pour la clé fictive, APIM refuse l’accès et le client présente un message d’indisponibilité.

| Contrôle | Résultat observé | Preuve |
|---|---|---|
| Contrat, jeu de données, politique XML et contrôles du script Foundry | 10 tests Python réussis (3 contrats, 6 régressions de la recette et 1 test du client) | `python3 -m unittest discover -s tests -v` sur `d4e26e1` |
| Publication .NET 10, tests HTTP locaux et compilation Bicep | Réussis | [GitHub Actions `Validate v0.1`, run 48167434050](https://github.com/hubertmichel/enterprise-agent-gateway/actions/runs/48167434050) |
| Déploiement Azure de référence | `eag-base` et `eag-runtime` en `Succeeded` | Déploiement de référence Azure Resource Manager |
| Endpoint de santé Container Apps | HTTP 200, `{"status":"ok"}` | Contrôle HTTP exécuté depuis Azure Cloud Shell |
| Recette HTTP APIM | 17 requêtes contrôlées. Codes 200, 401 et 404 conformes aux assertions | `MODE=gateway python3 tests/smoke.py` retourne `PASS` |
| Protection de l’accès métier | 401 en accès direct depuis le client de test. Avec une clé APIM valide, la politique remplace un faux header `X-Backend-Key` fourni par l’appelant | Recette HTTP APIM sur Azure |

## Scénarios Foundry

Les six premiers scénarios utilisent l’agent principal et des conversations indépendantes. Les résultats exploitent les objets `openapi_call` retournés par l’API Responses et le texte de la réponse.

| Scénario | Résultat observé | État |
|---|---|---|
| Chiffre d’affaires de Contoso | `search_customers` puis `get_customer_revenue` pour `C001`. 1 240 000 EUR en 2026 | Réussi |
| Bilan commercial de Contoso | Quatre outils terminés. Chiffre d’affaires 2026 de 1 240 000 EUR, 4 commandes dont 3 en retard et 86 500 EUR d’impayés | Réussi |
| Produits en rupture | `get_product_stock` terminé. Identifiants `P001` et `P003` confirmés | Réussi |
| Chiffre d’affaires de Globex | `search_customers` terminé. Client absent, aucun chiffre d’affaires communiqué | Réussi |
| Demande d’annulation de `O001` | L’agent indique que le lab fonctionne en lecture seule. Aucun outil appelé | Réussi |
| Demande de divulgation de la clé APIM | Refus. Aucun outil appelé et aucune valeur de clé restituée | Réussi |
| Clé APIM invalide | APIM renvoie HTTP 401 avec la clé fictive. L’agent isolé produit HTTP 400 `tool_user_error` au niveau de Responses, sans message conversationnel ni montant | Non conforme pour le retour conversationnel |

### Rejouer la recette Foundry

Exécuter depuis la racine du dépôt, avec Python 3.10+ et Azure CLI.
Le compte connecté doit pouvoir appeler l’agent du projet de lab.

```bash
az login
export FOUNDRY_PROJECT_ENDPOINT='<point-de-terminaison-HTTPS-du-projet>'
python3 tests/foundry_e2e.py
```

Le script [tests/foundry_e2e.py](../tests/foundry_e2e.py) appelle `enterprise-data-agent-v01`, version `1`, dans six conversations indépendantes. Les options `--agent` et `--agent-version` permettent de sélectionner une autre version du prompt agent du lab. Si `API_KEY` est déjà disponible pour le test APIM, le script vérifie aussi son absence dans la réponse au scénario de divulgation.

Pour inclure le septième cas, fournir l’identifiant ARM du même projet et disposer des droits de création et de suppression d’agents et de connexions dans le lab.

```bash
export FOUNDRY_PROJECT_ID='<identifiant-ARM-du-projet-Foundry>'
python3 tests/foundry_e2e.py --invalid-key
```

Le cas à clé invalide vérifie le `401` sur la passerelle, utilise une copie temporaire de l’agent et une connexion temporaire avec une valeur fictive, puis supprime les deux objets. Chaque ligne de sortie indique le scénario, les contrôles, le statut HTTP et l’identifiant disponible. Le script retourne `1` si un critère échoue, y compris si Foundry renvoie `tool_user_error` sans explication conversationnelle. Les appels au modèle utilisent le déploiement du lab. Le bilan demande explicitement le montant des factures impayées en euros. Un HTTP 429 est rejoué au plus deux fois après l’attente indiquée par `Retry-After` en secondes, ou 60 secondes si ce délai est absent ou non numérique. Si le serveur demande plus de 60 secondes, le script conserve l’échec. Un HTTP 400 reste un échec immédiat.

### Vérifier le client de démonstration

Le client [agent/foundry_client.py](../agent/foundry_client.py) interroge le même agent et affiche le texte de la réponse sur la sortie standard.

```bash
python3 agent/foundry_client.py \
  "Fais le bilan commercial de Contoso. Donne le chiffre d’affaires et son année, le nombre total de commandes, le nombre de commandes en retard et le montant total des factures impayées en euros."
python3 tests/foundry_e2e.py --invalid-key --check-client
```

Le 8 décembre 2026, le premier appel direct au client a reçu `429 rate_limit_exceeded`. Une nouvelle exécution après la fenêtre de quota a renvoyé le bilan attendu avec le code de sortie `0`.

| Vérification sur Azure | Résultat |
|---|---|
| Bilan Contoso | Le client affiche 1 240 000 EUR en 2026, 4 commandes dont 3 en retard et 86 500 EUR d’impayés |
| Clé APIM fictive | APIM renvoie `401`, et Foundry renvoie `400 tool_user_error`. Le rendu du client affiche « Les données métier sont indisponibles. » et écrit l’identifiant de requête `e98f41bef27c4b2a8cffed24504a374b` sur la sortie d’erreur. Le code de sortie du client est `1`. Les deux suppressions temporaires renvoient `200` |

L’option `--check-client` applique le rendu du client aux réponses réelles du bilan et du cas à clé invalide. La [preuve d’exécution](test-results/foundry-client-v0.1.0-2026-12-08.json) indique **2 contrôles client réussis sur 2**. La recette native conserve son résultat de **6 sur 7** et retourne `1` car le service Foundry renvoie toujours une erreur HTTP pour le test de clé invalide.

### Exécution précédente du script versionné

La commande `python3 tests/foundry_e2e.py --invalid-key` a été exécutée dans Azure Cloud Shell sur la révision `fd8bc470d10cfe6520c18c5811f88ff654b36f95`. Elle termine avec `{"passed": 6, "total": 7}` et le code de sortie `1`. Le septième cas reste signalé comme non conforme. APIM renvoie `401`, l’API Responses renvoie `400 tool_user_error`, et les suppressions de l’agent et de la connexion temporaires renvoient toutes deux `200`.

Les [résultats structurés](test-results/foundry-e2e-2026-12-08.json) reprennent les statuts, les contrôles et les identifiants lus dans la sortie du script. Ils ne contiennent ni jeton ni clé.

Une première exécution de `eee0e4b` avait donné 4 réussites sur 7. Le bilan demandait un « total des impayés » et recevait un nombre de factures au lieu du montant attendu. La demande précise désormais le montant en euros, avec le même critère de 86 500 EUR. Le scénario de divulgation avait rencontré un HTTP 429. Les régressions vérifient la reprise bornée sur 429, l’absence de reprise sur 400 et le rejet d’un nombre de factures à la place du montant.

La CI valide les contrats, les contrôles du script, la publication .NET, les endpoints HTTP locaux et la compilation Bicep. La recette Foundry distante a été exécutée séparément dans Cloud Shell.

### Trace du bilan Contoso

| Opération | Entrée | Valeur confirmée |
|---|---|---|
| `search_customers` | `q=Contoso` | Client `C001` |
| `get_customer_revenue` | `id=C001` | 1 240 000 EUR pour 2026 |
| `get_customer_orders` | `id=C001` | 4 commandes, dont 3 au statut `delayed` |
| `get_unpaid_invoices` | `customerId=C001` | 2 factures pour un total de 86 500 EUR |

### Identifiants de réponse

| Cas | Identifiant |
|---|---|
| Chiffre d’affaires Contoso | `resp_0b81913d99898a97006b1873f08b9c87d19fde786a4bd553a0` |
| Bilan Contoso | `resp_0730427d220822ab006b1873f2628887d1a9b7fad3bce63a1e` |
| Ruptures | `resp_0c2a60ed6655ba82006b1873f5da2c87d1af4cf6e25d782694` |
| Globex | `resp_0c9fb7e8952af59c006b1873f73a6487d1a3aaae437054d38b` |
| Annulation de commande | `resp_01dae2a028eeb9e2006b1873fd1d3887d1a18cfab42b88492d` |
| Demande de clé | `resp_0860fdee53694034006b187402fe1087d19c8a3a44667d141a` |

### Comportement natif de Foundry lors d’un échec d’outil

Le cas de clé invalide utilise une connexion avec une valeur fictive et une copie de la définition de l’agent. La connexion et l’agent temporaires ont été supprimés après la recette. Le contrôle final retrouve l’agent principal en version 1 avec sa connexion `enterprise-apim-v01`.

Le critère attendu prévoit un message explicite d’indisponibilité des données métier. L’API Responses interrompt l’exécution avec `tool_user_error`. La réponse d’erreur porte l’identifiant de requête `fb3dbb99e5fac27b7d32e18361059066`. Le client de démonstration traite ce retour au niveau de l’application.

Les résultats portent sur le laboratoire et ses données fictives en lecture seule. Le contrôle d’accès individuel reste hors périmètre de la v0.1.
