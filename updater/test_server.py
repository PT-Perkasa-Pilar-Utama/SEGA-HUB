import json
import subprocess
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from updater.server import UpdaterConfig, UpdaterService, make_handler


class UpdaterServiceTests(unittest.TestCase):
    def test_get_status_detects_newer_semver(self):
        cfg = UpdaterConfig()
        svc = UpdaterService(
            cfg,
            remote_fetcher=lambda image: {
                "image": image,
                "latest_version": "v0.2.0",
                "latest_digest": "sha256:abc",
            },
        )
        status = svc.get_status("sega", current_version="v0.1.0")
        self.assertTrue(status["update_available"])
        self.assertEqual(status["latest_version"], "v0.2.0")

    def test_get_status_up_to_date(self):
        cfg = UpdaterConfig()
        svc = UpdaterService(
            cfg,
            remote_fetcher=lambda image: {
                "image": image,
                "latest_version": "v0.1.0",
                "latest_digest": "sha256:abc",
            },
        )
        status = svc.get_status("bas-gateway", current_version="v0.1.0")
        self.assertFalse(status["update_available"])

    def test_rejects_disallowed_service(self):
        cfg = UpdaterConfig(allowed_services=("sega",))
        svc = UpdaterService(cfg)
        with self.assertRaises(ValueError):
            svc.get_status("postgres")
        with self.assertRaises(ValueError):
            svc.trigger_update("postgres")

    def test_trigger_update_runs_pull_and_up(self):
        commands = []

        def fake_runner(cmd):
            commands.append(cmd)
            return subprocess.CompletedProcess(cmd, 0, stdout="ok", stderr="")

        cfg = UpdaterConfig(compose_file="/compose/docker-compose.yml")
        svc = UpdaterService(cfg, runner=fake_runner)
        res = svc.trigger_update("sega", tag="latest", sync_recreate=True)
        self.assertEqual(res["status"], "redeploying")
        self.assertEqual(
            commands,
            [
                ["docker", "compose", "-f", "/compose/docker-compose.yml", "pull", "sega"],
                ["docker", "compose", "-f", "/compose/docker-compose.yml", "up", "-d", "--no-deps", "sega"],
            ],
        )

    def test_handler_fails_closed_without_token_and_rejects_oversized_body(self):
        cfg = UpdaterConfig()
        svc = UpdaterService(cfg)
        server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(svc, ""))
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                urllib.request.urlopen(f"http://127.0.0.1:{port}/v1/status?service=sega", timeout=3)
            self.assertEqual(ctx.exception.code, 401)
        finally:
            server.shutdown()
            server.server_close()

        server2 = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(svc, "secret-tok"))
        port2 = server2.server_address[1]
        thread2 = threading.Thread(target=server2.serve_forever, daemon=True)
        thread2.start()
        try:
            req = urllib.request.Request(
                f"http://127.0.0.1:{port2}/v1/update",
                data=b"x" * 70000,
                headers={"Authorization": "Bearer secret-tok", "Content-Type": "application/json"},
                method="POST",
            )
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                urllib.request.urlopen(req, timeout=3)
            self.assertEqual(ctx.exception.code, 413)
        finally:
            server2.shutdown()
            server2.server_close()


if __name__ == "__main__":
    unittest.main()
