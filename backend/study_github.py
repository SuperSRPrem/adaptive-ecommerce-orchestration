"""JSON persistence using GitHub Contents API optimistic concurrency.

Only a dedicated private repository is supported. A transaction is acknowledged
only after GitHub accepts its replacement blob. No local fallback.
"""
import base64
from contextlib import contextmanager
from functools import wraps
import json
import random
import re
import sqlite3
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

MAX_BYTES = 20 * 1024 * 1024
TABLES = {"study_configuration", "study_allocations", "experiment_sessions",
          "experiment_tasks", "experiment_submissions"}


class StorageError(RuntimeError):
    """Safe, credential-free error suitable for API responses."""


class StorageConflict(StorageError):
    pass


def retry_conflicts(fn):
    @wraps(fn)
    def wrapped(*args, **kwargs):
        for attempt in range(10):
            try:
                return fn(*args, **kwargs)
            except StorageConflict:
                if attempt == 9:
                    raise StorageError("Storage is busy; please retry.") from None
                time.sleep(random.uniform(0.04, 0.12) * (attempt + 1))
    return wrapped


class GitHubStorage:
    def __init__(self, repo, token):
        if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo):
            raise RuntimeError("GITHUB_STORAGE_REPO must be owner/repository.")
        self.repo = repo
        self._token = token
        self._base = "https://api.github.com/repos/" + repo
        self._initialized = False

    def _request(self, method, path, body=None, *, allowed=()):
        req = Request(self._base + path,
                      data=json.dumps(body).encode() if body is not None else None,
                      headers={"Authorization": "Bearer " + self._token,
                               "Accept": "application/vnd.github.object+json" if method == "GET" and path.startswith("/contents/") else "application/vnd.github+json",
                               "Content-Type": "application/json",
                               "X-GitHub-Api-Version": "2022-11-28",
                               "User-Agent": "searchlab-study"}, method=method)
        try:
            with urlopen(req, timeout=15) as resp:
                return resp.status, json.load(resp)
        except HTTPError as exc:
            if exc.code in allowed:
                return exc.code, {}
            raise StorageError(f"GitHub storage returned HTTP {exc.code}; please retry or contact the researcher.") from None
        except (URLError, OSError, ValueError):
            raise StorageError("GitHub storage is unavailable; please retry.") from None

    def verify_repo(self):
        _, repo = self._request("GET", "")
        if not repo.get("private") or repo.get("default_branch") != "main":
            raise StorageError("Use a dedicated private storage repository with main as its default branch.")

    def read(self):
        if not self._initialized:
            self.verify_repo()
        status, item = self._request("GET", "/contents/study.json?ref=main", allowed=(404,))
        if status == 404:
            if self._initialized:
                raise StorageError("Existing study storage is missing; contact the researcher.")
            self._request("GET", "/branches/main")
            return None, None
        if item.get("type") != "file" or not item.get("sha") or item.get("size", 0) > MAX_BYTES:
            raise StorageError("Invalid or oversized study storage file.")
        sha = item["sha"]
        # Contents API omits inline data above 1 MB. Fetch the immutable blob.
        if item.get("encoding") != "base64":
            _, item = self._request("GET", "/git/blobs/" + sha)
        try:
            if item.get("encoding") != "base64":
                raise ValueError
            raw = base64.b64decode("".join(item["content"].split()), validate=True)
            if len(raw) > MAX_BYTES:
                raise ValueError
            state = json.loads(raw)
            if state.get("format") != 1 or not isinstance(state.get("tables"), list):
                raise ValueError
        except (KeyError, TypeError, ValueError, AttributeError):
            raise StorageError("Invalid study storage file; contact the researcher.") from None
        self._initialized = True
        return sha, state

    def write(self, sha, state):
        raw = json.dumps(state, ensure_ascii=True, separators=(",", ":")).encode()
        if len(raw) > MAX_BYTES:
            raise StorageError("Study storage capacity reached; contact the researcher.")
        body = {"message": "Save study records", "branch": "main",
                "content": base64.b64encode(raw).decode("ascii")}
        if sha is not None:
            body["sha"] = sha
        status, _ = self._request("PUT", "/contents/study.json", body, allowed=(409, 422))
        if status == 409:
            raise StorageConflict("Concurrent study update.")
        if status == 422:
            # Some create races return 422 (missing SHA). Retry only if
            # the current blob really changed, not validation/rate errors.
            current, _ = self.read()
            if current != sha:
                raise StorageConflict("Concurrent study update.")
            raise StorageError("GitHub rejected the study update; please retry.")
        self._initialized = True


def github_storage(env):
    repo = env.get("GITHUB_STORAGE_REPO", "").strip()
    token = env.get("GITHUB_STORAGE_TOKEN", "").strip()
    if not repo and not token:
        return None
    if not repo or not token:
        raise RuntimeError("Set both GITHUB_STORAGE_REPO and GITHUB_STORAGE_TOKEN.")
    if env.get("EXPERIMENT_DATABASE_URL") or env.get("EXPERIMENT_DB_PATH"):
        raise RuntimeError("Unset other database settings when using GitHub storage.")
    return GitHubStorage(repo, token)


def snapshot(conn):
    tables = []
    for row in conn.execute("SELECT name, sql FROM sqlite_master WHERE type='table' AND name!='sqlite_sequence' ORDER BY name"):
        name = row["name"]
        if name not in TABLES:
            raise StorageError("Unexpected study table.")
        records = [dict(r) for r in conn.execute(f'SELECT * FROM "{name}" ORDER BY rowid')]
        tables.append({"name": name, "schema": row["sql"], "rows": records})
    return {"format": 1, "tables": tables}


def restore(conn, state):
    if state is None:
        return
    try:
        for table in state["tables"]:
            name = table["name"]
            if name not in TABLES or not table["schema"].startswith("CREATE TABLE"):
                raise ValueError
            conn.execute(table["schema"])
            cols = [r["name"] for r in conn.execute(f'PRAGMA table_info("{name}")')]
            if not cols or any(not re.fullmatch(r"[a-z_][a-z_0-9]*", c) for c in cols):
                raise ValueError
            quoted = ",".join(f'"{c}"' for c in cols)
            marks = ",".join("?" for _ in cols)
            conn.executemany(f'INSERT INTO "{name}" ({quoted}) VALUES ({marks})',
                             [[r[c] for c in cols] for r in table["rows"]])
        conn.commit()
    except (sqlite3.Error, TypeError, KeyError, ValueError, AttributeError):
        raise StorageError("Invalid stored study records; contact the researcher.") from None


@contextmanager
def connect_github(storage):
    sha, state = storage.read()
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    try:
        restore(conn, state)
        before = snapshot(conn)
        conn.execute("BEGIN IMMEDIATE")
        with conn:
            yield conn
        after = snapshot(conn)
        if before != after:
            storage.write(sha, after)
    finally:
        conn.close()
