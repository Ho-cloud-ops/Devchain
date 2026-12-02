"""Persistance JSON. Fichiers dans data/ :
  blockchain.json : les blocs (écrit par le nœud)
  pending.json    : transactions en attente (écrit par `add-transaction`, lu par le nœud)
  registry.json   : registre PUBLIC des développeurs {nom: adresse + clé publique}
  wallets.json    : clés PRIVÉES des développeurs (en vrai, chacun garde la sienne chez lui)
  validators.json : paires de clés des validateurs (simulation : en vrai, chaque nœud garde la sienne)
Les écritures sont ATOMIQUES (fichier temporaire + remplacement) : un lecteur ne voit jamais un fichier à moitié écrit."""
import json
import os
import time
from contextlib import contextmanager

import config
import crypto
from blockchain import Blockchain
from transaction import Transaction

FORMAT_VERSION = 2


def _read_json(path, default):
    if not os.path.exists(path):
        return default
    for attempt in range(5):                 # réessais : Windows peut verrouiller brièvement le fichier
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except (PermissionError, json.JSONDecodeError):
            if attempt == 4:
                raise
            time.sleep(0.05)


def _write_json(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=2, ensure_ascii=False)
    for attempt in range(5):
        try:
            os.replace(tmp, path)            # atomique
            return
        except PermissionError:
            if attempt == 4:
                raise
            time.sleep(0.05)


@contextmanager
def file_lock(timeout=5.0):
    """Verrou inter-processus simple : création exclusive d'un fichier .lock."""
    os.makedirs(config.DATA_DIR, exist_ok=True)
    lock = config.data_path("devchain.lock")
    deadline = time.time() + timeout
    while True:
        try:
            fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.close(fd)
            break
        except FileExistsError:
            try:
                if time.time() - os.path.getmtime(lock) > 10:   # verrou périmé (processus mort)
                    os.remove(lock)
                    continue
            except OSError:
                pass
            if time.time() > deadline:
                raise TimeoutError("verrou de fichier indisponible")
            time.sleep(0.05)
    try:
        yield
    finally:
        try:
            os.remove(lock)
        except OSError:
            pass


# ---------- blockchain ----------
def save_chain(bc: Blockchain) -> None:
    _write_json(config.data_path("blockchain.json"),
                {"version": FORMAT_VERSION, "chain_id": config.CHAIN_ID, "blocks": bc.to_dicts()})


def load_chain():
    data = _read_json(config.data_path("blockchain.json"), None)
    if data is None:
        return None
    if data.get("version") != FORMAT_VERSION:
        raise RuntimeError("ancien format de données : lance d'abord  py main.py reset --yes")
    return Blockchain.from_dicts(data["blocks"])


# ---------- transactions en attente ----------
def load_pending() -> list:
    with file_lock():
        return [Transaction.from_dict(d) for d in _read_json(config.data_path("pending.json"), [])]


def add_pending(tx: Transaction) -> None:
    with file_lock():
        path = config.data_path("pending.json")
        items = _read_json(path, [])
        items.append(tx.to_dict())
        _write_json(path, items)


def remove_pending(tx_ids) -> None:
    ids = set(tx_ids)
    if not ids:
        return
    with file_lock():
        path = config.data_path("pending.json")
        _write_json(path, [d for d in _read_json(path, []) if d["tx_id"] not in ids])


# ---------- développeurs ----------
def load_registry() -> dict:
    """{nom du développeur: clé publique}  (registre public)."""
    with file_lock():
        return {name: e["public_key"] for name, e in _read_json(config.data_path("registry.json"), {}).items()}


def load_registry_full() -> dict:
    with file_lock():
        return _read_json(config.data_path("registry.json"), {})


def get_or_create_wallet(developer: str) -> dict:
    """Retourne {private_key, public_key, address} du développeur ; le crée au premier usage."""
    with file_lock():
        wpath, rpath = config.data_path("wallets.json"), config.data_path("registry.json")
        wallets, registry = _read_json(wpath, {}), _read_json(rpath, {})
        if developer not in wallets:
            wallets[developer] = crypto.generate_keypair()
            registry[developer] = {"address": wallets[developer]["address"],
                                   "public_key": wallets[developer]["public_key"]}
            _write_json(wpath, wallets)
            _write_json(rpath, registry)
        return wallets[developer]


# ---------- validateurs ----------
def get_or_create_validator_keys(count: int) -> list:
    """Retourne les paires de clés de validator-1 … validator-N (les crée si nécessaire)."""
    with file_lock():
        path = config.data_path("validators.json")
        keys = _read_json(path, {})
        changed = False
        for i in range(1, count + 1):
            if f"validator-{i}" not in keys:
                keys[f"validator-{i}"] = crypto.generate_keypair()
                changed = True
        if changed:
            _write_json(path, keys)
        return [(f"validator-{i}", keys[f"validator-{i}"]) for i in range(1, count + 1)]
