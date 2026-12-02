"""Paramètres globaux de DevChain."""
import os

CHAIN_ID = 20260                                  # identifiant de notre réseau
GENESIS_TIMESTAMP = "2026-01-01T00:00:00+00:00"   # fixe : tous les nœuds ont le même Genesis
GENESIS_VALIDATOR = "genesis"

BLOCK_INTERVAL = 5.0          # secondes entre deux blocs (configurable avec --interval)
MIN_BLOCK_INTERVAL = 1.0      # garde-fou : jamais de production de blocs sans limite de vitesse
MAX_TX_PER_BLOCK = 10         # limite de transactions par bloc
VALIDATOR_COUNT = 4           # nombre de validateurs simulés
MAX_FUTURE_DRIFT_SECONDS = 60 # un bloc daté trop loin dans le futur est rejeté

DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")


def data_path(name: str) -> str:
    return os.path.join(DATA_DIR, name)


def quorum_for(n: int) -> int:
    """Seuil de votes : 2f+1 avec n >= 3f+1  (n=4 -> 3 votes, n=7 -> 5 votes)."""
    return (2 * n) // 3 + 1


def max_faulty(n: int) -> int:
    """Nombre maximal de validateurs défaillants tolérés : f = (n-1)//3."""
    return (n - 1) // 3
