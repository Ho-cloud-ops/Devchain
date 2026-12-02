"""Primitives cryptographiques de DevChain.

  - SHA-256 (hashlib)          : empreintes des blocs et des transactions
  - Ed25519 (cryptography)     : signatures asymétriques (clé privée -> signe, clé publique -> vérifie)
  - Arbre de Merkle            : une seule empreinte qui représente toutes les transactions d'un bloc
  - Adresse                    : identité dérivée de la clé publique (hash de la clé publique)"""
import hashlib

try:
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
except ImportError:  # message clair si la bibliothèque manque
    raise SystemExit("Il manque la bibliothèque 'cryptography'. Installe-la avec :  py -m pip install cryptography")


def sha256_hex(text: str) -> str:
    """Empreinte SHA-256 (64 caractères hexadécimaux) d'un texte."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def address_of(public_key_hex: str) -> str:
    """Adresse = début du hash de la clé publique (comme dans Ethereum, version simplifiée)."""
    return "0x" + hashlib.sha256(bytes.fromhex(public_key_hex)).hexdigest()[:40]


def generate_keypair() -> dict:
    """Nouvelle paire de clés Ed25519 : {private_key, public_key, address} (hexadécimal)."""
    priv = Ed25519PrivateKey.generate()
    private_hex = priv.private_bytes(serialization.Encoding.Raw, serialization.PrivateFormat.Raw,
                                     serialization.NoEncryption()).hex()
    public_hex = priv.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw).hex()
    return {"private_key": private_hex, "public_key": public_hex, "address": address_of(public_hex)}


def sign(private_key_hex: str, message: str) -> str:
    return Ed25519PrivateKey.from_private_bytes(bytes.fromhex(private_key_hex)).sign(message.encode()).hex()


def verify(public_key_hex: str, message: str, signature_hex: str) -> bool:
    try:
        Ed25519PublicKey.from_public_bytes(bytes.fromhex(public_key_hex)).verify(
            bytes.fromhex(signature_hex), message.encode())
        return True
    except (InvalidSignature, ValueError, TypeError):
        return False


def merkle_root(leaf_hashes: list) -> str:
    """Racine de Merkle : on hache les feuilles deux par deux jusqu'à obtenir un seul hash.
    Modifier UNE transaction change la racine, donc le hash du bloc."""
    if not leaf_hashes:
        return sha256_hex("")
    level = list(leaf_hashes)
    while len(level) > 1:
        if len(level) % 2:                       # nombre impair : on duplique le dernier
            level.append(level[-1])
        level = [sha256_hex(level[i] + level[i + 1]) for i in range(0, len(level), 2)]
    return level[0]


def vote_message(block_number: int, block_hash: str, decision: str) -> str:
    """Texte signé par un validateur quand il vote."""
    return f"DEVCHAIN-VOTE:{block_number}:{block_hash}:{decision}"
