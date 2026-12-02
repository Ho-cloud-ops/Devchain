"""Noyau de la blockchain DevChain : chaîne, transactions en attente, audit d'intégrité."""
import config
import crypto
from block import Block
from transaction import Transaction


class Blockchain:
    def __init__(self, chain: list):
        self.chain: list[Block] = chain
        self.pending: list[Transaction] = []      # file d'attente (mempool)

    @classmethod
    def create(cls, validators_info: list) -> "Blockchain":
        """Nouvelle blockchain. Le Genesis fixe le Chain ID et la liste des validateurs autorisés
        (id, adresse, clé publique) : c'est la « constitution » du réseau."""
        genesis = Block(0, [], "0" * 64, config.GENESIS_VALIDATOR, timestamp=config.GENESIS_TIMESTAMP,
                        extra_data={"chain_id": config.CHAIN_ID, "name": "DevChain",
                                    "validators": validators_info})
        return cls([genesis])

    # ---------- accès ----------
    @property
    def last_block(self) -> Block:
        return self.chain[-1]

    def __len__(self) -> int:
        return len(self.chain)

    def get_block(self, number: int):
        return self.chain[number] if 0 <= number < len(self.chain) else None

    def genesis_validators(self) -> list:
        return self.chain[0].extra_data.get("validators", [])

    def quorum(self) -> int:
        return config.quorum_for(len(self.genesis_validators()))

    def known_tx_ids(self) -> set:
        return {tx.tx_id for b in self.chain for tx in b.transactions}

    def all_transactions(self):
        """Liste de (numéro_de_bloc, transaction) pour toute la chaîne."""
        return [(b.number, tx) for b in self.chain for tx in b.transactions]

    # ---------- transactions et blocs ----------
    def add_transaction(self, tx: Transaction) -> None:
        self.pending.append(tx)

    def build_block(self, validator_id: str, transactions: list) -> Block:
        """Construit un bloc CANDIDAT (non ajouté : il doit d'abord être voté)."""
        return Block(self.last_block.number + 1, transactions, self.last_block.hash, validator_id)

    def add_block(self, block: Block) -> None:
        """Ajoute un bloc déjà accepté par le consensus, et retire ses transactions de la file."""
        if block.number != self.last_block.number + 1:
            raise ValueError("numéro de bloc incorrect")
        if block.previous_hash != self.last_block.hash:
            raise ValueError("previous_hash ne correspond pas au dernier bloc")
        self.chain.append(block)
        included = {tx.tx_id for tx in block.transactions}
        self.pending = [tx for tx in self.pending if tx.tx_id not in included]

    # ---------- (dé)sérialisation ----------
    def to_dicts(self) -> list:
        return [b.to_dict() for b in self.chain]

    @classmethod
    def from_dicts(cls, data: list) -> "Blockchain":
        return cls([Block.from_dict(d) for d in data])

    # ---------- vérification ----------
    def count_valid_accept_votes(self, block: Block) -> int:
        """Nombre de validateurs DISTINCTS (listés dans le Genesis) dont la signature 'accept' est valide."""
        keys = {v["id"]: v["public_key"] for v in self.genesis_validators()}
        ok = set()
        for vote in block.votes:
            pub = keys.get(vote.get("validator"))
            if pub and vote.get("vote") == "accept" and crypto.verify(
                    pub, crypto.vote_message(block.number, block.hash, "accept"), vote.get("signature", "")):
                ok.add(vote["validator"])
        return len(ok)

    def is_chain_valid(self, registry=None) -> tuple:
        """Audit complet : recalcule tous les hash, racines de Merkle et re-vérifie toutes les signatures.
        registry (facultatif) : {développeur: clé publique} pour vérifier aussi l'identité des développeurs."""
        g = self.chain[0]
        if g.number != 0 or g.previous_hash != "0" * 64 or g.hash != g.compute_hash():
            return False, "Genesis Block modifié"
        if g.extra_data.get("chain_id") != config.CHAIN_ID or not self.genesis_validators():
            return False, "Genesis invalide (Chain ID ou validateurs)"
        quorum, seen_ids = self.quorum(), set()
        for i in range(1, len(self.chain)):
            cur, prev = self.chain[i], self.chain[i - 1]
            if cur.merkle_root != cur.compute_merkle_root():
                return False, f"Bloc #{cur.number} : transactions modifiées (racine de Merkle différente)"
            if cur.hash != cur.compute_hash():
                return False, f"Bloc #{cur.number} : en-tête modifié (hash recalculé différent)"
            if cur.previous_hash != prev.hash:
                return False, f"Bloc #{cur.number} : lien rompu avec le bloc #{prev.number}"
            if cur.number != prev.number + 1:
                return False, f"Bloc #{cur.number} : numérotation incorrecte"
            n_ok = self.count_valid_accept_votes(cur)
            if n_ok < quorum:
                return False, f"Bloc #{cur.number} : votes signés insuffisants ({n_ok}/{quorum})"
            for tx in cur.transactions:
                if tx.tx_id in seen_ids:
                    return False, f"Bloc #{cur.number} : transaction dupliquée {tx.tx_id[:8]}…"
                seen_ids.add(tx.tx_id)
                if not tx.verify_signature():
                    return False, f"Bloc #{cur.number} : signature invalide (transaction {tx.tx_id[:8]}…)"
                if registry is not None and registry.get(tx.developer) != tx.public_key:
                    return False, f"Bloc #{cur.number} : développeur non enregistré ({tx.developer})"
        return True, f"Chaîne valide ({len(self.chain)} blocs)"
