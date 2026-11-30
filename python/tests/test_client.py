import base64
import io
import json
import os
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

import assetfeed_ocr
from assetfeed_ocr import AssetFeedOCRError, Client

# A 1x1 PNG.
PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8/x8AAwMCAO+ip1sAAAAASUVORK5CYII=")


class Mock(BaseHTTPRequestHandler):
    """Records each request; `replies` are (status, headers, body) answered in turn, then a 200 echoing the image."""

    requests = []
    replies = []

    def log_message(self, *args):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        Mock.requests.append((self.path, dict(self.headers), body))
        if Mock.replies:
            status, headers, payload = Mock.replies.pop(0)
        else:
            url = body["messages"][-1]["content"][0]["image_url"]["url"]
            text = base64.b64decode(url.split(",", 1)[1])[8:].decode("utf-8", "replace") if url.startswith("data:") else url
            status, headers, payload = 200, {}, {"choices": [{"message": {"role": "assistant", "content": text}}]}
        raw = json.dumps(payload).encode()
        self.send_response(status)
        for k, v in headers.items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


class ClientTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Mock)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.server.server_address[1]}/api/v1/models"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def setUp(self):
        Mock.requests, Mock.replies = [], []
        self.client = Client("key-1", base_url=self.url)

    def test_auth_header_and_data_url(self):
        self.client.image_to_string(PNG)
        path, headers, body = Mock.requests[0]
        self.assertEqual(path, "/api/v1/models/chat/completions")
        self.assertEqual(headers["Authorization"], "Bearer key-1")
        self.assertEqual(body["model"], "assetfeed/assetfeed-ocr-v1")
        part = body["messages"][0]["content"][0]
        self.assertEqual(part["type"], "image_url")
        self.assertEqual(part["image_url"]["url"], "data:image/png;base64," + base64.b64encode(PNG).decode())

    def test_key_from_env(self):
        with mock.patch.dict(os.environ, {"ASSETFEED_API_KEY": "env-key"}):
            Client(base_url=self.url).image_to_string(PNG)
        self.assertEqual(Mock.requests[0][1]["Authorization"], "Bearer env-key")
        with mock.patch.dict(os.environ, {}, clear=True), self.assertRaises(AssetFeedOCRError):
            Client()

    def test_read_keeps_order_one_image_per_request(self):
        images = [b"\x89PNG\r\n\x1a\n" + f"img{i}".encode() for i in range(10)]
        self.assertEqual(self.client.read(images), [f"img{i}" for i in range(10)])
        self.assertEqual(len(Mock.requests), 10)
        self.assertTrue(all(len(r[2]["messages"][0]["content"]) == 1 for r in Mock.requests))

    def test_inputs(self):
        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as f:
            f.write(b"\x89PNG\r\n\x1a\nfile")
        self.addCleanup(os.unlink, f.name)
        self.assertEqual(self.client.image_to_string(f.name), "file")
        self.assertEqual(self.client.image_to_string(io.BytesIO(b"\x89PNG\r\n\x1a\nstream")), "stream")
        self.assertEqual(self.client.image_to_string("https://example.com/a.jpg"), "https://example.com/a.jpg")
        self.assertEqual(Mock.requests[-1][2]["messages"][0]["content"][0]["image_url"]["url"], "https://example.com/a.jpg")
        for data, mime in [(b"\xff\xd8\xff\xe0", "jpeg"), (b"RIFF0000WEBPVP8 ", "webp"), (b"GIF89a..", "gif")]:
            self.client.image_to_string(data)
            self.assertTrue(Mock.requests[-1][2]["messages"][0]["content"][0]["image_url"]["url"].startswith(f"data:image/{mime};"))

    def test_pil_image(self):
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("Pillow is not installed")
        self.client.image_to_string(Image.new("RGB", (4, 4), "white"))
        self.assertTrue(Mock.requests[0][2]["messages"][0]["content"][0]["image_url"]["url"].startswith("data:image/png;"))

    def test_rejects_format_and_size_before_sending(self):
        with self.assertRaisesRegex(AssetFeedOCRError, "unsupported image format"):
            self.client.image_to_string(b"%PDF-1.7")
        with self.assertRaisesRegex(AssetFeedOCRError, "limit is 15728640"):
            self.client.image_to_string(b"\x89PNG\r\n\x1a\n" + bytes(15 * 1024 * 1024))
        with self.assertRaisesRegex(AssetFeedOCRError, "limit is 4194304"):
            self.client.image_to_string(b"\x89PNG\r\n\x1a\n" + bytes(3 * 1024 * 1024 + 200 * 1024))
        with self.assertRaises(TypeError):
            self.client.image_to_string(42)
        self.assertEqual(Mock.requests, [])

    def test_401(self):
        Mock.replies = [(401, {}, {"success": False, "error": {"code": "invalid_api_key", "message": "Invalid or revoked API key."}})]
        with self.assertRaises(AssetFeedOCRError) as cm:
            self.client.image_to_string(PNG)
        self.assertEqual((cm.exception.status, cm.exception.code), (401, "invalid_api_key"))
        self.assertIn("Invalid or revoked API key.", str(cm.exception))

    def test_credits_exhausted_is_not_retried(self):
        Mock.replies = [(429, {}, {"success": False, "error": {"code": "insufficient_credits", "message": "This call costs 1 credits"}})]
        with self.assertRaises(AssetFeedOCRError) as cm:
            self.client.image_to_string(PNG)
        self.assertEqual((cm.exception.status, cm.exception.code), (429, "insufficient_credits"))
        self.assertEqual(len(Mock.requests), 1)

    def test_429_retry_after_once_then_success(self):
        Mock.replies = [(429, {"Retry-After": "0"}, {"success": False, "error": {"code": "rate_limited", "message": "slow down"}})]
        self.assertEqual(self.client.image_to_string(b"\x89PNG\r\n\x1a\nok"), "ok")
        self.assertEqual(len(Mock.requests), 2)

    def test_429_twice_raises(self):
        limited = (429, {"Retry-After": "0"}, {"success": False, "error": {"code": "rate_limited", "message": "slow down"}})
        Mock.replies = [limited, limited]
        with self.assertRaises(AssetFeedOCRError) as cm:
            self.client.image_to_string(PNG)
        self.assertEqual(cm.exception.status, 429)
        self.assertEqual(len(Mock.requests), 2)

    def test_long_retry_after_is_raised(self):
        Mock.replies = [(429, {"Retry-After": "3600"}, {"success": False, "error": {"code": "rate_limited", "message": "hourly"}})]
        with self.assertRaises(AssetFeedOCRError):
            self.client.image_to_string(PNG)
        self.assertEqual(len(Mock.requests), 1)

    def test_upstream_error_shapes(self):
        Mock.replies = [
            (400, {}, {"error": {"message": "image rejected (400)", "type": "invalid_request_error", "code": None}}),
            (403, {}, {"error": "age_review_required"}),
        ]
        with self.assertRaisesRegex(AssetFeedOCRError, "400: image rejected"):
            self.client.image_to_string(PNG)
        with self.assertRaises(AssetFeedOCRError) as cm:
            self.client.image_to_string(PNG)
        self.assertEqual((cm.exception.status, cm.exception.code), (403, "age_review_required"))

    def test_module_functions_ignore_pytesseract_options(self):
        with mock.patch.object(assetfeed_ocr, "BASE_URL", self.url), \
                mock.patch.object(Client.__init__, "__defaults__", (None, self.url, 60)):
            self.assertEqual(assetfeed_ocr.image_to_string(b"\x89PNG\r\n\x1a\nhi", "eng", "--psm 6", api_key="k", nice=0), "hi")
            self.assertEqual(assetfeed_ocr.read([b"\x89PNG\r\n\x1a\na", b"\x89PNG\r\n\x1a\nb"], api_key="k"), ["a", "b"])


@unittest.skipUnless(os.environ.get("ASSETFEED_API_KEY"), "set ASSETFEED_API_KEY to run the live test")
class LiveTest(unittest.TestCase):
    def test_live(self):
        self.assertIsInstance(assetfeed_ocr.image_to_string(PNG), str)


if __name__ == "__main__":
    unittest.main()
