# AIDA head/body wire protocol v1

This document is the reference for the ESP-NOW binary protocol implemented by `lib/aida_core`. All integer fields are little endian. One packet must fit the ESP-NOW payload limit of 250 bytes.

The 2026-12-23 production head has no round LCD. The head display role, face command, motion cue, and IMU telemetry remain in protocol version 1 for compatibility with the legacy display implementation. The production XIAO camera node does not execute face commands or emit IMU telemetry.

## Packet envelope

| Offset | Size | Field | Value |
| --- | ---: | --- | --- |
| 0 | 2 | magic | `0xA1DA`, stored as `DA A1` |
| 2 | 1 | protocol version | `1` |
| 3 | 1 | message type | table below |
| 4 | 1 | sender role | table below |
| 5 | 1 | flags | bit 0 is `ack_requested`; other bits are reserved |
| 6 | 2 | sequence | sender-local uint16 sequence |
| 8 | 4 | timestamp | sender `millis()` value in milliseconds |
| 12 | 1 | payload length | 0 to 234 |
| 13 | 1 | reserved | 0 |
| 14 | n | payload | typed payload |
| 14+n | 2 | CRC16-CCITT | poly `0x1021`, init `0xFFFF`, no final xor, little endian |

The CRC covers the 14-byte header and the payload, not the CRC bytes. Receivers reject short packets, packets over 250 bytes, bad magic, unsupported versions, unknown message types, length mismatches, and CRC mismatches. Sequence numbers detect reordering and loss. They do not make delivery reliable.

## Roles and message types

Roles:

| Value | Role |
| ---: | --- |
| 1 | body |
| 2 | head display |
| 3 | head camera |

Message types:

| Value | Type | Payload size |
| ---: | --- | --- |
| `0x01` | face command | 10 |
| `0x02` | motion cue | 6 |
| `0x03` | camera control | 8 |
| `0x04` | acknowledgement | 8 |
| `0x05` | heartbeat | 10 |
| `0x06` | IMU telemetry | 14 |
| `0x07` | camera metadata | 23 |
| `0x08` | camera chunk | 21 to 234 |
| `0x09` | error/event report | 5 to 234 |
| `0x0A` | pairing announce | 15 |
| `0x0B` | camera/ToF fusion target | 22 |

## Face command payload

| Offset | Size | Field |
| --- | ---: | --- |
| 0 | 2 | command id |
| 2 | 1 | face state: 0 neutral, 1 happy, 2 attentive, 3 concerned, 4 sleepy |
| 3 | 1 | intensity, 0 to 100 percent |
| 4 | 1 | base brightness, 0 to 255 |
| 5 | 1 | blink enabled, 0 or 1 |
| 6 | 2 | duration in ms, 0 means indefinite |
| 8 | 2 | transition time in ms |

A nonzero duration expires to neutral with a 250 ms transition. Sleepy scales the commanded brightness to 55 percent at full intensity.

## Motion cue payload

| Offset | Size | Field |
| --- | ---: | --- |
| 0 | 2 | command id |
| 2 | 1 | cue: 0 nod, 1 deny, 2 joy, 3 prompt, 4 retreat |
| 3 | 1 | intensity, 0 to 100 percent |
| 4 | 2 | duration in ms |

The display node maps motion cues to face expressions. Body motion execution remains body firmware responsibility.

## Camera control payload

| Offset | Size | Field |
| --- | ---: | --- |
| 0 | 2 | command id |
| 2 | 1 | action: 0 stop, 1 start, 2 capture once, 3 configure |
| 3 | 1 | frame size: 0 QVGA, 1 CIF, 2 VGA |
| 4 | 1 | JPEG quality, 0 to 63; lower is higher quality |
| 5 | 1 | frames per second, 0 to 30; 0 keeps the current rate |
| 6 | 2 | maximum chunk data bytes |

The camera node clamps chunk data to the 214-byte maximum imposed by the chunk header and packet envelope. Defaults are QVGA, quality 12, 3 fps, and 200 data bytes per chunk. Start, capture once, and configure use the complete frame size and quality fields in the command. The XIAO node boots with streaming stopped. `Start` enables streaming for at most 10 seconds, then the node returns to idle. `CaptureOnce` is the low-power normal path.

## Acknowledgement payload

| Offset | Size | Field |
| --- | ---: | --- |
| 0 | 2 | acknowledged packet sequence |
| 2 | 1 | acknowledged message type |
| 3 | 1 | status: 0 ok, 1 unsupported, 2 invalid, 3 busy, 4 failed |
| 4 | 2 | command id, or 0 |
| 6 | 2 | detail code, or 0 |

Nodes acknowledge valid and invalid command messages. Telemetry and camera data are not acknowledged.

## Heartbeat payload

| Offset | Size | Field |
| --- | ---: | --- |
| 0 | 4 | uptime in ms |
| 4 | 2 | battery voltage in mV, 0 when unavailable |
| 6 | 1 | node state: 0 booting, 1 pairing, 2 ready, 3 degraded |
| 7 | 1 | camera state: 0 unavailable, 1 idle, 2 streaming, 3 error |
| 8 | 1 | current target face state |
| 9 | 1 | error count, saturating at 255 |

Both head nodes send one heartbeat per second. The display node reports an approximate battery voltage. The XIAO node reports 0 mV because the LCD-less production head has no battery voltage divider.

## IMU telemetry payload

The display node sends this payload at 10 Hz when QMI8658 is available. Values are signed little-endian int16.

| Offset | Size | Field |
| --- | ---: | --- |
| 0 | 2 | acceleration X in mg |
| 2 | 2 | acceleration Y in mg |
| 4 | 2 | acceleration Z in mg |
| 6 | 2 | gyroscope X in 0.1 degrees per second |
| 8 | 2 | gyroscope Y in 0.1 degrees per second |
| 10 | 2 | gyroscope Z in 0.1 degrees per second |
| 12 | 2 | temperature in centi-degrees Celsius |

The configured sensor ranges are ±8 g and ±512 dps. Axis orientation depends on final head mounting and is not defined by this protocol.

## Camera metadata payload

| Offset | Size | Field |
| --- | ---: | --- |
| 0 | 2 | frame id |
| 2 | 2 | width in pixels |
| 4 | 2 | height in pixels |
| 6 | 1 | format, 1 is JPEG |
| 7 | 4 | total frame size in bytes |
| 11 | 2 | total chunk count |
| 13 | 4 | IEEE CRC32 of the complete frame |
| 17 | 4 | capture timestamp in sender ms |
| 21 | 1 | JPEG quality |
| 22 | 1 | configured frames per second |

Metadata is descriptive. Reassembly does not depend on it because every chunk carries the same frame parameters.

## Camera chunk payload

| Offset | Size | Field |
| --- | ---: | --- |
| 0 | 2 | frame id |
| 2 | 1 | format, 1 is JPEG |
| 3 | 1 | chunk flags, currently 0 |
| 4 | 2 | chunk index |
| 6 | 2 | total chunk count |
| 8 | 4 | byte offset in frame |
| 12 | 4 | total frame size in bytes |
| 16 | 4 | IEEE CRC32 of the complete frame |
| 20 | n | JPEG bytes |

The maximum `n` is 214. Chunks may arrive out of order. The receiver rejects malformed geometry, inconsistent frame parameters, overlaps, oversize frames, and CRC32 mismatches. Duplicate chunks are ignored. An incomplete frame expires after 1 second without progress. The default reassembly limits are 96 KiB and 512 chunks per frame.

## Error/event report payload

| Offset | Size | Field |
| --- | ---: | --- |
| 0 | 1 | severity: 0 info, 1 warning, 2 error, 3 fatal |
| 1 | 2 | node-local error code |
| 3 | 1 | origin role |
| 4 | 1 | UTF-8 message length |
| 5 | n | truncated UTF-8 message |

The message is diagnostic text, not a stable machine schema. Use severity, origin, and error code for automated handling.

## Camera/ToF fusion target payload

The production XIAO head camera node uses this compact summary for camera × VL53L5CX fusion. It is a summary, not a raw 8×8 ranging frame. Angles are centidegrees. Bearing azimuth and goal yaw are positive toward robot left. Goal translation uses the body frame: `goal_forward_mm` is body +X forward and `goal_left_mm` is body +Y left. Distances are millimetres.

| Offset | Size | Field |
| --- | ---: | --- |
| 0 | 2 | fusion frame id |
| 2 | 1 | flags, table below |
| 3 | 1 | range status: 0 ok, 1 out of ToF FoV, 2 no valid range |
| 4 | 2 | face bearing azimuth in centidegrees, positive left |
| 6 | 2 | face bearing elevation in centidegrees, positive up |
| 8 | 2 | fused target range in mm, 0 when invalid |
| 10 | 2 | nearest non-table obstacle range in mm, 0 when none |
| 12 | 1 | obstacle sector bitmask for ToF columns 0..7 |
| 13 | 1 | table-edge sector bitmask for ToF columns 0..7 |
| 14 | 2 | signed goal forward in mm (body +X) |
| 16 | 2 | signed goal left in mm (body +Y) |
| 18 | 2 | goal yaw in centidegrees, positive left/CCW |
| 20 | 1 | valid zone count used in the target median |
| 21 | 1 | reserved, 0 |

Flag bits:

| Bit | Meaning |
| ---: | --- |
| 0 | range valid |
| 1 | bearing outside ToF FoV; body should yaw toward the bearing before expecting a range |
| 2 | obstacle present |
| 3 | table edge present |
| 4 | table edge lies in the commanded goal direction |
| 5 | goal fields valid |

The body treats bit 4 together with bit 3 as a safety stop. Otherwise, when bit 5 is set it passes the signed goal translation and yaw to `RlPolicyController::setGoal(x_m, y_m, yaw_rad, now_ms)` after unit conversion. Bits 6 and 7 are reserved and reject the payload when set.

## Pairing announce payload

| Offset | Size | Field |
| --- | ---: | --- |
| 0 | 1 | announced role |
| 1 | 1 | minimum supported protocol version |
| 2 | 1 | maximum supported protocol version |
| 3 | 2 | capability bits, currently 0 |
| 5 | 6 | sender MAC address |
| 11 | 4 | random nonce |

A head node broadcasts this message every 2 seconds, including after pairing, so the body can recover discovery after reboot or packet loss. When it receives any valid version 1 packet from a body role sender, it adds that sender as the encrypted unicast body peer and does not replace the peer until reboot. When `AIDA_BODY_MAC` is configured, only that MAC can latch as the body peer. Broadcast remains the fallback path when no body peer is known.

Unicast peers use ESP-NOW encryption. The build supplies a 16-byte PMK as `AIDA_ESP_NOW_PMK` and a 16-byte LMK as `AIDA_ESP_NOW_LMK`, each as 32 hexadecimal characters. Broadcast pairing announcements cannot be encrypted, so deployments should configure `AIDA_BODY_MAC` when the body MAC is known.

## Compatibility rules

- Receivers must reject a packet whose version is not 1.
- Senders must not exceed 250 bytes per ESP-NOW packet.
- New payload fields require a new protocol version or a new message type.
- Reserved bytes and bits must be sent as 0.
- A receiver may ignore message types it does not use, but command messages should receive an unsupported acknowledgement when practical.
