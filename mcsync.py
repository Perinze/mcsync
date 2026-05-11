#!/usr/bin/env python3
"""
mcsync - Minecraft save file auto-sync tool.
Supports Linux, macOS, and Windows. Zero external dependencies.
"""

import argparse
import hashlib
import json
import logging
import os
import shutil
import sys
import time
from pathlib import Path

log = logging.getLogger("mcsync")


def setup_logging(verbose: bool):
    level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )


def load_config(path: str) -> list[dict]:
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    entries = data.get("entries", [])
    if not entries:
        log.warning("No entries found in config")
    return entries


def fingerprint_dir(dir_path: str) -> str:
    """Compute a deterministic SHA256 fingerprint of a directory's contents."""
    if not os.path.isdir(dir_path):
        raise FileNotFoundError(f"Directory not found: {dir_path}")
    hasher = hashlib.sha256()
    for root, dirs, files in os.walk(dir_path):
        dirs.sort()
        files.sort()
        for fname in files:
            fpath = os.path.join(root, fname)
            rel = os.path.relpath(fpath, dir_path).replace("\\", "/")
            hasher.update(rel.encode("utf-8"))
            hasher.update(b"\0")
            with open(fpath, "rb") as f:
                for chunk in iter(lambda: f.read(65536), b""):
                    hasher.update(chunk)
            hasher.update(b"\0")
    return hasher.hexdigest()


def max_mtime(dir_path: str) -> float:
    """Get the maximum modification time (in seconds since epoch) in a directory."""
    max_t = 0.0
    for root, dirs, files in os.walk(dir_path):
        for name in files + dirs:
            p = os.path.join(root, name)
            try:
                t = os.path.getmtime(p)
                if t > max_t:
                    max_t = t
            except OSError:
                pass
    return max_t


def _needs_copy(src: str, dst: str) -> bool:
    """Quick check: compare size and mtime. Re-hash only if ambiguous."""
    if not os.path.exists(dst):
        return True
    try:
        if os.path.getsize(src) != os.path.getsize(dst):
            return True
        if int(os.path.getmtime(src)) != int(os.path.getmtime(dst)):
            return True
    except OSError:
        return True

    # Same size and mtime, but verify content with sha256
    h_src = sha256_file(src)
    h_dst = sha256_file(dst)
    return h_src != h_dst


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def sync_dirs(source: str, target: str):
    """Mirror source into target (source -> target). Deletes extra files in target."""
    log.info("Syncing: %s -> %s", source, target)

    # Copy new and updated files from source to target
    for root, dirs, files in os.walk(source):
        dirs.sort()
        files.sort()
        rel = os.path.relpath(root, source)
        target_root = os.path.join(target, rel) if rel != "." else target
        os.makedirs(target_root, exist_ok=True)
        for fname in files:
            src_file = os.path.join(root, fname)
            dst_file = os.path.join(target_root, fname)
            try:
                if _needs_copy(src_file, dst_file):
                    shutil.copy2(src_file, dst_file)
            except OSError as e:
                log.error("Failed to copy %s: %s", src_file, e)

    # Remove files and dirs in target that are not in source
    for root, dirs, files in os.walk(target, topdown=False):
        dirs.sort()
        files.sort()
        rel = os.path.relpath(root, target)
        source_root = os.path.join(source, rel) if rel != "." else source
        for fname in files:
            dst_file = os.path.join(root, fname)
            src_file = os.path.join(source_root, fname)
            if not os.path.exists(src_file):
                log.info("Removing: %s", dst_file)
                os.remove(dst_file)
        for dname in dirs:
            dst_dir = os.path.join(root, dname)
            src_dir = os.path.join(source_root, dname)
            if not os.path.exists(src_dir):
                log.info("Removing dir: %s", dst_dir)
                shutil.rmtree(dst_dir)

    log.info("Sync complete: %s -> %s", source, target)


def process_entry(entry: dict, dry_run: bool):
    name = entry.get("name", "unnamed")
    save_path = os.path.expanduser(entry["save_path"])
    sync_dir = os.path.expanduser(entry["sync_dir"])

    log.info("Processing [%s]: save=%s, sync=%s", name, save_path, sync_dir)

    if not os.path.isdir(save_path):
        log.error("Save path does not exist: %s. Skipping.", save_path)
        return
    if not os.path.isdir(sync_dir):
        log.info("Sync dir does not exist, creating: %s", sync_dir)
        os.makedirs(sync_dir, exist_ok=True)

    log.debug("Computing fingerprint for save_path...")
    fp_save = fingerprint_dir(save_path)
    log.debug("Save  fingerprint: %s", fp_save)

    log.debug("Computing fingerprint for sync_dir...")
    fp_sync = fingerprint_dir(sync_dir)
    log.debug("Sync  fingerprint: %s", fp_sync)

    if fp_save == fp_sync:
        log.info("[%s] Already in sync. Skipping.", name)
        return

    m_save = max_mtime(save_path)
    m_sync = max_mtime(sync_dir)
    log.info("[%s] mtime — save: %s, sync: %s", name,
             time.ctime(m_save) if m_save else "n/a",
             time.ctime(m_sync) if m_sync else "n/a")

    if m_save > m_sync:
        direction = "save -> sync"
        if dry_run:
            log.info("[%s] DRY RUN: would sync save -> sync_dir", name)
        else:
            sync_dirs(save_path, sync_dir)
    elif m_sync > m_save:
        direction = "sync -> save"
        if dry_run:
            log.info("[%s] DRY RUN: would sync sync_dir -> save", name)
        else:
            sync_dirs(sync_dir, save_path)
    else:
        log.warning("[%s] Content differs but mtime is identical. "
                    "Skipping to avoid data loss.", name)
        direction = "skipped"

    log.info("[%s] Direction: %s", name, direction)


def main():
    parser = argparse.ArgumentParser(description="Minecraft save auto-sync tool")
    default_config = os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "config.json"
    )
    parser.add_argument(
        "-c", "--config",
        default=default_config,
        help="Path to config JSON (default: ./config.json)",
    )
    parser.add_argument(
        "-e", "--entry",
        default=None,
        help="Process only the named entry",
    )
    parser.add_argument(
        "-n", "--dry-run",
        action="store_true",
        help="Show what would be done without actually syncing",
    )
    parser.add_argument(
        "-v", "--verbose",
        action="store_true",
        help="Verbose debug output",
    )
    args = parser.parse_args()

    setup_logging(args.verbose)

    if not os.path.isfile(args.config):
        log.error("Config file not found: %s", args.config)
        sys.exit(1)

    entries = load_config(args.config)

    if args.entry:
        entries = [e for e in entries if e.get("name") == args.entry]
        if not entries:
            log.error("Entry not found: %s", args.entry)
            sys.exit(1)

    for entry in entries:
        process_entry(entry, args.dry_run)


if __name__ == "__main__":
    main()
