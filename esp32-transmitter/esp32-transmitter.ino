#include <Arduino.h>
#include <WiFi.h>
#include <esp_now.h>
#include <esp_mac.h>

#include "GesturePacket.h"


// ============================================================
// CONFIGURATION
// ============================================================

// Receiver MAC read from the RX board connected during setup.
uint8_t receiverMac[] = {
    0xD0, 0xEF, 0x76,
    0x46, 0x03, 0x14
};


// ============================================================
// ESP-NOW
// ============================================================

portMUX_TYPE deliveryMux = portMUX_INITIALIZER_UNLOCKED;
volatile bool deliveryReportPending = false;
volatile esp_now_send_status_t lastDeliveryStatus = ESP_NOW_SEND_FAIL;
volatile uint32_t deliveredPackets = 0;
volatile uint32_t failedPackets = 0;

void onDataSent(const esp_now_send_info_t* info, esp_now_send_status_t status)
{
    portENTER_CRITICAL(&deliveryMux);
    lastDeliveryStatus = status;
    if (status == ESP_NOW_SEND_SUCCESS) {
        deliveredPackets++;
    } else {
        failedPackets++;
    }
    deliveryReportPending = true;
    portEXIT_CRITICAL(&deliveryMux);
}

bool initEspNow()
{
    WiFi.mode(WIFI_STA);

    uint8_t ownMac[6]{};
    if (esp_read_mac(ownMac, ESP_MAC_WIFI_STA) == ESP_OK) {
        Serial.printf("[TX] Own MAC: %02X:%02X:%02X:%02X:%02X:%02X\n",
                      ownMac[0], ownMac[1], ownMac[2],
                      ownMac[3], ownMac[4], ownMac[5]);
    }

    if (esp_now_init() != ESP_OK) {
        Serial.println("[TX] ERROR: ESP-NOW init failed");
        return false;
    }

    if (esp_now_register_send_cb(onDataSent) != ESP_OK) {
        Serial.println("[TX] ERROR: could not register delivery callback");
        return false;
    }

    esp_now_peer_info_t peerInfo{};
    memcpy(peerInfo.peer_addr, receiverMac, 6);

    peerInfo.channel = 0;
    peerInfo.encrypt = false;

    if (esp_now_add_peer(&peerInfo) != ESP_OK) {
        Serial.println("[TX] ERROR: could not add RX peer");
        return false;
    }

    return true;
}


// ============================================================
// SETUP
// ============================================================

void setup()
{
    // USB serial connected to the PC/Python application.
    Serial.begin(115200);

    delay(500);

    Serial.println();
    Serial.println("[TX] Hand-Track transmitter starting...");

    if (!initEspNow()) {
        Serial.println("[TX] ESP-NOW unavailable.");
    } else {
        Serial.println("[TX] Ready.");
    }
}


// ============================================================
// UART FRAME PARSER
// ============================================================

bool readGesturePacket(GesturePacket& packet)
{
    while (Serial.available() > 0) {

        // Synchronize to 0xAA.
        if (Serial.peek() != 0xAA) {
            Serial.read();
            continue;
        }

        if (Serial.available() < (int)sizeof(GesturePacket)) {
            return false;
        }

        size_t readCount = Serial.readBytes(
            reinterpret_cast<char*>(&packet),
            sizeof(GesturePacket)
        );

        if (readCount != sizeof(GesturePacket)) {
            return false;
        }

        if (packet.header != 0xAA) {
            return false;
        }

        return true;
    }

    return false;
}


// ============================================================
// LOOP
// ============================================================

void loop()
{
    GesturePacket packet{};

    static uint32_t uartPackets = 0;
    static uint32_t sendErrors = 0;
    static unsigned long lastLogMillis = 0;

    if (readGesturePacket(packet)) {
        esp_err_t result = esp_now_send(
            receiverMac,
            reinterpret_cast<const uint8_t*>(&packet),
            sizeof(packet)
        );

        // ESP_OK here means queued; the callback below confirms delivery.
        uartPackets++;
        if (result != ESP_OK) {
            sendErrors++;
        }
        if (uartPackets == 1 || millis() - lastLogMillis >= 1000) {
            Serial.printf("[TX] UART packets=%lu gesture=%u confidence=%u seq=%u queue_result=%d errors=%lu\n",
                          (unsigned long)uartPackets, packet.gesture_id,
                          packet.confidence, packet.sequence_no, (int)result,
                          (unsigned long)sendErrors);
            lastLogMillis = millis();
        }
    }

    bool hasDeliveryReport = false;
    esp_now_send_status_t status = ESP_NOW_SEND_FAIL;
    uint32_t delivered = 0;
    uint32_t failed = 0;
    portENTER_CRITICAL(&deliveryMux);
    if (deliveryReportPending) {
        hasDeliveryReport = true;
        status = lastDeliveryStatus;
        delivered = deliveredPackets;
        failed = failedPackets;
        deliveryReportPending = false;
    }
    portEXIT_CRITICAL(&deliveryMux);

    static unsigned long lastDeliveryLogMillis = 0;
    if (hasDeliveryReport &&
        (delivered + failed == 1 || millis() - lastDeliveryLogMillis >= 1000)) {
        Serial.printf("[TX] ESP-NOW delivery=%s delivered=%lu failed=%lu\n",
                      status == ESP_NOW_SEND_SUCCESS ? "SUCCESS" : "FAIL",
                      (unsigned long)delivered, (unsigned long)failed);
        lastDeliveryLogMillis = millis();
    }

    delay(1);
}
