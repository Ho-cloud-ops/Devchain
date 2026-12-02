# DevChain – simulation de blockchain privée en Python

Simulation pédagogique (Python 3.9+) qui respecte les règles de construction d'une blockchain :
chaînage par hash, racine de Merkle, signatures asymétriques Ed25519, consensus par vote avec quorum.
⚠ C'est une **simulation** : les validateurs tournent dans un seul processus, sans réseau P2P.
Le consensus est **inspiré de QBFT**, ce n'est pas une implémentation officielle.

## Installation
```
py -m pip install cryptography
py main.py reset --yes      # une seule fois si tu as une ancienne version des données
```

## Démarrage rapide (2 terminaux)
```
# Terminal 1 : démarre DevChain (un bloc toutes les 5 s, CTRL+C pour arrêter)
py main.py start

# Terminal 2 : pendant que la chaîne tourne
py main.py add-transaction
py main.py show-blocks
py main.py verify --details
```

## Règles de blockchain implémentées
| Règle | Où |
|---|---|
| Chaque bloc contient son `hash` et le `hash précédent` (affichés en entier) | `block.py`, `main.py: format_block` |
| Hash SHA-256 de l'en-tête du bloc | `block.py` |
| Racine de Merkle résumant les transactions du bloc | `crypto.py`, `block.py` |
| Transactions signées Ed25519 par la clé privée du développeur ; adresse = hash de la clé publique | `transaction.py`, `crypto.py` |
| Genesis = « constitution » : Chain ID + liste des validateurs (clés publiques) | `blockchain.py` |
| Votes des validateurs signés Ed25519 ; bloc accepté si ≥ 2f+1 signatures valides | `validator.py`, `consensus.py` |
| Proposeur tournant + changement de tour si proposeur hors ligne | `consensus.py` |
| Audit complet : hash, Merkle, chaînage, signatures, votes, doublons | `blockchain.py: is_chain_valid` |

## Commandes
| Commande | Rôle |
|---|---|
| `start [--interval 5] [--validators 4] [--faulty K] [--offline K]` | Démarre le nœud et la production automatique |
| `add-transaction [--developer --project --type --cid]` | Ajoute une transaction signée à la file d'attente |
| `show-blocks [--short]` | Tous les blocs, avec hash et hash précédent complets |
| `show-block N` | Détail JSON d'un bloc |
| `show-transactions [--pending]` | Transactions confirmées / en attente |
| `count` / `last-hash` | Nombre de blocs / dernier hash |
| `verify [--details]` | Audit complet (code retour 0 = valide, 1 = corrompue) |
| `show-validators [--block N] [--last N]` | Validateurs, statistiques, votes signés |
| `simulate-fraud --block N` | DÉMO : falsifie un bloc dans le fichier JSON |
| `reset --yes` | Supprime toutes les données et les clés |

## Tests
```
python -m unittest -v
```

## Démonstrations conseillées
1. **Production automatique** : `py main.py start --interval 2`.
2. **Seuil de votes** : `--faulty 1` (blocs acceptés 3/4), `--faulty 2` (aucun bloc : quorum non atteint).
3. **Pannes** : `--offline 1` (continue), `--offline 2` (arrêt) ; proposeur hors ligne = changement de tour.
4. **Fraude** : CTRL+C, `py main.py simulate-fraud --block 2`, `py main.py verify --details`.
   Le redémarrage est aussi refusé tant que la chaîne est corrompue.

## Fichiers de données (dossier data/)
`blockchain.json` (blocs), `pending.json` (file d'attente), `registry.json` (clés publiques des développeurs),
`wallets.json` (clés privées des développeurs), `validators.json` (clés des validateurs).

## Limites (à citer dans le mémoire)
- Simulation mono-processus : pas de réseau, pas de latence, pas de partitions.
- Les clés privées (développeurs et validateurs) sont stockées dans des fichiers locaux pour la démo ;
  en vrai, chaque participant garde sa clé chez lui.
- Les validateurs défaillants sont simulés (ils rejettent toujours), pas de comportements byzantins arbitraires.
- Le hash du Genesis identifie la chaîne : en vrai il serait publié pour détecter une chaîne entière remplacée.
