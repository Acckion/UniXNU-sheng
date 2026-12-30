/* SPDX-License-Identifier: BSD-2-Clause-Patent */
#pragma once
#include <stdint.h>
#include "QcomQrtr.h"

#ifdef __cplusplus
extern "C" {
#endif

/* Only the existing ADSP receive thread calls the router entry points. */
int sheng_motion_enabled(void);
void sheng_motion_attach(QcomQrtr *router);
void sheng_motion_link_down(void);
void sheng_motion_display(int active);

/* IOHID callbacks only enqueue requests. The worker owns the SSC state,
 * all sensor publication and all report buffers. */
int sheng_motion_request(unsigned kind, uint32_t interval);
int sheng_motion_feature(unsigned kind, const uint8_t *bytes, uint32_t length);
void sheng_motion_fusion_request(uint32_t usage, uint32_t interval);
int sheng_motion_last(uint8_t reply[9]);
void sheng_motion_begin(void);
uint32_t sheng_motion_step(void);
int sheng_motion_ready(void);

/* Implemented by the kernel adapter, substituted in the host replay. */
uint64_t sheng_motion_now_us(void);
void sheng_motion_signal(void);
int sheng_motion_publish(unsigned kind);
int sheng_motion_report(unsigned kind, const uint8_t *data, uint32_t length);

enum {
    MOTION_LINK, MOTION_FOUND, MOTION_PUBLISHED, MOTION_ACTIVE, MOTION_SCREEN,
    MOTION_ACCEL, MOTION_GYRO, MOTION_MAG, MOTION_ORIENT, MOTION_FUSION,
    MOTION_STATE, MOTION_DROPS, MOTION_HID_ERRORS, MOTION_SSC_ERRORS,
    MOTION_REQUESTS, MOTION_SPU, MOTION_GENERATION, MOTION_CALIBRATION,
    MOTION_NORTH, MOTION_COUNT
};
extern uint32_t native_motion_stats[MOTION_COUNT];

/* Preserve the 28-word USB layout. Retired SPU client, timed sampling
 * and per-axis magnitude slots stay zero for existing readers. */
enum {
    MS_VERSION, MS_DRIVER, MS_SPU_OPEN, MS_SPU_OK, MS_SPU_COMMAND,
    MS_READS, MS_REPORTS, MS_POSES, MS_REPLAYS, MS_AUTO_REPLAYS, MS_PROBE,
    MS_LEFT_MS, MS_GYRO_SAMPLES, MS_MAG_SAMPLES, MS_GYRO_PEAK_MRAD,
    MS_MAG_MIN_NT, MS_MAG_MAX_NT, MS_MAG_CHANGES, MS_FUSED, MS_NORTH,
    MS_EPOCH, MS_SPU_CLOSE, MS_READ_READY, MS_RESET_REPORTS, MS_REQUESTED,
    MS_HID_STATE, MS_HID_CHANGES, MS_HID_INVALID, MS_COUNT
};
enum {
    MS_DRIVER_BOUND = 1, MS_DRIVER_ORIENTATION = 2, MS_DRIVER_CLIENT = 4,
    MS_DRIVER_USAGE = 8, MS_DRIVER_ELEMENTS = 16
};
extern uint32_t sheng_motion_detail[MS_COUNT];

/* Intervals, total requests and starts for each of the five inputs. */
enum {
    SD_VERSION, SD_BOUND, SD_USAGE, SD_CLIENT, SD_CHILD, SD_CLOCK64, SD_TIMED,
    SD_ACCEL_US, SD_GYRO_US, SD_MAG_US, SD_DEV_US, SD_COMPASS_US,
    SD_ACCEL_CALLS, SD_GYRO_CALLS, SD_MAG_CALLS, SD_DEV_CALLS, SD_COMPASS_CALLS,
    SD_ACCEL_ON, SD_GYRO_ON, SD_MAG_ON, SD_DEV_ON, SD_COMPASS_ON,
    SD_DEV_EVENTS, SD_COMPASS_EVENTS, SD_BAD_FEATURES, SD_COUNT
};
extern uint32_t sheng_motion_delivery[SD_COUNT];
/* Called once by the worker, before discovery or any publication retries. */
void sheng_motion_start_ui(void);
void sheng_motion_driver_state(unsigned flags, uint64_t client);
int sheng_motion_input_report(uint8_t report[10]);

#ifdef __cplusplus
}
#endif
