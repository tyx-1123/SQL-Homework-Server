"""Verify a local backup. Optional Windows drill uses a new, network-disabled data directory."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory
from time import sleep
from uuid import uuid4
from zipfile import ZipFile


def verify(folder):
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    files = {p.name for p in folder.iterdir() if p.name != "manifest.json"}
    if not files or files != set(manifest):
        raise ValueError("Backup file list mismatch")
    sql = []
    for name, digest in manifest.items():
        path = folder / name
        if path.is_symlink() or path.resolve().parent != folder.resolve() or not path.is_file():
            raise ValueError("Invalid backup entry")
        with path.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
                raise ValueError("Backup checksum mismatch")
        if name == "uploads.zip":
            with ZipFile(path) as archive:
                if archive.testzip():
                    raise ValueError("Unreadable upload")
                print("Validated uploads:", len(archive.infolist()))
        elif re.fullmatch(r"[A-Za-z0-9_]+\.sql", name) and path.stat().st_size:
            sql.append(path)
        else:
            raise ValueError("Unexpected backup entry")
    if not sql:
        raise ValueError("No database dumps")
    print("Validated SHA-256 checksums:", len(files))
    return sql


def drill(dumps):
    if os.name != "nt":
        raise RuntimeError("Restore drill requires Windows MySQL shared memory")
    server = shutil.which("mysqld")
    client = shutil.which("mysql")
    if not server or not client:
        raise RuntimeError("MySQL Server and client must be in PATH")
    nonce = "SQLHW_" + uuid4().hex
    env = {k: v for k, v in os.environ.items() if not k.startswith("MYSQL")}
    options = dict(env=env, creationflags=subprocess.CREATE_NO_WINDOW, stderr=subprocess.DEVNULL)
    with TemporaryDirectory(prefix="sqlhw-restore-") as folder:
        data = Path(folder) / "data"
        command = [server, "--no-defaults", "--datadir=" + str(data), "--skip-networking",
                   "--mysqlx=OFF", "--secure-file-priv=NULL"]
        subprocess.run(command + ["--initialize-insecure"], check=True, timeout=120, **options)
        process = subprocess.Popen(command + ["--shared-memory", "--shared-memory-base-name=" + nonce],
                                   stdout=subprocess.DEVNULL, **options)

        def query(*args, **kwargs):
            return subprocess.run([client, "--no-defaults", "--protocol=MEMORY",
                                   "--shared-memory-base-name=" + nonce, "-uroot", "-BN",
                                   "--default-character-set=utf8mb4", "--max-allowed-packet=256M", *args],
                                  stdout=subprocess.PIPE, timeout=300, **kwargs, **options)

        try:
            for _ in range(100):
                if process.poll() is not None:
                    raise RuntimeError("Temporary instance exited")
                check = query("-e", "SELECT @@datadir, @@skip_networking")
                if check.returncode == 0:
                    path, offline = check.stdout.decode().strip().split("\t")
                    if offline != "1" or not data.samefile(Path(path.replace("\\\\", "\\"))):
                        raise RuntimeError("Temporary instance identity mismatch")
                    break
                sleep(0.2)
            else:
                raise RuntimeError("Temporary instance did not start")
            tables = 0
            for dump in dumps:
                query("-e", f"CREATE DATABASE \x60{dump.stem}\x60 CHARACTER SET utf8mb4", check=True)
                with dump.open("rb") as sql:
                    query(dump.stem, stdin=sql, check=True)
                tables += len(query(dump.stem, "-e", "SHOW TABLES", check=True).stdout.splitlines())
            if not tables:
                raise ValueError("Restored database is empty")
            print("Isolated restore OK. Databases:", len(dumps), "tables:", tables)
            query("-e", "SHUTDOWN")
            process.wait(timeout=30)
        finally:
            if process.poll() is None:
                process.terminate()
                process.wait(timeout=30)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    parser.add_argument("--drill", action="store_true")
    args = parser.parse_args()
    dumps = verify(args.folder)
    if args.drill:
        drill(dumps)
