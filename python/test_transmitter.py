"""Check the PC-to-TX UART link; this does not confirm radio delivery to RX."""

import argparse
import time

import serial

from gesture_tracker import send_packet


def read_for(port, seconds):
    deadline = time.monotonic() + seconds
    data = bytearray()
    while time.monotonic() < deadline:
        data.extend(port.read(port.in_waiting or 1))
    text = data.decode("utf-8", errors="replace")
    print(text, end="", flush=True)
    return text


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", default="COM5")
    args = parser.parse_args()
    with serial.Serial(args.port, 115200, timeout=0.1) as port:
        port.dtr = False
        port.rts = True
        time.sleep(0.15)
        port.rts = False
        boot = read_for(port, 3)
        if "[TX] Ready." not in boot:
            raise RuntimeError("TX did not report Ready after reset")

        # Verify that the parser skips bytes before the packet header.
        port.write(b"test-noise")
        for gesture_id in range(6):
            sequence = 100 + gesture_id
            send_packet(port, gesture_id, 95, sequence)
            output = read_for(port, 1.2)
            expected = f"gesture={gesture_id} confidence=95 seq={sequence} queue_result=0"
            if expected not in output:
                raise RuntimeError(f"Missing TX diagnostic: {expected}")
            if "ESP-NOW delivery=SUCCESS" not in output:
                raise RuntimeError("Receiver did not acknowledge the ESP-NOW packet")
    print("PASS: all 6 gestures received over UART and queued for ESP-NOW.")
    print("PASS: receiver acknowledged all 6 ESP-NOW packets.")


if __name__ == "__main__":
    main()
