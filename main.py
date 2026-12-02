"""DevChain : simulation pédagogique d'une blockchain privée (CLI).

Utilisation :  py main.py <commande> [options]   (voir  py main.py --help)"""
import argparse
import json
import os
import random
import signal
import sys
import threading

import config
import storage
from blockchain import Blockchain
from consensus import Consensus
from transaction import Transaction
from validator import Validator

LINE = "=" * 78


# =====================================================================
#  Affichage d'un bloc (hash complet + hash précédent)
# =====================================================================
def format_block(b, bc, round_=None) -> str:
    """Bloc en clair : on voit le hash du bloc ET le hash du bloc précédent, en entier."""
    title = f" BLOC #{b.number}" + ("  (GENESIS)" if b.number == 0 else "")
    out = [LINE, title, LINE]
    out.append(f" hash            : {b.hash}")
    if b.number == 0:
        out.append(f" hash précédent  : {b.previous_hash}   (Genesis : aucun parent)")
    else:
        out.append(f" hash précédent  : {b.previous_hash}   (= hash du bloc #{b.number - 1})")
    out.append(f" racine Merkle   : {b.merkle_root}")
    out.append(f" horodatage      : {b.timestamp}")
    if b.number == 0:
        out.append(f" Chain ID        : {b.extra_data.get('chain_id')}")
        for v in b.extra_data.get("validators", []):
            out.append(f" validateur      : {v['id']}  {v['address']}")
    else:
        rnd = f" (tour {round_})" if round_ else ""
        n_ok = bc.count_valid_accept_votes(b)
        out.append(f" proposeur       : {b.validator_id}{rnd}")
        out.append(f" votes signés    : {n_ok} 'accept' valides / quorum {bc.quorum()}")
        out.append(f" transactions    : {len(b.transactions)}")
        for tx in b.transactions:
            out.append(f"    - {tx.tx_id[:8]}…  {tx.developer} | {tx.project} | {tx.project_type} | {tx.cid}")
    return "\n".join(out)


# =====================================================================
#  Nœud : production automatique des blocs
# =====================================================================
def build_validators(count, faulty=0, offline=0) -> list:
    """validator-1 … validator-N avec leurs clés. Les `faulty` premiers sont défaillants,
    les `offline` derniers hors ligne."""
    vals = [Validator(vid, keys) for vid, keys in storage.get_or_create_validator_keys(count)]
    for v in vals[:faulty]:
        v.faulty = True
    for v in (vals[count - offline:] if offline else []):
        v.online = False
    return vals


def sleep_interruptible(stop: threading.Event, seconds: float) -> bool:
    """Attend `seconds` par petites tranches de 0,2 s pour réagir vite à CTRL+C. True si arrêt demandé."""
    waited = 0.0
    while waited < seconds:
        if stop.wait(min(0.2, seconds - waited)):
            return True
        waited += 0.2
    return stop.is_set()


def prepare_chain(validator_count, faulty, offline, out=print):
    """Restaure la chaîne depuis data/blockchain.json, ou crée le Genesis au premier démarrage.
    Retourne (blockchain, validateurs)."""
    bc = storage.load_chain()
    if bc is None:
        validators = build_validators(validator_count or config.VALIDATOR_COUNT, faulty, offline)
        bc = Blockchain.create([v.info() for v in validators])
        storage.save_chain(bc)
        out("Premier démarrage : création du Genesis Block")
        out(format_block(bc.last_block, bc))
        return bc, validators

    ok, msg = bc.is_chain_valid(storage.load_registry())
    if not ok:
        raise RuntimeError(f"Chaîne corrompue, démarrage refusé : {msg}")
    genesis_validators = bc.genesis_validators()
    if validator_count and validator_count != len(genesis_validators):
        out(f"(--validators ignoré : le Genesis de cette chaîne définit {len(genesis_validators)} validateurs)")
    validators = build_validators(len(genesis_validators), faulty, offline)
    if [v.info() for v in validators] != genesis_validators:
        raise RuntimeError("les clés des validateurs ne correspondent pas au Genesis (fais :  py main.py reset --yes)")
    out(f"Restauration : {len(bc)} blocs chargés et vérifiés. Dernier bloc : #{bc.last_block.number}")
    out(f"   hash du dernier bloc : {bc.last_block.hash}")
    return bc, validators


def run_node(stop: threading.Event, interval=None, validator_count=None, faulty=0, offline=0,
             max_blocks=None, out=print) -> list:
    """Boucle de production : toutes les `interval` secondes, un tour de consensus.
    S'arrête proprement quand `stop` est activé (CTRL+C) ou après `max_blocks` blocs."""
    interval = config.BLOCK_INTERVAL if interval is None else interval
    if interval < config.MIN_BLOCK_INTERVAL:
        raise ValueError(f"intervalle minimum : {config.MIN_BLOCK_INTERVAL} s (pas de production sans limite de vitesse)")
    bc, validators = prepare_chain(validator_count, faulty, offline, out)
    consensus = Consensus(validators)

    out(f"\nChain ID {config.CHAIN_ID} | {len(validators)} validateurs ({len(consensus.online_validators())} en ligne) | "
        f"quorum {consensus.quorum} | un bloc toutes les {interval:g} s | CTRL+C pour arrêter")
    out("(Consensus pédagogique inspiré de QBFT : simulation, pas une implémentation officielle)\n")

    results, produced = [], 0
    while not stop.is_set():
        if sleep_interruptible(stop, interval):
            break
        bc.pending = storage.load_pending()                    # transactions ajoutées par `add-transaction`
        result = consensus.produce_block(bc, storage.load_registry())
        results.append(result)

        for tx, why in result.rejected_txs:                    # transactions invalides : écartées définitivement
            out(f"  ✗ transaction {tx.tx_id[:8]}… rejetée : {why}")
        storage.remove_pending([tx.tx_id for tx, _ in result.rejected_txs])

        if result.accepted:
            storage.save_chain(bc)                             # persistance AVANT de vider la file
            storage.remove_pending([tx.tx_id for tx in result.block.transactions])
            out(format_block(result.block, bc, result.round) + "\n")
            produced += 1
            if max_blocks and produced >= max_blocks:
                break
        else:
            out(f"[REJET] aucun bloc : {result.reason}")
    out("Arrêt propre de DevChain. Historique sauvegardé dans data/blockchain.json")
    return results


# =====================================================================
#  Commandes
# =====================================================================
def need_chain() -> Blockchain:
    try:
        bc = storage.load_chain()
    except RuntimeError as e:
        sys.exit(f"Erreur : {e}")
    if bc is None:
        sys.exit("Aucune blockchain trouvée. Lance d'abord :  py main.py start")
    return bc


def cmd_start(a):
    stop = threading.Event()
    signal.signal(signal.SIGINT, lambda *_: stop.set())        # CTRL+C -> arrêt propre
    try:
        run_node(stop, a.interval, a.validators, a.faulty, a.offline)
    except (ValueError, RuntimeError) as e:
        sys.exit(f"Erreur : {e}")


def cmd_add_transaction(a):
    dev = a.developer or "Developer_001"
    project = a.project or random.choice(["Portfolio", "Blog", "Boutique", "API-REST", "Dashboard"])
    ptype = a.type or random.choice(["React", "Vue", "Angular", "Next.js", "Node.js"])
    cid = a.cid or "bafybei" + "".join(random.choices("abcdefghijklmnopqrstuvwxyz234567", k=40))
    wallet = storage.get_or_create_wallet(dev)                  # paire de clés Ed25519 du développeur
    tx = Transaction(dev, project, ptype, cid, address=wallet["address"], public_key=wallet["public_key"])
    tx.sign(wallet["private_key"])                              # signature avec SA clé privée
    storage.add_pending(tx)
    print(f"Transaction ajoutée à la file d'attente : {tx.tx_id}")
    print(f"  {dev} ({tx.address}) | {project} | {ptype} | {cid}")
    print(f"  signature Ed25519 : {tx.signature[:32]}…")
    print("Elle sera intégrée au prochain bloc produit (si `py main.py start` tourne).")


def cmd_show_blocks(a):
    bc = need_chain()
    for b in bc.chain:
        if a.short:
            print(f"#{b.number:<4} hash={b.hash[:16]}…  précédent={b.previous_hash[:16]}…  "
                  f"proposeur={b.validator_id:<12} tx={len(b.transactions)}")
        else:
            print(format_block(b, bc))
            if b.number < len(bc) - 1:
                print("        |  le hash ci-dessus devient le « hash précédent » du bloc suivant")
                print("        v")


def cmd_show_block(a):
    b = need_chain().get_block(a.number)
    if b is None:
        sys.exit(f"Bloc #{a.number} introuvable.")
    print(json.dumps(b.to_dict(), indent=2, ensure_ascii=False))


def cmd_show_transactions(a):
    bc = need_chain()
    pending = storage.load_pending()
    if not a.pending:
        print(f"== Transactions confirmées ({len(bc.all_transactions())}) ==")
        for num, tx in bc.all_transactions():
            print(f"bloc #{num:<4} {tx.tx_id[:8]}…  {tx.developer} | {tx.project} | {tx.project_type} | {tx.cid}")
    print(f"== Transactions en attente ({len(pending)}) ==")
    for tx in pending:
        print(f"          {tx.tx_id[:8]}…  {tx.developer} | {tx.project} | {tx.project_type} | {tx.cid}")


def cmd_count(a):
    bc = need_chain()
    print(f"Nombre de blocs : {len(bc)} (dernier numéro : #{bc.last_block.number})")
    print(f"Transactions confirmées : {len(bc.all_transactions())} | en attente : {len(storage.load_pending())}")


def cmd_last_hash(a):
    print(need_chain().last_block.hash)


def cmd_verify(a):
    bc = need_chain()
    if a.details:
        print("Chaînage (chaque « hash précédent » doit égaler le hash du bloc d'avant) :")
        for i in range(1, len(bc)):
            same = bc.chain[i].previous_hash == bc.chain[i - 1].hash
            print(f"  bloc #{i}.previous_hash == bloc #{i - 1}.hash : {'✔' if same else '✘'}")
    ok, msg = bc.is_chain_valid(storage.load_registry())
    print(("✔ " if ok else "✘ ") + msg)
    sys.exit(0 if ok else 1)


def cmd_show_validators(a):
    bc = need_chain()
    vals = bc.genesis_validators()
    n = len(vals)
    print(f"Validateurs (définis dans le Genesis) : {n} | quorum = {bc.quorum()} votes | "
          f"tolérance = {config.max_faulty(n)} défaillant(s)")
    stats = {v["id"]: {"accept": 0, "reject": 0, "proposed": 0} for v in vals}
    for b in bc.chain[1:]:
        if b.validator_id in stats:
            stats[b.validator_id]["proposed"] += 1
        for v in b.votes:
            if v["validator"] in stats:
                stats[v["validator"]][v["vote"]] += 1
    print(f"\n{'validateur':<14}{'adresse':<44}{'proposés':>9}{'accept':>8}{'reject':>8}")
    for v in vals:
        s = stats[v["id"]]
        print(f"{v['id']:<14}{v['address']:<44}{s['proposed']:>9}{s['accept']:>8}{s['reject']:>8}")
    blocks = [bc.get_block(a.block)] if a.block is not None else bc.chain[1:][-a.last:]
    print("\nVotes par bloc (signatures Ed25519) :")
    for b in blocks:
        if b is None:
            sys.exit(f"Bloc #{a.block} introuvable.")
        if b.number == 0:
            print("  Bloc #0 (Genesis) : aucun vote")
            continue
        print(f"  Bloc #{b.number} (proposé par {b.validator_id}) :")
        for v in b.votes:
            print(f"     {v['validator']:<14} {v['vote']:<7} {v['reason']:<28} sig={v['signature'][:16]}…")


def cmd_simulate_fraud(a):
    """DÉMO : falsifie directement le fichier JSON, comme le ferait un attaquant. Arrête le nœud avant."""
    path = config.data_path("blockchain.json")
    if not os.path.exists(path):
        sys.exit("Aucune blockchain trouvée.")
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    if not 1 <= a.block < len(data["blocks"]):
        sys.exit("Numéro de bloc invalide (1 à dernier).")
    blk = data["blocks"][a.block]
    if blk["transactions"]:
        blk["transactions"][0]["project"] = "PROJET-FALSIFIE"
        what = "le nom du projet de la 1re transaction"
    else:
        blk["validator_id"] = "pirate"
        what = "le champ validator_id (bloc vide)"
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    print(f"Fraude simulée : {what} du bloc #{a.block} a été modifié.")
    print("Lance maintenant :  py main.py verify --details")


def cmd_reset(a):
    if not a.yes:
        sys.exit("Ceci supprime toute la blockchain et les clés. Relance avec --yes pour confirmer.")
    for name in ("blockchain.json", "pending.json", "developers.json", "registry.json", "wallets.json",
                 "validators.json", "devchain.lock"):
        p = config.data_path(name)
        if os.path.exists(p):
            os.remove(p)
    print("Données supprimées.")


def make_parser():
    p = argparse.ArgumentParser(prog="main.py", description="DevChain : simulation de blockchain privée")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("start", help="démarre DevChain (un bloc toutes les N secondes, CTRL+C pour arrêter)")
    s.add_argument("--interval", type=float, default=config.BLOCK_INTERVAL, help="secondes entre deux blocs (défaut 5)")
    s.add_argument("--validators", type=int, default=None, help="nombre de validateurs à la CRÉATION de la chaîne (défaut 4)")
    s.add_argument("--faulty", type=int, default=0, help="nb de validateurs défaillants (démo du seuil de votes)")
    s.add_argument("--offline", type=int, default=0, help="nb de validateurs hors ligne (démo de panne)")
    s.set_defaults(func=cmd_start)

    s = sub.add_parser("add-transaction", help="ajoute une transaction signée à la file d'attente")
    s.add_argument("--developer"); s.add_argument("--project"); s.add_argument("--type"); s.add_argument("--cid")
    s.set_defaults(func=cmd_add_transaction)

    s = sub.add_parser("show-blocks", help="affiche tous les blocs (hash et hash précédent complets)")
    s.add_argument("--short", action="store_true", help="une ligne par bloc"); s.set_defaults(func=cmd_show_blocks)
    s = sub.add_parser("show-block", help="détail JSON d'un bloc"); s.add_argument("number", type=int); s.set_defaults(func=cmd_show_block)
    s = sub.add_parser("show-transactions", help="transactions confirmées et en attente")
    s.add_argument("--pending", action="store_true", help="seulement celles en attente"); s.set_defaults(func=cmd_show_transactions)
    sub.add_parser("count", help="nombre de blocs").set_defaults(func=cmd_count)
    sub.add_parser("last-hash", help="hash du dernier bloc").set_defaults(func=cmd_last_hash)
    s = sub.add_parser("verify", help="vérifie l'intégrité de toute la chaîne")
    s.add_argument("--details", action="store_true", help="affiche chaque lien hash précédent / hash"); s.set_defaults(func=cmd_verify)
    s = sub.add_parser("show-validators", help="validateurs et leurs votes")
    s.add_argument("--block", type=int, help="votes d'un bloc précis")
    s.add_argument("--last", type=int, default=5, help="votes des N derniers blocs (défaut 5)")
    s.set_defaults(func=cmd_show_validators)
    s = sub.add_parser("simulate-fraud", help="DÉMO : falsifie un bloc dans le fichier JSON")
    s.add_argument("--block", type=int, default=1); s.set_defaults(func=cmd_simulate_fraud)
    s = sub.add_parser("reset", help="supprime toutes les données"); s.add_argument("--yes", action="store_true"); s.set_defaults(func=cmd_reset)
    return p


if __name__ == "__main__":
    args = make_parser().parse_args()
    args.func(args)
