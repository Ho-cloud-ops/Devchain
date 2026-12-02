"""Transaction DevChain : l'enregistrement signé d'une publication d'un développeur."""
import json
import uuid
from datetime import datetime, timezone

import crypto
from crypto import sha256_hex


def now_iso() -> str:
    """Date/heure actuelle en UTC, format ISO 8601."""
    return datetime.now(timezone.utc).isoformat()


class Transaction:
    def __init__(self, developer, project, project_type, cid, address=None, public_key=None,
                 tx_id=None, timestamp=None, signature=None):
        self.tx_id = tx_id or str(uuid.uuid4())      # identifiant unique
        self.developer = developer
        self.address = address                       # identité du développeur (hash de sa clé publique)
        self.public_key = public_key                 # permet à n'importe qui de vérifier la signature
        self.project = project
        self.project_type = project_type
        self.cid = cid                               # CID IPFS (fictif ou réel)
        self.timestamp = timestamp or now_iso()
        self.signature = signature

    def content(self) -> dict:
        """Champs couverts par le hash et la signature (sans la signature elle-même)."""
        return {
            "tx_id": self.tx_id, "developer": self.developer, "address": self.address,
            "public_key": self.public_key, "project": self.project, "type": self.project_type,
            "cid": self.cid, "timestamp": self.timestamp,
        }

    def compute_hash(self) -> str:
        # sort_keys=True : l'ordre des clés ne change jamais -> le hash est reproductible
        return sha256_hex(json.dumps(self.content(), sort_keys=True))

    def leaf_hash(self) -> str:
        """Feuille de l'arbre de Merkle : couvre aussi la signature."""
        return sha256_hex(json.dumps(self.to_dict(), sort_keys=True))

    # ---------- signature Ed25519 ----------
    def sign(self, private_key_hex: str) -> None:
        self.signature = crypto.sign(private_key_hex, self.compute_hash())

    def verify_signature(self) -> bool:
        """Vrai si l'adresse correspond à la clé publique ET si la signature est valide."""
        if not (self.signature and self.public_key and self.address):
            return False
        try:
            if crypto.address_of(self.public_key) != self.address:
                return False
        except ValueError:
            return False
        return crypto.verify(self.public_key, self.compute_hash(), self.signature)

    def to_dict(self) -> dict:
        return {**self.content(), "signature": self.signature}

    @classmethod
    def from_dict(cls, d: dict) -> "Transaction":
        return cls(d["developer"], d["project"], d["type"], d["cid"], address=d.get("address"),
                   public_key=d.get("public_key"), tx_id=d["tx_id"], timestamp=d["timestamp"],
                   signature=d.get("signature"))
