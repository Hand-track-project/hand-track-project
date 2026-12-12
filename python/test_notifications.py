import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from gesture_tracker import DiscordNotifier, GestureTrigger, GESTURE_FIST


class WebhookHandler(BaseHTTPRequestHandler):
    def do_POST(self):
        size = int(self.headers["Content-Length"])
        self.server.payload = json.loads(self.rfile.read(size).decode("utf-8"))
        self.send_response(204)
        self.end_headers()

    def log_message(self, format, *args):
        pass


class NotificationTests(unittest.TestCase):
    def test_gesture_must_be_stable_and_rearmed(self):
        trigger = GestureTrigger(stable_seconds=1.0, rearm_seconds=0.5)
        self.assertIsNone(trigger.update(GESTURE_FIST, 0.0))
        self.assertEqual(trigger.update(GESTURE_FIST, 1.0), GESTURE_FIST)
        self.assertIsNone(trigger.update(GESTURE_FIST, 2.0))
        self.assertIsNone(trigger.update(0, 2.1))
        self.assertIsNone(trigger.update(0, 2.6))
        self.assertIsNone(trigger.update(GESTURE_FIST, 2.7))
        self.assertEqual(trigger.update(GESTURE_FIST, 3.7), GESTURE_FIST)

    def test_discord_payload_is_sent_asynchronously(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), WebhookHandler)
        server_thread = threading.Thread(target=server.serve_forever, daemon=True)
        server_thread.start()
        notifier = DiscordNotifier(
            f"http://127.0.0.1:{server.server_port}/api/webhooks/test"
        )
        try:
            notifier.notify(GESTURE_FIST)
            notifier.jobs.join()
            self.assertIn("Potrzebuję skorzystać z toalety", server.payload["content"])
            self.assertEqual(server.payload["allowed_mentions"], {"parse": []})
        finally:
            notifier.close()
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    unittest.main()
