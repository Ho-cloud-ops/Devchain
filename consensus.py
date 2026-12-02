"""Consensus PÉDAGOGIQUE inspiré de QBFT.

⚠ C'est une SIMULATION : tous les validateurs tournent dans un seul processus, sans réseau
P2P, sans messages signés ni gestion de vrais nœuds byzantins. Ce n'est PAS une
implémentation officielle de QBFT.

Ce qui est repris de l'idée de QBFT :
  1. PROPOSEUR TOURNANT : à chaque hauteur, un validateur différent propose le bloc.
  2. CHANGEMENT DE TOUR : si le proposeur est hors ligne, on passe au suivant.
  3. VOTE : chaque validateur en ligne vérifie le bloc seul, puis vote accept / reject
     avec un vote SIGNÉ (Ed25519) par sa clé privée.
  4. QUORUM : bloc accepté si votes 'accept' >= 2f+1 (4 validateurs -> 3 votes, tolère f=1 défaillant).
"""
from dataclasses import dataclass, field
import config


@dataclass
class ConsensusResult:
    accepted: bool
    block: object = None
    votes: list = field(default_factory=list)
    proposer: str = None
    round: int = 0
    quorum: int = 0
    rejected_txs: list = field(default_factory=list)   # [(transaction, motif)]
    reason: str = ""

    @property
    def accept_count(self) -> int:
        return sum(1 for v in self.votes if v["vote"] == "accept")


class Consensus:
    def __init__(self, validators: list, quorum: int = None):
        self.validators = validators
        self.quorum = quorum or config.quorum_for(len(validators))

    def online_validators(self) -> list:
        return [v for v in self.validators if v.online]

    def select_proposer(self, height: int):
        """Rotation : validators[(hauteur + tour) % n], en sautant les validateurs hors ligne."""
        n = len(self.validators)
        for rnd in range(n):
            v = self.validators[(height + rnd) % n]
            if v.online:
                return v, rnd
        return None, 0

    def produce_block(self, bc, registry: dict) -> ConsensusResult:
        """Un tour complet : PROPOSE -> VOTE -> COMMIT (ajout si quorum atteint)."""
        online = self.online_validators()
        if len(online) < self.quorum:
            return ConsensusResult(False, quorum=self.quorum,
                                   reason=f"{len(online)} validateur(s) en ligne, quorum requis = {self.quorum}")
        height = bc.last_block.number + 1
        proposer, rnd = self.select_proposer(height)
        known = bc.known_tx_ids()

        # 1. PROPOSITION : le proposeur retient les transactions valides (max MAX_TX_PER_BLOCK)
        valid, rejected, seen = [], [], set()
        for tx in bc.pending:
            if len(valid) >= config.MAX_TX_PER_BLOCK:
                break
            err = proposer.validate_transaction(tx, registry, known | seen)
            if err:
                rejected.append((tx, err))
            else:
                valid.append(tx)
                seen.add(tx.tx_id)
        candidate = bc.build_block(proposer.validator_id, valid)   # bloc vide autorisé

        # 2. VOTE : chaque validateur en ligne vérifie indépendamment
        votes = [v.vote(candidate, bc.last_block, known, registry, proposer.validator_id) for v in online]
        accepts = sum(1 for v in votes if v["vote"] == "accept")

        # 3. COMMIT : seulement si le seuil est atteint
        if accepts >= self.quorum:
            candidate.votes = votes
            bc.add_block(candidate)
            return ConsensusResult(True, candidate, votes, proposer.validator_id, rnd, self.quorum, rejected)
        return ConsensusResult(False, candidate, votes, proposer.validator_id, rnd, self.quorum, rejected,
                               reason=f"quorum non atteint ({accepts}/{self.quorum} votes 'accept')")
