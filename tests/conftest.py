"""Tests run a real server (uvicorn subprocess) on a throwaway SQLite DB and talk to it over HTTP and MCP,
the same way the organisers' hidden tests will."""
import asyncio
import os
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parent.parent
_DB = Path(tempfile.mkdtemp()) / "test.db"
os.environ["DATABASE_URL"] = f"sqlite:///{_DB}"  # before any app import


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="session")
def base_url():
    port = _free_port()
    env = {**os.environ, "DATABASE_URL": f"sqlite:///{_DB}", "SIM_SPEED": "1"}
    proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(port),
                             "--log-level", "warning"], cwd=ROOT, env=env)
    url = f"http://127.0.0.1:{port}"
    for _ in range(100):
        try:
            if httpx.get(url + "/healthz", timeout=1).status_code == 200:
                break
        except httpx.HTTPError:
            time.sleep(0.2)
    else:
        proc.kill()
        raise RuntimeError("server did not start")
    yield url
    proc.terminate()
    proc.wait(10)


@pytest.fixture
def new_token(base_url):
    def make(diet="veg", allergens=(), city="Bengaluru", budget=500):
        r = httpx.post(f"{base_url}/api/eval/token",
                       json={"diet": diet, "allergens": list(allergens), "city": city, "budget": budget})
        assert r.status_code == 200, r.text
        return r.json()["token"]
    return make


@pytest.fixture
def mcp_call(base_url):
    """mcp_call(token, [(tool, args), ...]) -> list of (ok, data). One MCP session per call list."""
    from app.mcp_client import connect

    def run(token, calls):
        async def go():
            out = []
            async with connect(f"{base_url}/mcp", token) as m:
                for name, args in calls:
                    out.append(await m.call(name, args))
            return out
        return asyncio.run(go())
    return run


def db():
    """Direct DB access for setting up edge cases (e.g. expiring a confirmation)."""
    from app.db import SessionLocal
    return SessionLocal()
