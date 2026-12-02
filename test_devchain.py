import json
import shutil
import tempfile
import threading
import unittest

import config
import crypto
import main
import storage
from blockchain import Blockchain
from consensus import Consensus
from transaction import Transaction
from validator import Validator

WALLETS = {"dev1": crypto.generate_keypair(), "dev2": crypto.generate_keypair()}
REGISTRY = {name: w["public_key"] for name, w in WALLETS.items()}


def make_tx(dev="dev1", project="Portfolio", ptype="React", cid="bafybeix123"):
    w = WALLETS[dev]
    tx = Transaction(dev, project, ptype, cid, address=w["address"], public_key=w["public_key"])
    tx.sign(w["private_key"])
    return tx


class BaseTest(unittest.TestCase):
    def setUp(self):
        self._old_dir, self._old_min = config.DATA_DIR, config.MIN_BLOCK_INTERVAL
        self.tmp = tempfile.mkdtemp()
        config.DATA_DIR = self.tmp
        self.bc = Blockchain.create([v.info() for v in main.build_validators(4)])

    def tearDown(self):
        config.DATA_DIR, config.MIN_BLOCK_INTERVAL = self._old_dir, self._old_min
        shutil.rmtree(self.tmp, ignore_errors=True)

    def consensus(self, faulty=0, offline=0):
        return Consensus(main.build_validators(4, faulty, offline))

    def quiet_run(self, **kw):
        config.MIN_BLOCK_INTERVAL = 0.05
        lines = []
        main.run_node(threading.Event(), interval=0.1, out=lines.append, **kw)
        return lines


class TestCrypto(BaseTest):
    def test_sha256_known_value(self):
        self.assertEqual(crypto.sha256_hex("abc"),
                         "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad")

    def test_ed25519_sign_verify(self):
        k = crypto.generate_keypair()
        sig = crypto.sign(k["private_key"], "message")
        self.assertTrue(crypto.verify(k["public_key"], "message", sig))
        self.assertFalse(crypto.verify(k["public_key"], "message modifié", sig))
        self.assertFalse(crypto.verify(crypto.generate_keypair()["public_key"], "message", sig))
        self.assertFalse(crypto.verify(k["public_key"], "message", "zz"))

    def test_address_derived_from_public_key(self):
        k = crypto.generate_keypair()
        self.assertEqual(k["address"], crypto.address_of(k["public_key"]))
        self.assertEqual(len(k["address"]), 42)

    def test_merkle_root_changes_with_any_leaf(self):
        a = crypto.merkle_root(["h1", "h2", "h3"])
        self.assertNotEqual(a, crypto.merkle_root(["h1", "h2", "h4"]))
        self.assertEqual(a, crypto.merkle_root(["h1", "h2", "h3"]))
        self.assertEqual(crypto.merkle_root([]), crypto.sha256_hex(""))


class TestGenesisAndTransaction(BaseTest):
    def test_genesis(self):
        g = self.bc.chain[0]
        self.assertEqual((len(self.bc), g.number, g.previous_hash), (1, 0, "0" * 64))
        self.assertEqual(g.hash, g.compute_hash())
        self.assertEqual(g.extra_data["chain_id"], config.CHAIN_ID)
        self.assertEqual(len(self.bc.genesis_validators()), 4)
        self.assertEqual(self.bc.quorum(), 3)

    def test_transaction_creation_and_signature(self):
        tx = make_tx()
        self.assertEqual(len(tx.tx_id), 36)
        self.assertTrue(tx.verify_signature())
        tx.project = "Modifié"
        self.assertFalse(tx.verify_signature())

    def test_signature_with_wrong_key_rejected(self):
        tx = make_tx()
        tx.signature = crypto.sign(WALLETS["dev2"]["private_key"], tx.compute_hash())
        self.assertFalse(tx.verify_signature())

    def test_address_must_match_public_key(self):
        tx = make_tx()
        tx.address = WALLETS["dev2"]["address"]
        self.assertFalse(tx.verify_signature())

    def test_transaction_roundtrip(self):
        tx = make_tx()
        self.assertEqual(Transaction.from_dict(tx.to_dict()).to_dict(), tx.to_dict())


class TestValidatorsAndConsensus(BaseTest):
    def test_validator_rejects_bad_transactions(self):
        v = main.build_validators(4)[0]
        self.assertIsNone(v.validate_transaction(make_tx(), REGISTRY))
        bad = make_tx(); bad.cid = "falsifié"
        self.assertEqual(v.validate_transaction(bad, REGISTRY), "signature invalide")
        self.assertIn("inconnu", v.validate_transaction(make_tx(), {}))
        self.assertIn("vide", v.validate_transaction(make_tx(project=" "), REGISTRY))
        tx = make_tx()
        self.assertIn("rejeu", v.validate_transaction(tx, REGISTRY, known_ids={tx.tx_id}))

    def test_impersonation_rejected(self):
        """dev2 signe en se faisant passer pour 'dev1' avec SA propre clé : refusé."""
        w = WALLETS["dev2"]
        tx = Transaction("dev1", "Vol", "React", "cid", address=w["address"], public_key=w["public_key"])
        tx.sign(w["private_key"])
        self.assertIn("différente", main.build_validators(4)[0].validate_transaction(tx, REGISTRY))

    def test_quorum_values(self):
        self.assertEqual((config.quorum_for(4), config.max_faulty(4)), (3, 1))
        self.assertEqual((config.quorum_for(7), config.max_faulty(7)), (5, 2))

    def test_all_validators_vote_accept_with_valid_signatures(self):
        self.bc.add_transaction(make_tx())
        r = self.consensus().produce_block(self.bc, REGISTRY)
        self.assertTrue(r.accepted)
        self.assertEqual(r.accept_count, 4)
        self.assertEqual(len(self.bc), 2)
        self.assertEqual(self.bc.count_valid_accept_votes(self.bc.last_block), 4)
        self.assertEqual(self.bc.pending, [])

    def test_one_faulty_validator_tolerated(self):
        r = self.consensus(faulty=1).produce_block(self.bc, REGISTRY)
        self.assertTrue(r.accepted)
        self.assertEqual(r.accept_count, 3)

    def test_two_faulty_validators_block_rejected(self):
        r = self.consensus(faulty=2).produce_block(self.bc, REGISTRY)
        self.assertFalse(r.accepted)
        self.assertEqual(len(self.bc), 1)
        self.assertIn("quorum", r.reason)

    def test_offline_validators(self):
        self.assertTrue(self.consensus(offline=1).produce_block(self.bc, REGISTRY).accepted)
        self.assertFalse(self.consensus(offline=2).produce_block(self.bc, REGISTRY).accepted)

    def test_proposer_rotation_and_round_change(self):
        c = self.consensus()
        props = [c.produce_block(self.bc, REGISTRY).proposer for _ in range(4)]
        self.assertEqual(len(set(props)), 4)
        c2 = self.consensus()
        c2.validators[(self.bc.last_block.number + 1) % 4].online = False
        r = c2.produce_block(self.bc, REGISTRY)
        self.assertTrue(r.accepted)
        self.assertEqual(r.round, 1)

    def test_validators_reject_forged_block(self):
        c = self.consensus()
        block = self.bc.build_block("validator-1", [make_tx()])
        block.transactions[0].project = "Falsifié"
        votes = [v.vote(block, self.bc.last_block, set(), REGISTRY, "validator-1") for v in c.validators]
        self.assertTrue(all(v["vote"] == "reject" for v in votes))
        self.assertIn("Merkle", votes[0]["reason"])

    def test_invalid_pending_transaction_excluded(self):
        bad = make_tx(); bad.cid = "x"
        self.bc.add_transaction(bad)
        self.bc.add_transaction(make_tx(dev="dev2"))
        r = self.consensus().produce_block(self.bc, REGISTRY)
        self.assertTrue(r.accepted)
        self.assertEqual(len(r.block.transactions), 1)
        self.assertEqual(len(r.rejected_txs), 1)

    def test_max_transactions_per_block(self):
        for i in range(config.MAX_TX_PER_BLOCK + 3):
            self.bc.add_transaction(make_tx(project=f"p{i}"))
        r = self.consensus().produce_block(self.bc, REGISTRY)
        self.assertEqual(len(r.block.transactions), config.MAX_TX_PER_BLOCK)
        self.assertEqual(len(self.bc.pending), 3)


class TestAutomaticProduction(BaseTest):
    def test_interval_below_minimum_refused(self):
        with self.assertRaises(ValueError):
            main.run_node(threading.Event(), interval=0.1, out=lambda *_: None)

    def test_blocks_created_automatically_without_transactions(self):
        self.quiet_run(max_blocks=3)
        bc = storage.load_chain()
        self.assertEqual(len(bc), 4)
        self.assertTrue(all(b.transactions == [] for b in bc.chain[1:]))
        self.assertTrue(bc.is_chain_valid()[0])

    def test_clean_stop_with_event(self):
        config.MIN_BLOCK_INTERVAL = 0.05
        stop = threading.Event()
        t = threading.Thread(target=main.run_node, kwargs=dict(stop=stop, interval=0.1, out=lambda *_: None))
        t.start()
        threading.Event().wait(0.5)
        stop.set()
        t.join(timeout=3)
        self.assertFalse(t.is_alive())

    def test_transaction_queued_then_included(self):
        w = storage.get_or_create_wallet("dev1")
        tx = Transaction("dev1", "Portfolio", "React", "bafybeix123", address=w["address"], public_key=w["public_key"])
        tx.sign(w["private_key"])
        storage.add_pending(tx)
        self.quiet_run(max_blocks=1)
        bc = storage.load_chain()
        self.assertEqual(bc.last_block.transactions[0].tx_id, tx.tx_id)
        self.assertEqual(storage.load_pending(), [])
        self.assertTrue(bc.is_chain_valid(storage.load_registry())[0])


class TestTerminalDisplay(BaseTest):
    def test_live_log_shows_hash_and_previous_hash(self):
        lines = self.quiet_run(max_blocks=2)
        text = "\n".join(lines)
        bc = storage.load_chain()
        for b in bc.chain:
            self.assertIn(b.hash, text)                       # hash complet affiché
        self.assertIn(f"hash précédent  : {bc.chain[1].hash}", text)   # le bloc #2 montre le hash du bloc #1
        self.assertIn("(= hash du bloc #1)", text)

    def test_format_block_genesis(self):
        txt = main.format_block(self.bc.chain[0], self.bc)
        self.assertIn("0" * 64, txt)
        self.assertIn("Genesis", txt)
        self.assertIn("validator-1", txt)


class TestPersistence(BaseTest):
    def test_save_and_load(self):
        self.bc.add_transaction(make_tx())
        self.consensus().produce_block(self.bc, REGISTRY)
        storage.save_chain(self.bc)
        loaded = storage.load_chain()
        self.assertEqual([b.hash for b in loaded.chain], [b.hash for b in self.bc.chain])
        self.assertTrue(loaded.is_chain_valid(REGISTRY)[0])

    def test_restart_resumes_from_last_block(self):
        self.quiet_run(max_blocks=2)
        last = storage.load_chain().last_block
        self.quiet_run(max_blocks=2)
        bc = storage.load_chain()
        self.assertEqual(len(bc), 5)
        self.assertEqual(bc.chain[last.number].hash, last.hash)
        self.assertEqual(bc.chain[last.number + 1].previous_hash, last.hash)
        self.assertTrue(bc.is_chain_valid()[0])

    def test_corrupted_file_refused_at_startup(self):
        self.quiet_run(max_blocks=2)
        path = config.data_path("blockchain.json")
        with open(path) as f:
            data = json.load(f)
        data["blocks"][1]["validator_id"] = "pirate"
        with open(path, "w") as f:
            json.dump(data, f)
        with self.assertRaises(RuntimeError):
            self.quiet_run(max_blocks=1)


class TestFraudDetection(BaseTest):
    def build(self):
        self.bc.add_transaction(make_tx())
        c = self.consensus()
        for _ in range(3):
            c.produce_block(self.bc, REGISTRY)
        self.assertTrue(self.bc.is_chain_valid(REGISTRY)[0])

    def test_modified_transaction_detected_by_merkle_root(self):
        self.build()
        self.bc.chain[1].transactions[0].project = "Pirate"
        ok, msg = self.bc.is_chain_valid(REGISTRY)
        self.assertFalse(ok); self.assertIn("#1", msg); self.assertIn("Merkle", msg)

    def test_recomputed_block_hash_detected(self):
        """L'attaquant modifie le bloc #1 et recalcule son hash : les votes signés ne correspondent plus."""
        self.build()
        b = self.bc.chain[1]
        b.validator_id = "pirate"; b.hash = b.compute_hash()
        ok, msg = self.bc.is_chain_valid(REGISTRY)
        self.assertFalse(ok); self.assertIn("#1", msg)

    def test_broken_previous_hash_link_detected(self):
        """Le hash précédent du bloc #2 ne pointe plus vers le hash du bloc #1."""
        self.build()
        b = self.bc.chain[2]
        b.previous_hash = "ab" * 32; b.hash = b.compute_hash()
        ok, msg = self.bc.is_chain_valid(REGISTRY)
        self.assertFalse(ok); self.assertIn("#2", msg); self.assertIn("lien rompu", msg)

    def test_forged_transaction_with_all_hashes_recomputed_detected_by_signature(self):
        """L'attaquant modifie la transaction, la racine de Merkle ET le hash du bloc : la signature le trahit."""
        self.bc.add_transaction(make_tx())
        self.consensus().produce_block(self.bc, REGISTRY)
        b = self.bc.chain[1]
        b.transactions[0].project = "Pirate"
        b.merkle_root = b.compute_merkle_root(); b.hash = b.compute_hash()
        ok, msg = self.bc.is_chain_valid(REGISTRY)
        self.assertFalse(ok)       # les votes signés portaient sur l'ANCIEN hash du bloc
        self.assertIn("votes signés insuffisants", msg)

    def test_removed_votes_detected(self):
        self.build()
        self.bc.chain[2].votes = self.bc.chain[2].votes[:1]
        ok, msg = self.bc.is_chain_valid(REGISTRY)
        self.assertFalse(ok); self.assertIn("votes signés insuffisants", msg)

    def test_forged_vote_signatures_detected(self):
        self.build()
        for v in self.bc.chain[2].votes:
            v["signature"] = "00" * 64
        ok, msg = self.bc.is_chain_valid(REGISTRY)
        self.assertFalse(ok); self.assertIn("votes signés insuffisants", msg)

    def test_votes_copied_from_another_block_detected(self):
        self.build()
        self.bc.chain[3].votes = self.bc.chain[2].votes        # votes valides… pour un autre bloc
        self.assertFalse(self.bc.is_chain_valid(REGISTRY)[0])

    def test_non_registered_developer_detected(self):
        self.build()
        self.assertFalse(self.bc.is_chain_valid({})[0])

    def test_modified_genesis_detected(self):
        self.build()
        self.bc.chain[0].validator_id = "pirate"
        self.assertFalse(self.bc.is_chain_valid(REGISTRY)[0])

    def test_duplicate_transaction_detected(self):
        self.bc.add_transaction(make_tx())
        self.consensus().produce_block(self.bc, REGISTRY)
        self.consensus().produce_block(self.bc, REGISTRY)
        self.bc.chain[2].transactions.append(self.bc.chain[1].transactions[0])
        self.assertFalse(self.bc.is_chain_valid(REGISTRY)[0])

    def test_full_valid_chain(self):
        self.build()
        self.assertEqual(self.bc.is_chain_valid(REGISTRY), (True, "Chaîne valide (4 blocs)"))


if __name__ == "__main__":
    unittest.main()
