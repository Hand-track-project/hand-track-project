#pragma once

#include <stdint.h>

#pragma pack(push, 1)

struct GesturePacket {
    uint8_t header;       // always 0xAA
    uint8_t gesture_id;   // 0..5
    uint8_t confidence;   // 0..100
    uint16_t sequence_no; // packet sequence
};

#pragma pack(pop)

static_assert(sizeof(GesturePacket) == 5, "GesturePacket must be 5 bytes");

enum GestureId : uint8_t {
    GESTURE_NONE = 0,
    GESTURE_FIST = 1,
    GESTURE_OPEN_HAND = 2,
    GESTURE_POINTING = 3,
    GESTURE_PEACE = 4,
    GESTURE_THUMBS_UP = 5
};
