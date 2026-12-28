"""Tests for server-side profiles and password auth."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from aiohttp.test_utils import AioHTTPTestCase

from assistant.config import Config
from assistant.profiles import ProfileStore, hash_password, verify_password
from assistant.server import AssistantApp

REPO_ROOT = Path(__file__).resolve().parent.parent


class TestProfileStore(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.store = ProfileStore(Path(self._tmp.name) / "profiles.db")
        self.store.open()

    def tearDown(self) -> None:
        self.store.close()
        self._tmp.cleanup()

    def test_default_profile_exists(self) -> None:
        profiles = self.store.list()
        self.assertEqual(len(profiles), 1)
        self.assertTrue(profiles[0].active)
        self.assertFalse(profiles[0].has_password)
        self.assertFalse(profiles[0].locked)

    def test_create_and_activate(self) -> None:
        second = self.store.create("Work")
        self.assertFalse(second.active)
        self.store.activate(second.id)
        self.assertEqual(self.store.active().id, second.id)  # type: ignore[union-attr]
        self.assertEqual(len(self.store.list()), 2)

    def test_delete_keeps_one_profile(self) -> None:
        only = self.store.list()[0]
        self.assertFalse(self.store.delete(only.id))
        second = self.store.create("Two")
        self.assertTrue(self.store.delete(second.id))
        self.assertEqual(len(self.store.list()), 1)

    def test_password_lock_unlock(self) -> None:
        pid = self.store.list()[0].id
        self.assertTrue(self.store.set_password(pid, "hunter2"))
        prof = self.store.get(pid)
        self.assertTrue(prof.has_password)
        self.assertTrue(prof.locked)
        self.assertIsNone(self.store.unlock(pid, "wrong"))
        token = self.store.unlock(pid, "hunter2")
        self.assertIsNotNone(token)
        self.assertFalse(self.store.is_locked(pid))
        self.assertTrue(self.store.check_token(pid, token or ""))
        self.store.lock(pid)
        self.assertTrue(self.store.is_locked(pid))
        self.assertFalse(self.store.check_token(pid, token or ""))

    def test_clear_password(self) -> None:
        pid = self.store.list()[0].id
        self.store.set_password(pid, "pw12")
        self.store.clear_password(pid)
        self.assertFalse(self.store.get(pid).has_password)  # type: ignore[union-attr]

    def test_hash_is_salted_and_verifies(self) -> None:
        a = hash_password("secret")
        b = hash_password("secret")
        self.assertNotEqual(a, b)
        self.assertTrue(verify_password("secret", a))
        self.assertFalse(verify_password("nope", a))
        self.assertFalse(verify_password("secret", "garbage"))


class TestProfileEndpoints(AioHTTPTestCase):
    async def get_application(self):
        self._tmp = tempfile.TemporaryDirectory()
        cfg = Config(host="127.0.0.1", port=8080, data_dir=Path(self._tmp.name), web_dir=REPO_ROOT / "web")
        self._app = AssistantApp(cfg)
        return self._app.web_app

    async def tearDownAsync(self) -> None:
        await super().tearDownAsync()
        self._tmp.cleanup()

    async def test_list_and_create(self) -> None:
        r = await self.client.get("/api/profiles")
        data = await r.json()
        self.assertEqual(len(data["profiles"]), 1)
        self.assertEqual(data["active"], data["profiles"][0]["id"])

        r2 = await self.client.post("/api/profiles", json={"name": "Work"})
        self.assertEqual(r2.status, 201)
        created = await r2.json()
        self.assertEqual(created["name"], "Work")

    async def test_password_flow(self) -> None:
        listing = await (await self.client.get("/api/profiles")).json()
        pid = listing["profiles"][0]["id"]

        r = await self.client.post(f"/api/profiles/{pid}/password", json={"password": "hunter2"})
        self.assertEqual(r.status, 200)

        bad = await self.client.post(f"/api/profiles/{pid}/unlock", json={"password": "wrong"})
        self.assertEqual(bad.status, 401)

        good = await self.client.post(f"/api/profiles/{pid}/unlock", json={"password": "hunter2"})
        self.assertEqual(good.status, 200)
        token = (await good.json())["token"]

        # the profile is no longer locked, so activating it works
        act = await self.client.post(f"/api/profiles/{pid}/activate", headers={"X-Profile-Token": token})
        self.assertEqual(act.status, 200)

        lock = await self.client.post(f"/api/profiles/{pid}/lock")
        self.assertEqual(lock.status, 200)
        self.assertTrue((await lock.json())["locked"])

        # after locking, activating without a token is refused
        denied = await self.client.post(f"/api/profiles/{pid}/activate")
        self.assertEqual(denied.status, 403)

    async def test_weak_password_rejected(self) -> None:
        listing = await (await self.client.get("/api/profiles")).json()
        pid = listing["profiles"][0]["id"]
        r = await self.client.post(f"/api/profiles/{pid}/password", json={"password": "ab"})
        self.assertEqual(r.status, 400)

    async def test_delete_last_profile_conflict(self) -> None:
        listing = await (await self.client.get("/api/profiles")).json()
        pid = listing["profiles"][0]["id"]
        r = await self.client.delete(f"/api/profiles/{pid}")
        self.assertEqual(r.status, 409)


if __name__ == "__main__":
    unittest.main()
