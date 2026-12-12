import struct
import time
import math
import json
import queue
import threading
import urllib.error
import urllib.request
from pathlib import Path

import cv2
import mediapipe as mp
import serial


# ============================================================
# CONFIG
# ============================================================

SERIAL_PORT = "COM5"       # Windows: COM3, COM4... / Linux: /dev/ttyUSB0
BAUD_RATE = 115200
USE_SERIAL = True

CAMERA_INDEX = 0
FRAME_WIDTH = 640
FRAME_HEIGHT = 480
TX_HZ = 30

# Gesture IDs — must match GesturePacket.h
GESTURE_NONE = 0
GESTURE_FIST = 1
GESTURE_OPEN_HAND = 2
GESTURE_POINTING = 3
GESTURE_PEACE = 4
GESTURE_THUMBS_UP = 5

GESTURE_NAMES = {
    GESTURE_NONE: "NONE",
    GESTURE_FIST: "FIST",
    GESTURE_OPEN_HAND: "OPEN HAND",
    GESTURE_POINTING: "POINTING",
    GESTURE_PEACE: "PEACE",
    GESTURE_THUMBS_UP: "THUMBS UP",
}

GESTURE_MESSAGES = {
    GESTURE_FIST: "🚻 Potrzebuję skorzystać z toalety.",
    GESTURE_OPEN_HAND: "👋 Witaj!",
    GESTURE_POINTING: "💧 Muszę się napić.",
    GESTURE_PEACE: "🆘 Potrzebuję pomocy.",
    GESTURE_THUMBS_UP: "✅ Wszystko w porządku.",
}

NOTIFICATION_CONFIG = Path(__file__).with_name("notification_config.json")


# ============================================================
# DISCORD NOTIFICATIONS
# ============================================================

def load_notification_config():
    defaults = {
        "discord_webhook_url": "",
        "stable_seconds": 1.0,
        "rearm_seconds": 0.5,
    }
    try:
        with NOTIFICATION_CONFIG.open("r", encoding="utf-8") as config_file:
            defaults.update(json.load(config_file))
    except FileNotFoundError:
        pass
    except (OSError, json.JSONDecodeError) as exc:
        print(f"[NOTIFY CONFIG ERROR] {exc}")

    url = str(defaults["discord_webhook_url"]).strip()
    if url and not url.startswith(
        ("https://discord.com/api/webhooks/", "https://discordapp.com/api/webhooks/")
    ):
        print("[NOTIFY CONFIG ERROR] Invalid Discord webhook URL.")
        url = ""

    return url, float(defaults["stable_seconds"]), float(defaults["rearm_seconds"])


class GestureTrigger:
    """Emit a gesture after it remains stable; suppress repeats until a change."""

    def __init__(self, stable_seconds, rearm_seconds):
        self.stable_seconds = stable_seconds
        self.rearm_seconds = rearm_seconds
        self.candidate = GESTURE_NONE
        self.candidate_since = time.monotonic()
        self.last_sent = GESTURE_NONE

    def update(self, gesture_id, now):
        if gesture_id != self.candidate:
            self.candidate = gesture_id
            self.candidate_since = now

        held_for = now - self.candidate_since
        if gesture_id == GESTURE_NONE:
            if held_for >= self.rearm_seconds:
                self.last_sent = GESTURE_NONE
            return None

        if held_for >= self.stable_seconds and gesture_id != self.last_sent:
            self.last_sent = gesture_id
            return gesture_id
        return None


class DiscordNotifier:
    """Send webhooks on a worker thread so camera tracking never blocks."""

    def __init__(self, webhook_url):
        self.webhook_url = webhook_url
        self.jobs = queue.Queue(maxsize=8)
        self.status = "READY" if webhook_url else "OFF - ADD WEBHOOK"
        self.worker = None
        if webhook_url:
            self.worker = threading.Thread(target=self._run, daemon=True)
            self.worker.start()
            print("[NOTIFY] Discord notifications enabled.")
        else:
            print(f"[NOTIFY] Disabled. Add a webhook to {NOTIFICATION_CONFIG.name}.")

    def notify(self, gesture_id):
        if not self.webhook_url or gesture_id not in GESTURE_MESSAGES:
            return
        try:
            self.jobs.put_nowait(gesture_id)
            self.status = f"SENDING: {GESTURE_NAMES[gesture_id]}"
        except queue.Full:
            self.status = "ERROR: QUEUE FULL"

    def _run(self):
        while True:
            gesture_id = self.jobs.get()
            if gesture_id is None:
                return
            payload = {
                "username": "Hand-Track",
                "content": (
                    f"**HAND-TRACK — {GESTURE_NAMES[gesture_id]}**\n"
                    f"{GESTURE_MESSAGES[gesture_id]}"
                ),
                "allowed_mentions": {"parse": []},
            }
            request = urllib.request.Request(
                self.webhook_url,
                data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                headers={
                    "Content-Type": "application/json",
                    "User-Agent": "Hand-Track/1.0",
                },
                method="POST",
            )
            try:
                with urllib.request.urlopen(request, timeout=5) as response:
                    response.read()
                self.status = f"SENT: {GESTURE_NAMES[gesture_id]}"
                print(f"[NOTIFY] Sent: {GESTURE_NAMES[gesture_id]}")
            except (urllib.error.URLError, TimeoutError, OSError) as exc:
                self.status = "ERROR - CHECK CONSOLE"
                print(f"[NOTIFY ERROR] {exc}")
            finally:
                self.jobs.task_done()

    def close(self):
        if self.worker is not None:
            try:
                self.jobs.put_nowait(None)
            except queue.Full:
                pass


# ============================================================
# SERIAL
# ============================================================

def open_serial():
    if not USE_SERIAL:
        return None

    try:
        ser = serial.Serial(
            SERIAL_PORT,
            BAUD_RATE,
            timeout=0.05
        )
        print(f"[SERIAL] Connected: {SERIAL_PORT} @ {BAUD_RATE}")
        return ser
    except Exception as exc:
        print(f"[SERIAL ERROR] {exc}")
        print("Tracking will continue without serial transmission.")
        return None


def send_packet(ser, gesture_id, confidence, sequence_no):
    if ser is None:
        return

    # < = little endian
    # B = header
    # B = gesture
    # B = confidence
    # H = uint16 sequence
    packet = struct.pack(
        "<BBBH",
        0xAA,
        gesture_id,
        max(0, min(100, confidence)),
        sequence_no & 0xFFFF
    )

    try:
        ser.write(packet)
    except serial.SerialException as exc:
        print(f"[SERIAL WRITE ERROR] {exc}")


# ============================================================
# GEOMETRY
# ============================================================

def distance(a, b):
    return math.hypot(a.x - b.x, a.y - b.y)


def finger_extended(landmarks, tip_idx, pip_idx):
    """
    Rotation-tolerant-ish test:
    tip should be farther from the wrist than the PIP joint.
    This avoids relying exclusively on screen Y.
    """
    wrist = landmarks[0]
    tip = landmarks[tip_idx]
    pip = landmarks[pip_idx]

    return distance(wrist, tip) > distance(wrist, pip) * 1.10


def classify_gesture(landmarks):
    """
    Lightweight deterministic classifier.
    No ML training is performed here; MediaPipe provides hand landmarks
    and this function applies geometric rules.
    """

    index_open = finger_extended(landmarks, 8, 6)
    middle_open = finger_extended(landmarks, 12, 10)
    ring_open = finger_extended(landmarks, 16, 14)
    pinky_open = finger_extended(landmarks, 20, 18)

    # Thumb:
    # For the class project we primarily detect "thumb up" by its vertical
    # relation to the thumb IP/MCP and by requiring the other fingers folded.
    thumb_up = (
        landmarks[4].y < landmarks[3].y
        and landmarks[4].y < landmarks[2].y
    )

    long_fingers = [index_open, middle_open, ring_open, pinky_open]
    open_count = sum(long_fingers)

    # 1. FIST
    if open_count == 0 and not thumb_up:
        return GESTURE_FIST

    # 2. THUMBS UP
    if thumb_up and open_count == 0:
        return GESTURE_THUMBS_UP

    # 3. POINTING
    if index_open and not middle_open and not ring_open and not pinky_open:
        return GESTURE_POINTING

    # 4. PEACE
    if index_open and middle_open and not ring_open and not pinky_open:
        return GESTURE_PEACE

    # 5. OPEN HAND
    if open_count == 4:
        return GESTURE_OPEN_HAND

    return GESTURE_NONE


# ============================================================
# MAIN
# ============================================================

def main():
    ser = open_serial()

    mp_hands = mp.solutions.hands
    mp_drawing = mp.solutions.drawing_utils

    hands = mp_hands.Hands(
        static_image_mode=False,
        max_num_hands=1,
        min_detection_confidence=0.7,
        min_tracking_confidence=0.6,
    )

    cap = cv2.VideoCapture(CAMERA_INDEX)

    if not cap.isOpened():
        raise RuntimeError("Could not open webcam.")

    cap.set(cv2.CAP_PROP_FRAME_WIDTH, FRAME_WIDTH)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, FRAME_HEIGHT)
    cap.set(cv2.CAP_PROP_FPS, TX_HZ)

    sequence_no = 0
    last_tx = 0.0
    tx_interval = 1.0 / TX_HZ

    webhook_url, stable_seconds, rearm_seconds = load_notification_config()
    notifier = DiscordNotifier(webhook_url)
    notification_trigger = GestureTrigger(stable_seconds, rearm_seconds)

    try:
        while True:
            ok, frame = cap.read()

            if not ok:
                continue

            # Mirror image for natural interaction.
            frame = cv2.flip(frame, 1)

            rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            results = hands.process(rgb)

            gesture_id = GESTURE_NONE
            confidence = 0

            if results.multi_hand_landmarks:
                hand_landmarks = results.multi_hand_landmarks[0]

                mp_drawing.draw_landmarks(
                    frame,
                    hand_landmarks,
                    mp_hands.HAND_CONNECTIONS
                )

                gesture_id = classify_gesture(
                    hand_landmarks.landmark
                )

                if results.multi_handedness:
                    confidence = int(
                        results.multi_handedness[0]
                        .classification[0]
                        .score * 100
                    )

            now = time.monotonic()

            notification_gesture = notification_trigger.update(gesture_id, now)
            if notification_gesture is not None:
                notifier.notify(notification_gesture)

            if now - last_tx >= tx_interval:
                send_packet(
                    ser,
                    gesture_id,
                    confidence,
                    sequence_no
                )

                sequence_no = (sequence_no + 1) & 0xFFFF
                last_tx = now

            name = GESTURE_NAMES.get(gesture_id, "UNKNOWN")

            if gesture_id != GESTURE_NONE:
                status = (0, 255, 0)
            else:
                status = (0, 0, 255)

            cv2.putText(
                frame,
                f"Gesture: {name}",
                (20, 45),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.9,
                status,
                2
            )

            cv2.putText(
                frame,
                f"ID: {gesture_id}  Confidence: {confidence}%",
                (20, 80),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.65,
                (220, 220, 220),
                1
            )

            cv2.putText(
                frame,
                f"TX: {'ON' if ser else 'OFF'}  Seq: {sequence_no}",
                (20, 110),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.55,
                (220, 220, 220),
                1
            )

            cv2.putText(
                frame,
                f"Discord: {notifier.status}",
                (20, 140),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.5,
                (255, 200, 80) if webhook_url else (150, 150, 150),
                1
            )

            cv2.imshow("Hand-Track", frame)

            key = cv2.waitKey(1) & 0xFF

            if key == 27:  # ESC
                break

    finally:
        cap.release()
        cv2.destroyAllWindows()
        hands.close()
        notifier.close()

        if ser is not None and ser.is_open:
            ser.close()


if __name__ == "__main__":
    main()
