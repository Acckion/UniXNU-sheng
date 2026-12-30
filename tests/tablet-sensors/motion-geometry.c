/* SPDX-License-Identifier: BSD-2-Clause-Patent */
/* The quaternion and magnetic course are decoded from the actual 88-byte
 * DeviceMotion report. Use an independent, floating-point gravity oracle. */
#include <assert.h>
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include "SensorsCompass.h"

static float scalar(const uint8_t *p) {
    float out;
    memcpy(&out, p, sizeof out);
    assert(isfinite(out));
    return out;
}

static void check(double gx, double gy, double gz, int mx, int my, int mz, double expected) {
    const int32_t zero[] = {0, 0, 0};
    const int32_t mag[] = {mx * 65536, my * 65536, mz * 65536};
    const int32_t gravity[] = {(int32_t)(gx*65536), (int32_t)(gy*65536), (int32_t)(gz*65536)};
    uint8_t report[SNS_COMPASS_REPORT_BYTES];
    SnsCompass state;
    sns_compass_init(&state);
    sns_compass_set_mode(&state, SNS_COMPASS_MODE_FUSION);
    sns_compass_set_mag_cal(&state, zero, 3);
    for (int i = 1; i <= 160; ++i) {
        sns_compass_set_accel(&state, gravity);
        sns_compass_set_gyro_ts(&state, zero, 384000ull * i);
        sns_compass_set_mag(&state, mag, 3);
        assert(!sns_compass_build_report(&state, report, NULL));
    }
    assert(report[0] == 2 && (report[2] & 4));
    const double x = scalar(report+28), y = scalar(report+32);
    const double z = scalar(report+36), w = scalar(report+40);
    const double ax = -2*(x*z-w*y), ay = -2*(y*z+w*x), az = 2*(x*x+y*y)-1;
    const double course = scalar(report+68);
    fprintf(stderr, "gravity %.3f %.3f %.3f course %.2f\n", ax, ay, az, course);
    assert(fabs(x*x + y*y + z*z + w*w - 1) < .001);
    assert(fabs(ax-gx) < .015 && fabs(ay-gy) < .015 && fabs(az-gz) < .015);
    if (expected >= 0) {
        assert((report[2] & 8) && (report[3] & 0x24) == 0x24);
        assert(fabs(remainder(course - expected, 360)) < 1);
    }
}

int main(void) {
    check(0, 0, -1, 0, 30, -36, 0);
    check(0, 0, -1, -30, 0, -36, 90);
    check(0, 0, -1, 0, -30, -36, 180);
    check(0, 0, -1, 30, 0, -36, 270);
    /* Rotate gravity and the field together around each horizontal axis. */
    const double z = -sqrt(.75);
    for (int i = -1; i <= 1; i += 2) {
        check(.5*i, 0, z, 18*i, 30, -31, 0);
        check(0, .5*i, z, 0, 26+18*i, 15*i-31, 0);
    }
    puts("PASS RF01 four magnetic courses and +/-30 degree pitch and roll");
    return 0;
}
