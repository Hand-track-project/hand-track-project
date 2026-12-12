"""Send stable gestures to test the receiver OLED and LED patterns."""

import time

import serial

from gesture_tracker import send_packet


PORT = "COM5"
GESTURES = [
    (1, "FIST / TOALETA", "3 szybkie migniecia"),
    (2, "OPEN HAND / WITAJ", "1 dlugie migniecie"),
    (3, "POINTING / PICIE", "3 szybkie migniecia"),
    (4, "PEACE / POMOC", "3 szybkie migniecia"),
    (5, "THUMBS UP / OK", "1 dlugie migniecie"),
]


def send_for(port, gesture_id, duration, sequence):
    deadline = time.monotonic() + duration
    output = bytearray()
    while time.monotonic() < deadline:
        send_packet(port, gesture_id, 95, sequence)
        sequence = (sequence + 1) & 0xFFFF
        time.sleep(1 / 30)
        output.extend(port.read(port.in_waiting))
    return sequence, output


def main():
    all_output = bytearray()
    sequence = 1000
    with serial.Serial(PORT, 115200, timeout=0.05) as port:
        port.dtr = False
        port.rts = True
        time.sleep(0.15)
        port.rts = False
        time.sleep(2)
        all_output.extend(port.read(port.in_waiting))

        for gesture_id, label, pattern in GESTURES:
            print(f"TEST: {label} -> {pattern}", flush=True)
            sequence, output = send_for(port, gesture_id, 2.2, sequence)
            all_output.extend(output)
            sequence, output = send_for(port, 0, 1.0, sequence)
            all_output.extend(output)

    diagnostics = all_output.decode("utf-8", errors="replace")
    if "ESP-NOW delivery=FAIL" in diagnostics:
        raise RuntimeError("ESP-NOW reported a failed delivery")
    if "ESP-NOW delivery=SUCCESS" not in diagnostics:
        raise RuntimeError("No ESP-NOW delivery confirmation received")
    print("PASS: odbiornik potwierdzal pakiety dla wszystkich gestow.")
    print("Sprawdz wzory LED i tresci OLED wzrokowo.")


if __name__ == "__main__":
    main()
