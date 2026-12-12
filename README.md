# Hand-Track — prototyp pod zajęcia

Pipeline:
Webcam -> Python/OpenCV/MediaPipe -> USB Serial -> ESP32 TX -> ESP-NOW -> ESP32 RX -> OLED

## Gesty

| ID | Gest | Znaczenie |
|---:|---|---|
| 0 | NONE | brak rozpoznanego gestu |
| 1 | FIST | pięść |
| 2 | OPEN_HAND | otwarta dłoń |
| 3 | POINTING | wskazanie |
| 4 | PEACE | V-sign |
| 5 | THUMBS_UP | kciuk w górę |

## Powiadomienia Discord

Po stabilnym pokazaniu gestu przez 1 sekundę aplikacja wysyła:

| Gest | Powiadomienie |
|---|---|
| FIST | 🚻 Potrzebuję skorzystać z toalety. |
| OPEN_HAND | 👋 Witaj! |
| THUMBS_UP | ✅ Wszystko w porządku. |
| POINTING | 💧 Muszę się napić. |
| PEACE | 🆘 Potrzebuję pomocy. |

Konfiguracja webhooka:

1. Na serwerze Discord otwórz ustawienia kanału, wybierz `Integracje`,
   następnie `Webhooki` i utwórz nowy webhook.
2. Skopiuj jego adres URL.
3. Otwórz `python/notification_config.json` i wklej adres między cudzysłowy
   przy `discord_webhook_url`.
4. Uruchom ponownie `uruchom.cmd`.

Adres webhooka jest sekretem i plik konfiguracyjny jest pomijany przez Git.
Ten sam gest jest wysyłany tylko raz. Aby wysłać go ponownie, schowaj dłoń
na co najmniej 0,5 sekundy albo najpierw pokaż inny gest. Czasy można zmienić
w `notification_config.json` przez `stable_seconds` i `rearm_seconds`.

## 1. Python

Na tym komputerze przygotowano Python 3.11 i środowisko `python/.venv`.
Uruchom `uruchom.cmd` z głównego folderu projektu (dwuklikiem lub
poleceniem `.\uruchom.cmd` w PowerShell). Skrypt używa krótkiej ścieżki
Windows, aby MediaPipe mógł wczytać modele mimo polskich znaków w nazwie
folderu projektu. Biblioteki i ich wersje zapisano w `python/requirements.txt`.

Wymagany Python 3.10/3.11 jest zwykle najbezpieczniejszym wyborem dla MediaPipe.

```bash
cd python
python -m venv .venv
```

Windows:
```bash
.venv\Scripts\activate
```

Linux/macOS:
```bash
source .venv/bin/activate
```

```bash
pip install -r requirements.txt
```

W `gesture_tracker.py` ustaw:
- `SERIAL_PORT = "COM5"` na tym komputerze albo `/dev/ttyUSB0` na Linux
- `USE_SERIAL = True`

Jeżeli chcesz najpierw tylko sprawdzić tracking bez ESP32:
```python
USE_SERIAL = False
```

Uruchom:
```bash
python gesture_tracker.py
```

ESC kończy program.

## 2. ESP32 TX

Otwórz `esp32-transmitter/esp32-transmitter.ino`.

Najpierw wgraj program na ESP32 RX i odczytaj jego MAC z Serial Monitor. Wklej MAC do:

```cpp
uint8_t receiverMac[] = { ... };
```

Następnie wgraj TX.

TX:
- odbiera 5-bajtowy GesturePacket przez USB/UART,
- synchronizuje się na `0xAA`,
- wysyła pakiet przez ESP-NOW.

## 3. ESP32 RX

Biblioteki Arduino:
- ESP32 board package
- Adafruit GFX Library
- Adafruit SSD1306

RX używa OLED SSD1306 128×64 oraz wbudowanej diody LED na D2, bez serwa i zewnętrznych diod LED.
Adafruit BusIO instaluje się automatycznie jako zależność bibliotek OLED.

OLED:
- VCC -> 3.3 V
- GND -> GND
- SDA -> D23 (GPIO23)
- SCL -> D22 (GPIO22)
- adres wykrywany automatycznie: `0x3C` lub `0x3D`
- K1–K4 pozostają niepodłączone

Po odebraniu pakietu RX:
- pokazuje gest, confidence i numer sekwencji na OLED.

Po starcie ekran pokazuje `Waiting for TX...`, a po sekundzie utraty
wcześniej działającej komunikacji `TX disconnected`.
Confidence pochodzi z klasyfikacji lewej/prawej dłoni, nie z oceny gestu.
MAC RX `D0:EF:76:46:03:14` jest już wpisany do kodu nadajnika;
zaktualizowany program trzeba ponownie wgrać na TX.

Po stabilnym rozpoznaniu gestu przez 1 sekundę OLED pokazuje tę samą
wiadomość co Discord (bez polskich znaków, których nie zawiera podstawowa
czcionka OLED). Wbudowana dioda odbiornika na D2 sygnalizuje kategorię:

- FIST, POINTING i PEACE: 3 szybkie mignięcia,
- OPEN_HAND i THUMBS_UP: 1 długie mignięcie.

Ten sam gest nie uruchamia sygnału ponownie, dopóki dłoń nie zniknie na
co najmniej 0,5 sekundy lub nie zostanie stabilnie pokazany inny gest.

## Protokół

Pakiet ma dokładnie 5 bajtów:

```text
byte 0: 0xAA
byte 1: gesture_id
byte 2: confidence
byte 3: sequence_no low byte
byte 4: sequence_no high byte
```

Python używa little-endian:
`<BBBH`

TX i RX używają tej samej struktury z `#pragma pack(push, 1)`.

## Testowanie

### Test samego nadajnika przez USB

Zamknij aplikację kamery i Serial Monitor, aby zwolnić port COM5.
Z głównego folderu projektu uruchom w PowerShell:

```powershell
.\python\.venv\Scripts\python.exe python/test_transmitter.py --port COM5
```

Test resetuje TX i wysyła sześć gestów, sprawdzając dane wypisywane przez
firmware. Wynik `PASS` potwierdza odbiór przez UART i przyjęcie pakietów
do kolejki ESP-NOW, ale nie ich dostarczenie do RX. W `receiverMac`
wpisano MAC naszego odbiornika. Diagnostyka TX jest ograniczona
do jednego komunikatu na sekundę.

### Test całego zestawu

1. Włącz RX i sprawdź jego MAC.
2. Wpisz MAC do TX.
3. Wgraj RX.
4. Wgraj TX.
5. Podłącz TX do PC przez USB.
6. Zamknij Serial Monitor TX, aby Python miał dostęp do portu.
7. Uruchom Python.
8. Pokaż gest przed kamerą.
9. RX powinien wyświetlać gest na OLED.

Jeśli Python widzi gesty, ale RX nie reaguje:
- sprawdź COM,
- sprawdź MAC RX,
- sprawdź Serial Monitor,
- sprawdź, czy TX i RX mają zasilanie,
- sprawdź, czy obie płytki pracują w trybie WiFi STA.
