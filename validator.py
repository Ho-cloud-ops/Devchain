"""Validateur : nœud indépendant (avec sa propre paire de clés Ed25519) qui vérifie et vote."""
from datetime import datetime, timedelta, timezone

import config
import crypto


class Validator:
    def __init__(self, validator_id: str, keys: dict, online: bool = True, faulty: bool = False):
        self.validator_id = validator_id
        self.keys = keys                  # {private_key, public_key, address}
        self.online = online              # hors ligne : ne vote pas
        self.faulty = faulty              # défaillant/malveillant (simulé) : rejette toujours

    def info(self) -> dict:
        """Partie PUBLIQUE, inscrite dans le Genesis."""
        return {"id": self.validator_id, "address": self.keys["address"], "public_key": self.keys["public_key"]}

    def validate_transaction(self, tx, registry: dict, known_ids=()):
        """Retourne None si la transaction est valide, sinon le motif du rejet.
        registry : {nom du développeur: clé publique}."""
        for name, value in (("developer", tx.developer), ("project", tx.project),
                            ("type", tx.project_type), ("cid", tx.cid)):
            if not isinstance(value, str) or not value.strip():
                return f"champ '{name}' manquant ou vide"
        if tx.tx_id in known_ids:
            return "transaction déjà enregistrée (rejeu)"
        if registry.get(tx.developer) is None:
            return f"développeur inconnu : {tx.developer}"
        if registry[tx.developer] != tx.public_key:
            return "clé publique différente de celle du développeur enregistré"
        if not tx.verify_signature():
            return "signature invalide"
        return None

    def validate_block(self, block, prev_block, known_ids, registry, expected_proposer=None):
        """Retourne None si le bloc est valide, sinon le motif du rejet.
        Chaque validateur refait TOUTES les vérifications lui-même : il ne fait confiance à personne."""
        if block.number != prev_block.number + 1:
            return "numéro de bloc incorrect"
        if block.previous_hash != prev_block.hash:
            return "previous_hash incorrect"
        if block.merkle_root != block.compute_merkle_root():
            return "racine de Merkle incorrecte"
        if block.hash != block.compute_hash():
            return "hash du bloc incorrect"
        if expected_proposer and block.validator_id != expected_proposer:
            return f"proposeur non autorisé (attendu : {expected_proposer})"
        try:
            ts, prev_ts = datetime.fromisoformat(block.timestamp), datetime.fromisoformat(prev_block.timestamp)
        except ValueError:
            return "horodatage illisible"
        if ts <= prev_ts:
            return "horodatage non croissant"
        if ts > datetime.now(timezone.utc) + timedelta(seconds=config.MAX_FUTURE_DRIFT_SECONDS):
            return "horodatage dans le futur"
        if len(block.transactions) > config.MAX_TX_PER_BLOCK:
            return "trop de transactions dans le bloc"
        seen = set()
        for tx in block.transactions:
            if tx.tx_id in seen:
                return "transaction dupliquée dans le bloc"
            err = self.validate_transaction(tx, registry, known_ids)
            if err:
                return f"transaction {tx.tx_id[:8]}… : {err}"
            seen.add(tx.tx_id)
        return None

    def vote(self, block, prev_block, known_ids, registry, expected_proposer=None) -> dict:
        """Vote SIGNÉ avec la clé privée du validateur : impossible à falsifier sans cette clé."""
        if self.faulty:
            decision, reason = "reject", "validateur défaillant (simulé)"
        else:
            err = self.validate_block(block, prev_block, known_ids, registry, expected_proposer)
            decision, reason = ("reject", err) if err else ("accept", "bloc valide")
        signature = crypto.sign(self.keys["private_key"], crypto.vote_message(block.number, block.hash, decision))
        return {"validator": self.validator_id, "address": self.keys["address"],
                "vote": decision, "reason": reason, "signature": signature}
