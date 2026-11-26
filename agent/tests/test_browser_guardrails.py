"""Unit tests for Phase 17: Browser Guardrails (Challenge Detection, Press Guard & Teach Bar)."""

from __future__ import annotations

import asyncio
import hmac
import json
import secrets
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

from deskai import agent as agent_mod
from deskai import config, prompt, safety
from deskai import workflows as wf
from deskai.bus import bus
from deskai.tools import browser


class ChallengeDetectionTests(unittest.IsolatedAsyncioTestCase):
    def test_detect_challenge_from_extension_signals(self) -> None:
        for kind, provider, reason in (
            ("captcha", "recaptcha", "reCAPTCHA challenge"),
            ("captcha", "turnstile", "Cloudflare Turnstile challenge"),
            ("captcha", "hcaptcha", "hCaptcha challenge"),
            ("2fa", "2fa", "two-factor or verification code input"),
            ("login", "login", "password sign-in wall"),
        ):
            with self.subTest(kind=kind, provider=provider):
                payload = {
                    "url": "https://portal.example.com/auth",
                    "challenge": {
                        "detected": True,
                        "kind": kind,
                        "provider": provider,
                        "reason": reason,
                        "origin": "https://portal.example.com",
                    },
                }
                detected = browser.detect_challenge(payload, context="read")
                self.assertIsNotNone(detected)
                self.assertEqual(detected["kind"], kind)
                self.assertEqual(detected["provider"], provider)
                self.assertEqual(detected["domain"], "portal.example.com")

    def test_detect_challenge_python_fallback_on_read_and_inspect(self) -> None:
        # Cloudflare interstitial on read
        cf = browser.detect_challenge(
            {
                "url": "https://shop.example.com/",
                "title": "Just a moment...",
                "text": "Checking your browser before accessing shop.example.com",
                "elements": "",
            },
            context="read",
        )
        self.assertIsNotNone(cf)
        self.assertEqual(cf["kind"], "captcha")

        # 2FA prompt on read
        otp = browser.detect_challenge(
            {
                "url": "https://bank.example.com/verify",
                "title": "Two-factor verification",
                "text": "Enter the 6-digit code from your authenticator app.",
                "elements": "[1] input:text Verification code",
            },
            context="read",
        )
        self.assertIsNotNone(otp)
        self.assertEqual(otp["kind"], "2fa")

        # Password login wall on read
        login = browser.detect_challenge(
            {
                "url": "https://app.example.com/login",
                "title": "Sign in to App",
                "text": "Sign in with your email and password",
                "elements": "[1] input:email Email\n[2] input:password Password\n[3] button:submit Sign in",
            },
            context="read",
        )
        self.assertIsNotNone(login)
        self.assertEqual(login["kind"], "login")

        # Normal article page should not trigger
        clean = browser.detect_challenge(
            {
                "url": "https://docs.example.com/guide",
                "title": "Getting Started",
                "text": "Welcome to the documentation guide.",
                "elements": "[1] a:a Next page\n[2] input:search Search docs",
            },
            context="read",
        )
        self.assertIsNone(clean)

        # Inspect fallback for one-time-code input
        inspect_otp = browser.detect_challenge(
            {
                "label": "Code",
                "signals": "Code otp",
                "type": "text",
                "autocomplete": "one-time-code",
                "origin": "https://bank.example.com",
            },
            context="inspect",
        )
        self.assertIsNotNone(inspect_otp)
        self.assertEqual(inspect_otp["kind"], "2fa")

    async def test_browser_read_pauses_and_notifies_on_challenge(self) -> None:
        peer = browser.Bridge()
        peer.on_challenge = AsyncMock()
        read_reply = {
            "url": "https://secure.example.com/check",
            "title": "Verify you are human",
            "text": "Complete the Cloudflare Turnstile challenge.",
            "elements": "[1] button:button Verify",
            "challenge": {
                "detected": True,
                "kind": "captcha",
                "provider": "turnstile",
                "reason": "Cloudflare Turnstile challenge",
                "origin": "https://secure.example.com",
            },
        }
        with (
            patch.object(browser, "bridge", peer),
            patch.object(peer, "call", new=AsyncMock(return_value=read_reply)),
        ):
            res = await browser.browser_read()
        self.assertTrue(res.untrusted)
        self.assertIn("CHALLENGE DETECTED", res.text)
        self.assertIn(browser.CHALLENGE_NOTICE, res.text)
        # Clickable elements are withheld so the model cannot click through the challenge.
        self.assertNotIn("[1] button:button Verify", res.text)
        peer.on_challenge.assert_awaited_once()
        self.assertEqual(peer.on_challenge.await_args.args[0]["provider"], "turnstile")

    async def test_browser_click_and_type_pause_without_acting_on_challenge(self) -> None:
        peer = browser.Bridge()
        peer.confirm = AsyncMock(return_value=True)
        peer.on_challenge = AsyncMock()
        target = {
            "ticket": "t-1",
            "label": "I'm not a robot",
            "signals": "I'm not a robot recaptcha",
            "type": "button",
            "autocomplete": "",
            "submits": False,
            "uncertain": False,
            "origin": "https://example.com",
            "challenge": {
                "detected": True,
                "kind": "captcha",
                "provider": "recaptcha",
                "reason": "reCAPTCHA challenge",
                "origin": "https://example.com",
            },
        }
        with (
            patch.object(browser, "bridge", peer),
            patch.object(peer, "call", new=AsyncMock(return_value=target)) as call,
        ):
            click_res = await browser.browser_click(element=1)
            type_res = await browser.browser_type("123456", element=1)
        self.assertIn("CHALLENGE DETECTED", click_res.text)
        self.assertIn("CHALLENGE DETECTED", type_res.text)
        peer.confirm.assert_not_awaited()
        # Only inspect was called; neither click nor type was executed.
        self.assertEqual([c.args[0] for c in call.await_args_list], ["inspect", "inspect"])
        self.assertEqual(peer.on_challenge.await_count, 2)

    async def test_agent_on_browser_challenge_speaks_and_notifies_dock(self) -> None:
        ag = agent_mod.Agent.__new__(agent_mod.Agent)
        ag.tts = Mock()
        ag._last_challenge_at = 0.0
        with (
            patch.object(bus, "notification") as notify,
            patch.object(bus, "shelf_item") as shelf,
        ):
            await ag._on_browser_challenge(
                {"kind": "2fa", "reason": "two-factor verification", "domain": "mail.example.com"}
            )
            # Immediate duplicate within cooldown is suppressed
            await ag._on_browser_challenge(
                {"kind": "2fa", "reason": "two-factor verification", "domain": "mail.example.com"}
            )
        ag.tts.say.assert_called_once_with(browser.CHALLENGE_NOTICE)
        notify.assert_called_once()
        self.assertEqual(notify.call_args.kwargs["kind"], "challenge")
        shelf.assert_called_once()
        self.assertEqual(shelf.call_args.kwargs["kind"], "challenge")


class PressGuardTests(unittest.IsolatedAsyncioTestCase):
    def test_classify_press_guard_categories(self) -> None:
        pay = browser.classify_press_guard(
            {
                "label": "Place order",
                "signals": "Place order",
                "aria_label": "Place order",
                "form_context": "Checkout Billing",
                "type": "button",
                "autocomplete": "",
                "submits": False,
                "uncertain": False,
                "origin": "https://shop.example.com",
            },
            action="click",
        )
        self.assertTrue(pay["high_risk"])
        self.assertIn("payment/checkout", pay["categories"])
        self.assertEqual(pay["domain"], "shop.example.com")
        self.assertEqual(pay["label"], "Place order")

        pub = browser.classify_press_guard(
            {
                "label": "Post",
                "signals": "Post",
                "aria_label": "Publish post",
                "form_context": "New reply",
                "type": "button",
                "autocomplete": "",
                "submits": False,
                "uncertain": False,
                "origin": "https://social.example.com",
            },
            action="click",
        )
        self.assertTrue(pub["high_risk"])
        self.assertIn("send/publish/submit", pub["categories"])

        delete = browser.classify_press_guard(
            {
                "label": "Delete account",
                "signals": "Delete account",
                "form_context": "Danger zone",
                "type": "button",
                "autocomplete": "",
                "submits": False,
                "uncertain": False,
                "origin": "https://app.example.com",
            },
            action="click",
        )
        self.assertTrue(delete["high_risk"])
        self.assertIn("destructive/delete action", delete["categories"])

        card = browser.classify_press_guard(
            {
                "label": "Card number",
                "signals": "Card number",
                "type": "text",
                "autocomplete": "cc-number",
                "submits": False,
                "uncertain": False,
                "origin": "https://pay.example.com",
            },
            action="type",
        )
        self.assertTrue(card["high_risk"])
        self.assertIn("payment/checkout", card["categories"])

        ordinary = browser.classify_press_guard(
            {
                "label": "Documentation",
                "signals": "Documentation",
                "type": "a",
                "autocomplete": "",
                "submits": False,
                "uncertain": False,
                "origin": "https://docs.example.com",
            },
            action="click",
        )
        self.assertFalse(ordinary["high_risk"])
        self.assertEqual(ordinary["categories"], [])

    async def test_browser_click_enforces_exact_label_and_domain_in_confirmation(self) -> None:
        peer = browser.Bridge()
        peer.confirm = AsyncMock(return_value=False)
        target = {
            "ticket": "t-pay",
            "label": "Pay $49.00",
            "signals": "Pay $49.00 checkout",
            "aria_label": "Pay $49.00 now",
            "form_context": "/checkout Complete purchase",
            "type": "button",
            "autocomplete": "",
            "submits": False,
            "uncertain": False,
            "origin": "https://store.example.com",
        }
        with (
            patch.object(browser, "bridge", peer),
            patch.object(peer, "call", new=AsyncMock(return_value=target)),
        ):
            res = await browser.browser_click(element=3)
        self.assertIn("The user said no", res)
        question = peer.confirm.await_args.args[0]
        self.assertIn("Pay $49.00", question)
        self.assertIn("store.example.com", question)
        self.assertIn("payment/checkout", question)
        self.assertIn("irreversible change", question)
        self.assertEqual(peer.confirm.await_args.kwargs, {})

    async def test_browser_type_press_guard_blocks_standing_approval_on_high_risk(self) -> None:
        peer = browser.Bridge()
        peer.confirm = AsyncMock(return_value=False)
        safe_target = {
            "ticket": "t-1",
            "label": "Search docs",
            "signals": "Search docs",
            "form_context": "Docs header",
            "type": "text",
            "autocomplete": "",
            "submits": False,
            "uncertain": False,
            "origin": "https://docs.example.com",
        }
        card_target = {
            "ticket": "t-2",
            "label": "Expiration",
            "signals": "Expiration",
            "form_context": "Payment details",
            "type": "text",
            "autocomplete": "cc-exp",
            "submits": False,
            "uncertain": False,
            "origin": "https://shop.example.com",
        }
        with patch.object(browser, "bridge", peer):
            with patch.object(peer, "call", new=AsyncMock(return_value=safe_target)):
                await browser.browser_type("queries", element=1)
                self.assertIn("Search docs", peer.confirm.await_args.args[0])
                self.assertIn("docs.example.com", peer.confirm.await_args.args[0])
                self.assertEqual(
                    peer.confirm.await_args.kwargs.get("approval"),
                    safety.domain_approval("https://docs.example.com"),
                )
            with patch.object(peer, "call", new=AsyncMock(return_value=card_target)):
                await browser.browser_type("12/29", element=2)
                self.assertIn("Expiration", peer.confirm.await_args.args[0])
                self.assertIn("shop.example.com", peer.confirm.await_args.args[0])
                self.assertEqual(peer.confirm.await_args.kwargs, {})


class TeachBarTests(unittest.IsolatedAsyncioTestCase):
    def test_recorder_broadcasts_recording_state_to_chrome_bridge(self) -> None:
        rec = wf.WorkflowRecorder(
            get_foreground=lambda: "Google Chrome (chrome.exe)",
            inspect_point=lambda x, y: {"name": "Button", "role": "Button", "automation_id": "", "is_password": False},
            inspect_focused=lambda: {"name": "", "role": "", "automation_id": "", "is_password": False},
            get_chrome_url=lambda: "https://example.com",
            start_hooks=False,
        )
        calls: list[tuple[bool, int]] = []
        with (
            patch.object(wf.bus, "emit"),
            patch.object(wf.browser_bridge, "set_recording", side_effect=lambda a, events=0: calls.append((a, events))),
        ):
            self.assertTrue(rec.start())
            rec.record_click(100, 120, "left")
            rec.stop()
        self.assertGreaterEqual(len(calls), 3)
        self.assertEqual(calls[0], (True, 0))
        self.assertTrue(any(active and ev >= 1 for active, ev in calls))
        self.assertEqual(calls[-1], (False, 0))

    async def test_bridge_replays_recording_and_dispatches_stop_event(self) -> None:
        extension_id = "a" * 32
        secret = secrets.token_bytes(32)
        nonce = secrets.token_hex(32)

        class Peer:
            def __init__(self) -> None:
                self.sent: list[dict] = []
                self.closed = None
                self._inbound = [json.dumps({"type": "event", "event": "stop_recording"})]

            async def recv(self) -> str:
                if not self.sent:
                    return json.dumps({"type": "hello", "nonce": nonce})
                challenge = self.sent[-1]
                msg = f"deskai-browser-v1:extension:{nonce}:{challenge['nonce']}".encode("ascii")
                proof = hmac.digest(secret, msg, "sha256").hex()
                return json.dumps({"type": "authenticate", "proof": proof})

            async def send(self, data: str) -> None:
                self.sent.append(json.loads(data))

            async def close(self, code: int = 1000, reason: str = "") -> None:
                self.closed = code

            def __aiter__(self):
                return self

            async def __anext__(self) -> str:
                if not self._inbound:
                    raise StopAsyncIteration
                return self._inbound.pop(0)

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "pairing.json"
            path.write_text(
                json.dumps({"extensionId": extension_id, "secret": secret.hex(), "port": browser.settings.bridge_port}),
                encoding="utf-8",
            )
            br = browser.Bridge()
            br.set_recording(True, events=4)
            received: list[dict] = []
            br.on_event = AsyncMock(side_effect=lambda m: received.append(m))
            peer = Peer()
            with (
                patch.object(browser, "BROWSER_PAIRING_FILE", path),
                patch.object(browser.settings, "bridge_extension_id", extension_id),
            ):
                await br._handler(peer)

        self.assertIn({"type": "ready"}, peer.sent)
        self.assertIn({"type": "recording", "active": True, "events": 4}, peer.sent)
        self.assertEqual(received, [{"type": "event", "event": "stop_recording"}])

    async def test_agent_on_browser_event_stops_and_distills_recording(self) -> None:
        ag = agent_mod.Agent.__new__(agent_mod.Agent)
        ag.tts = Mock()
        fake_rec = Mock(active=True, pending_draft=None)
        fake_rec.stop.return_value = [{"type": "click", "x": 10, "y": 20}]
        fake_draft = {
            "suggested_name": "Web Flow",
            "description": "Click button",
            "preconditions": ["Google Chrome"],
            "params": [],
            "steps": [{"goal": "Click button", "preferred_rung": "browser", "fallback_hint": ""}],
        }
        with (
            patch.object(wf, "recorder", fake_rec),
            patch.object(wf, "distill_trace", new=AsyncMock(return_value=fake_draft)),
            patch.object(bus, "emit") as emit,
            patch.object(bus, "notification") as notify,
        ):
            await ag._on_browser_event({"type": "event", "event": "stop_recording"})

        fake_rec.stop.assert_called_once()
        self.assertEqual(fake_rec.pending_draft, fake_draft)
        emit.assert_any_call("workflow_draft", draft=fake_draft)
        notify.assert_called_once()
        ag.tts.say.assert_called_once()

    def test_extension_manifest_content_script_and_prompt_guidance(self) -> None:
        ext_dir = config.ROOT_DIR / "extension"
        manifest = json.loads((ext_dir / "manifest.json").read_text(encoding="utf-8"))
        scripts = manifest.get("content_scripts") or []
        self.assertTrue(any("content.js" in (entry.get("js") or []) for entry in scripts))
        content_js = (ext_dir / "content.js").read_text(encoding="utf-8")
        self.assertIn("attachShadow", content_js)
        self.assertIn("data-deskai-ui", content_js)
        self.assertIn("deskai_stop_recording", content_js)
        self.assertIn("prefers-reduced-motion", content_js)
        self.assertIn("Browser guardrails", prompt.BASE)


if __name__ == "__main__":
    unittest.main()
