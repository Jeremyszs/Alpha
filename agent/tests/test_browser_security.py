import base64
import hashlib
import hmac
import io
import json
import secrets
import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from websockets.datastructures import Headers
from websockets.http11 import Request

from deskai import config, native_host
from deskai.tools import browser


class BrowserSecurityTest(unittest.IsolatedAsyncioTestCase):
    async def test_click_confirmation_uses_inspected_dom(self):
        peer = browser.Bridge()
        peer.confirm = AsyncMock(return_value=False)
        metadata = {"ticket": "local-test", "label": "Delete account", "signals": "Delete account",
                    "type": "button", "autocomplete": "", "submits": False, "uncertain": False}
        with (patch.object(browser, "bridge", peer),
              patch.object(peer, "call", new=AsyncMock(return_value=metadata)) as call):
            result = await browser.browser_click(element=7, text="Help")
        self.assertIn("The user said no", result)
        peer.confirm.assert_awaited_once()
        self.assertIn("irreversible change", peer.confirm.await_args.args[0])
        call.assert_awaited_once()
        self.assertEqual(call.await_args.args, ("inspect",))

    async def test_normal_click_requires_confirmation_and_executes_the_inspected_ticket(self):
        peer = browser.Bridge()
        peer.confirm = AsyncMock(return_value=True)
        metadata = {"ticket": "local-test", "label": "Help", "signals": "Help",
                    "type": "button", "autocomplete": "", "submits": False, "uncertain": False}
        replies = [metadata, {"clicked": "Help", "url": "https://example.invalid/help"}]
        with (patch.object(browser, "bridge", peer),
              patch.object(peer, "call", new=AsyncMock(side_effect=replies)) as call):
            result = await browser.browser_click(element=7)
        self.assertIn("Clicked the inspected control: Help", result.text)
        self.assertTrue(result.untrusted)
        peer.confirm.assert_awaited_once()
        self.assertEqual(call.await_args.args, ("click",))
        self.assertEqual(call.await_args.kwargs, {"ticket": "local-test"})

    async def test_incomplete_inspection_refuses_to_act(self):
        peer = browser.Bridge()
        with (patch.object(browser, "bridge", peer),
              patch.object(peer, "call", new=AsyncMock(return_value={"ticket": "local-test"})) as call):
            with self.assertRaisesRegex(RuntimeError, "valid inspected target"):
                await browser.browser_type("sample input", element=2)
        call.assert_awaited_once()

    async def test_form_submit_click_fails_closed_without_confirmation(self):
        peer = browser.Bridge()
        metadata = {"ticket": "local-test", "label": "Next", "signals": "Next",
                    "type": "submit", "autocomplete": "", "submits": True, "uncertain": False}
        with (patch.object(browser, "bridge", peer),
              patch.object(peer, "call", new=AsyncMock(return_value=metadata)) as call):
            with self.assertRaisesRegex(RuntimeError, "confirmation is unavailable"):
                await browser.browser_click(element=2)
        call.assert_awaited_once()

    async def test_all_edits_confirm_before_passing_text(self):
        for input_type, autocomplete, submit in [("password", "", False),
                                                  ("text", "section-checkout cc-number", False),
                                                  ("text", "", True), ("text", "", False)]:
            with self.subTest(input_type=input_type, autocomplete=autocomplete, submit=submit):
                peer = browser.Bridge()
                metadata = {"ticket": "local-test", "label": "Sample field", "signals": "Sample field",
                            "type": input_type, "autocomplete": autocomplete,
                            "submits": False, "uncertain": False}
                events = []

                async def confirm(_question):
                    events.append("confirm")
                    return True

                async def call(kind, **kwargs):
                    events.append(kind)
                    if kind == "inspect":
                        self.assertNotIn("text", kwargs)
                        return metadata
                    self.assertEqual(kwargs["ticket"], "local-test")
                    self.assertEqual(kwargs["text"], "sample input")
                    return {}

                peer.confirm = confirm
                with (patch.object(browser, "bridge", peer), patch.object(peer, "call", side_effect=call)):
                    result = await browser.browser_type("sample input", element=2, submit=submit)
                if submit:
                    self.assertIn("requested form submission", result)
                self.assertEqual(events, ["inspect", "confirm", "type"])

    async def test_browser_url_rejects_raw_control_characters(self):
        with self.assertRaisesRegex(ValueError, "control characters"):
            await browser.browser_open(url="https://example.invalid/\t")

    async def test_browser_open_defaults_to_new_tab(self):
        peer = browser.Bridge()
        peer.ws = object()
        with (patch.object(browser, "bridge", peer),
              patch.object(peer, "call", new=AsyncMock(return_value={})) as call):
            res_default = await browser.browser_open(url="https://example.com")
            res_replace = await browser.browser_open(url="https://example.com", new_tab=False)
        self.assertIn("new Chrome tab", res_default)
        self.assertIn("current Chrome tab", res_replace)
        self.assertEqual(call.await_args_list[0].kwargs, {"url": "https://example.com", "newTab": True})
        self.assertEqual(call.await_args_list[1].kwargs, {"url": "https://example.com", "newTab": False})

    async def test_indexed_close_has_no_unpaired_fallback(self):
        with patch.object(browser, "bridge", browser.Bridge()):
            with self.assertRaisesRegex(RuntimeError, "needs the Deskai Bridge"):
                await browser.browser_tabs("close", index=0)

    async def test_indexed_close_requires_confirmation_when_paired(self):
        peer = browser.Bridge()
        peer.ws = object()
        peer.confirm = AsyncMock(return_value=False)
        with (patch.object(browser, "bridge", peer),
              patch.object(peer, "call", new=AsyncMock()) as call):
            result = await browser.browser_tabs("close", index=3)
        self.assertIn("The user said no", result)
        call.assert_not_awaited()

    async def test_protocol_pins_origin_and_keeps_first_authenticated_peer(self):
        extension_id = "a" * 32  # Synthetic Chrome ID, not an installed extension.
        secret = secrets.token_bytes(32)
        nonce = secrets.token_hex(32)

        class Peer:
            def __init__(self, key):
                self.key = key
                self.sent = []
                self.closed = None

            async def recv(self):
                if not self.sent:
                    return json.dumps({"type": "hello", "nonce": nonce})
                challenge = self.sent[-1]
                message = f"deskai-browser-v1:extension:{nonce}:{challenge['nonce']}".encode("ascii")
                proof = hmac.digest(self.key, message, "sha256").hex()
                return json.dumps({"type": "authenticate", "proof": proof})

            async def send(self, message):
                self.sent.append(json.loads(message))

            async def close(self, code, reason):
                self.closed = code

        def request(origin):
            return Request("/", Headers([("Origin", origin)]))

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "pairing.json"
            path.write_text(json.dumps({"extensionId": extension_id, "secret": secret.hex(),
                                        "port": browser.settings.bridge_port}), encoding="utf-8")
            bridge = browser.Bridge()
            with (patch.object(browser, "BROWSER_PAIRING_FILE", path),
                  patch.object(browser.settings, "bridge_extension_id", extension_id)):
                self.assertEqual(bridge._check(None, Request("/", Headers())).status_code, 403)
                self.assertEqual(bridge._check(None, request("chrome-extension://" + "b" * 32)).status_code, 403)
                pinned = request("chrome-extension://" + extension_id)
                duplicate = Request("/", Headers([("Origin", "chrome-extension://" + extension_id)] * 2))
                self.assertEqual(bridge._check(None, duplicate).status_code, 403)
                with patch.object(browser, "BROWSER_PAIRING_FILE", path.with_suffix(".missing")):
                    self.assertEqual(bridge._check(None, pinned).status_code, 403)
                self.assertIsNone(bridge._check(None, pinned))
                wrong = Peer(secrets.token_bytes(32))
                self.assertFalse(await bridge._authenticate(wrong))
                self.assertFalse(bridge.connected)
                first, second = Peer(secret), Peer(secret)
                self.assertTrue(await bridge._authenticate(first))
                challenge = first.sent[0]
                message = f"deskai-browser-v1:agent:{nonce}:{challenge['nonce']}".encode("ascii")
                self.assertEqual(challenge["proof"], hmac.digest(secret, message, "sha256").hex())
                self.assertIs(bridge.ws, first)
                self.assertEqual(bridge._check(None, pinned).status_code, 409)
                # Model a connection whose Origin check preceded the first authentication.
                await bridge._handler(second)
                self.assertEqual(second.closed, 1008)
                self.assertIs(bridge.ws, first)

    def test_manifest_key_matches_default_extension_id(self):
        manifest = json.loads((config.ROOT_DIR / "extension" / "manifest.json").read_text(encoding="utf-8"))
        der = base64.b64decode(manifest["key"])
        digest = hashlib.sha256(der).digest()[:16]
        derived = "".join(chr(ord("a") + (b >> 4)) + chr(ord("a") + (b & 0xF)) for b in digest)
        self.assertEqual(derived, config.DEFAULT_BRIDGE_EXTENSION_ID)

    def test_auto_pairing_and_native_host_protocol(self):
        with tempfile.TemporaryDirectory() as directory:
            data_dir = Path(directory)
            pairing_file = data_dir / "browser-pairing.json"
            manifest_path = browser.ensure_bridge_pairing(
                data_dir=data_dir, pairing_file=pairing_file, register_registry=False
            )
            self.assertIsNotNone(manifest_path)
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            self.assertEqual(manifest["name"], browser.NATIVE_HOST_NAME)
            self.assertEqual(manifest["allowed_origins"], [f"chrome-extension://{browser.settings.bridge_extension_id}/"])
            self.assertTrue(Path(manifest["path"]).is_file())

            # Round-trip through the Chrome Native Messaging 4-byte length-prefixed stdio protocol.
            req = json.dumps({"type": "get_pairing"}).encode("utf-8")
            stdin = io.BytesIO(struct.pack("<I", len(req)) + req)
            stdout = io.BytesIO()
            rc = native_host.handle_once(stdin, stdout, pairing_path=pairing_file)
            self.assertEqual(rc, 0)
            stdout.seek(0)
            reply = native_host.read_message(stdout)
            self.assertTrue(reply["ok"])
            self.assertEqual(reply["pairing"]["extensionId"], browser.settings.bridge_extension_id)
            self.assertEqual(reply["pairing"]["port"], browser.settings.bridge_port)
            self.assertEqual(len(reply["pairing"]["secret"]), 64)


if __name__ == "__main__":
    unittest.main()
