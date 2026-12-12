#include <Arduino.h>
#include <WiFi.h>
#include <esp_now.h>
#include <esp_mac.h>
#include <Wire.h>
#include <Adafruit_GFX.h>
#include <Adafruit_SSD1306.h>
#include "GesturePacket.h"

constexpr int OLED_SCL = 22;
constexpr int STATUS_LED = 2;
constexpr unsigned long GESTURE_STABLE_MS = 1000;
constexpr unsigned long GESTURE_REARM_MS = 500;
Adafruit_SSD1306 display(128, 64, &Wire, -1);
bool displayReady = false;

uint8_t candidateGesture = GESTURE_NONE;
uint8_t displayedGesture = GESTURE_NONE;
unsigned long candidateSince = 0;

bool ledOn = false;
uint8_t ledPulsesRemaining = 0;
unsigned long ledNextChange = 0;
unsigned long ledOnDuration = 0;
unsigned long ledOffDuration = 0;

// Both the WiFi task and loop hold this lock when accessing the mailbox.
portMUX_TYPE packetMux = portMUX_INITIALIZER_UNLOCKED;
GesturePacket latestPacket{};
bool packetReady = false;
unsigned long lastPacketMillis = 0;
bool linkActive = false;

void onDataRecv(const esp_now_recv_info_t* info, const uint8_t* data, int len)
{
    if (len != sizeof(GesturePacket)) return;
    GesturePacket packet{};
    memcpy(&packet, data, sizeof(packet));
    if (packet.header != 0xAA || packet.gesture_id > GESTURE_THUMBS_UP ||
        packet.confidence > 100) return;
    portENTER_CRITICAL(&packetMux);
    latestPacket = packet;
    packetReady = true;
    portEXIT_CRITICAL(&packetMux);
}

const char* gestureName(uint8_t id)
{
    switch (id) {
        case GESTURE_FIST: return "FIST";
        case GESTURE_OPEN_HAND: return "OPEN HAND";
        case GESTURE_POINTING: return "POINTING";
        case GESTURE_PEACE: return "PEACE";
        case GESTURE_THUMBS_UP: return "THUMBS UP";
        default: return "NONE";
    }
}

void showStatus(const char* message)
{
    if (!displayReady) return;
    display.clearDisplay();
    display.setTextColor(SSD1306_WHITE);
    display.setTextSize(1);
    display.setCursor(0, 0);
    display.println("HAND-TRACK RX");
    display.setCursor(0, 24);
    display.println(message);
    display.display();
}

void showGestureMessage(uint8_t gestureId)
{
    if (!displayReady) return;
    display.clearDisplay();
    display.setTextColor(SSD1306_WHITE);
    display.setTextSize(1);
    display.setCursor(0, 0);
    display.println("HAND-TRACK");
    display.drawLine(0, 10, 127, 10, SSD1306_WHITE);

    switch (gestureId) {
        case GESTURE_FIST:
            display.setCursor(0, 16);
            display.println("POTRZEBUJE");
            display.setCursor(0, 29);
            display.println("SKORZYSTAC Z");
            display.setTextSize(2);
            display.setCursor(0, 42);
            display.println("TOALETY");
            break;
        case GESTURE_OPEN_HAND:
            display.setTextSize(2);
            display.setCursor(24, 25);
            display.println("WITAJ!");
            break;
        case GESTURE_POINTING:
            display.setTextSize(2);
            display.setCursor(0, 17);
            display.println("MUSZE SIE");
            display.setCursor(30, 40);
            display.println("NAPIC");
            break;
        case GESTURE_PEACE:
            display.setCursor(0, 18);
            display.println("POTRZEBUJE");
            display.setTextSize(2);
            display.setCursor(28, 35);
            display.println("POMOCY");
            break;
        case GESTURE_THUMBS_UP:
            display.setTextSize(2);
            display.setCursor(10, 16);
            display.println("WSZYSTKO");
            display.setCursor(4, 39);
            display.println("W PORZADKU");
            break;
        default:
            display.setCursor(0, 24);
            display.println("Waiting for gesture...");
            break;
    }
    display.display();
}

void startLedPattern(uint8_t gestureId)
{
    const bool positive = gestureId == GESTURE_OPEN_HAND ||
                          gestureId == GESTURE_THUMBS_UP;
    ledPulsesRemaining = positive ? 1 : 3;
    ledOnDuration = positive ? 1000 : 150;
    ledOffDuration = 150;
    ledOn = true;
    digitalWrite(STATUS_LED, HIGH);
    ledNextChange = millis() + ledOnDuration;
}

void updateLedPattern()
{
    if (ledPulsesRemaining == 0 ||
        static_cast<int32_t>(millis() - ledNextChange) < 0) return;

    if (ledOn) {
        digitalWrite(STATUS_LED, LOW);
        ledOn = false;
        ledPulsesRemaining--;
        if (ledPulsesRemaining > 0) {
            ledNextChange = millis() + ledOffDuration;
        }
    } else {
        digitalWrite(STATUS_LED, HIGH);
        ledOn = true;
        ledNextChange = millis() + ledOnDuration;
    }
}

void processGesture(uint8_t gestureId)
{
    const unsigned long now = millis();
    if (gestureId != candidateGesture) {
        candidateGesture = gestureId;
        candidateSince = now;
        return;
    }

    const unsigned long heldFor = now - candidateSince;
    if (gestureId == GESTURE_NONE) {
        if (displayedGesture != GESTURE_NONE && heldFor >= GESTURE_REARM_MS) {
            displayedGesture = GESTURE_NONE;
            showStatus("Waiting for gesture...");
        }
        return;
    }

    if (gestureId != displayedGesture && heldFor >= GESTURE_STABLE_MS) {
        displayedGesture = gestureId;
        showGestureMessage(gestureId);
        startLedPattern(gestureId);
        Serial.printf("[RX] alert gesture=%u pattern=%s\n", gestureId,
                      (gestureId == GESTURE_OPEN_HAND ||
                       gestureId == GESTURE_THUMBS_UP) ? "LONG" : "3xFAST");
    }
}

void setup()
{
    Serial.begin(115200);
    pinMode(STATUS_LED, OUTPUT);
    digitalWrite(STATUS_LED, LOW);
    delay(500);
    Serial.println("\n[RX] Hand-Track OLED receiver starting...");
    // Probe the selected D23 wiring and the ESP32 default D21 wiring.
    int oledSda = -1;
    uint8_t address = 0;
    for (int candidateSda : {23, 21}) {
        Wire.end();
        Wire.begin(candidateSda, OLED_SCL);
        Wire.setTimeOut(50);
        for (uint8_t candidateAddress : {0x3C, 0x3D}) {
            Wire.beginTransmission(candidateAddress);
            if (Wire.endTransmission() == 0) {
                oledSda = candidateSda;
                address = candidateAddress;
                break;
            }
        }
        if (address != 0) break;
    }
    if (address != 0) {
        // Keep our explicit SDA/SCL configuration.
        displayReady = display.begin(SSD1306_SWITCHCAPVCC, address, false, false);
    }
    if (displayReady) {
        Serial.printf("[RX] OLED ready: address=0x%02X SDA=%d SCL=%d\n",
                      address, oledSda, OLED_SCL);
        showStatus("Waiting for TX...");
    } else {
        Serial.println("[RX] OLED unavailable on SDA=23/21, SCL=22. Check wiring and solder joints.");
    }

    WiFi.mode(WIFI_STA);
    uint8_t mac[6]{};
    if (esp_read_mac(mac, ESP_MAC_WIFI_STA) == ESP_OK) {
        Serial.printf("[RX] MAC: %02X:%02X:%02X:%02X:%02X:%02X\n",
                      mac[0], mac[1], mac[2], mac[3], mac[4], mac[5]);
    }
    if (esp_now_init() != ESP_OK || esp_now_register_recv_cb(onDataRecv) != ESP_OK) {
        Serial.println("[RX] ERROR: ESP-NOW initialization failed");
        showStatus("ESP-NOW error");
        return;
    }
    Serial.println("[RX] Ready.");
}

void loop()
{
    GesturePacket packet{};
    bool hasPacket = false;
    portENTER_CRITICAL(&packetMux);
    if (packetReady) {
        packet = latestPacket;
        packetReady = false;
        hasPacket = true;
    }
    portEXIT_CRITICAL(&packetMux);

    static unsigned long lastLogMillis = 0;
    if (hasPacket) {
        lastPacketMillis = millis();
        if (!linkActive || millis() - lastLogMillis >= 1000) {
            Serial.printf("[RX] gesture=%u confidence=%u seq=%u\n",
                          packet.gesture_id, packet.confidence, packet.sequence_no);
            lastLogMillis = millis();
        }
        linkActive = true;
        processGesture(packet.gesture_id);
    }
    if (linkActive && millis() - lastPacketMillis > 1000) {
        linkActive = false;
        candidateGesture = GESTURE_NONE;
        displayedGesture = GESTURE_NONE;
        candidateSince = millis();
        showStatus("TX disconnected");
        Serial.println("[RX] Communication timeout");
    }
    updateLedPattern();
    delay(1);
}
