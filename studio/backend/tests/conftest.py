import os
import shutil
import tempfile

STORAGE = tempfile.mkdtemp(prefix="studio-test-storage-")
WORK = tempfile.mkdtemp(prefix="studio-test-work-")
os.environ.update({
    "STUDIO_RUNNER": "insecure-local",
    "STUDIO_ALLOW_INSECURE_RUNNER": "true",
    "STUDIO_JOBS_DIR": os.path.join(WORK, "jobs"),
    "STUDIO_TOOLCHAIN_ROOT": os.path.join(WORK, "toolchains"),
    "STUDIO_WORKER_ID": "test-worker",
    "STUDIO_ENVIRONMENT": "test",
    "STUDIO_DATABASE_URL": os.environ.get("STUDIO_TEST_DATABASE_URL",
                                          "postgresql+psycopg://postgres@127.0.0.1:5432/studio_test"),
    "STUDIO_REDIS_URL": os.environ.get("STUDIO_TEST_REDIS_URL", "redis://127.0.0.1:6379/15"),
    "STUDIO_STORAGE_BACKEND": "local",
    "STUDIO_STORAGE_LOCAL_DIR": STORAGE,
    "STUDIO_COOKIE_SECURE": "false",
    "STUDIO_PUBLIC_BASE_URL": "http://studio.test",
})

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

from studio.api import emailer  # noqa: E402
from studio.api.main import app  # noqa: E402
from studio.common import queue  # noqa: E402
from studio.common.db import Base, engine, init_db  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def database():
    Base.metadata.drop_all(engine())
    init_db()
    yield
    shutil.rmtree(STORAGE, ignore_errors=True)


@pytest.fixture(autouse=True)
def clean():
    with engine().begin() as connection:
        tables = ", ".join(table.name for table in reversed(Base.metadata.sorted_tables))
        connection.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))
    queue.client().flushdb()
    emailer.OUTBOX.clear()
    yield


class Browser:
    """A test client that keeps cookies and sends the CSRF header, like the web app does."""

    def __init__(self):
        self.client = TestClient(app)
        self.csrf = ""

    def request(self, method, url, **kwargs):
        headers = kwargs.pop("headers", {})
        if method not in ("GET", "HEAD") and self.csrf:
            headers.setdefault("X-CSRF-Token", self.csrf)
        return self.client.request(method, url, headers=headers, **kwargs)

    def get(self, url, **kwargs):
        return self.request("GET", url, **kwargs)

    def post(self, url, **kwargs):
        return self.request("POST", url, **kwargs)

    def put(self, url, **kwargs):
        return self.request("PUT", url, **kwargs)

    def delete(self, url, **kwargs):
        return self.request("DELETE", url, **kwargs)

    def register(self, email="ada@example.com", password="correct horse battery", verify=True):
        response = self.post("/api/auth/register", json={"email": email, "password": password})
        assert response.status_code == 201, response.text
        self.csrf = response.json()["csrf_token"]
        if verify:
            token = emailer.OUTBOX[-1]["body"].split("token=")[1].split()[0]
            assert self.post("/api/auth/verify-email", json={"token": token}).status_code == 200
        return response.json()["user"]


@pytest.fixture
def browser():
    return Browser()


@pytest.fixture
def make_browser():
    return Browser
