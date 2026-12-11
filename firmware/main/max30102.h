#pragma once

#include <stdbool.h>
#include "driver/i2c_master.h"
#include "esp_err.h"

esp_err_t max30102_init(i2c_master_bus_handle_t bus);

esp_err_t max30102_start(void);
esp_err_t max30102_stop(void);

esp_err_t max30102_poll(void);

esp_err_t max30102_estimate_vitals(int *out_hr_bpm, int *out_spo2_pct, bool *out_valid);

typedef struct {
    double ir_dc, ir_ac, red_dc, red_ac;
    double ratio;
    double hr;
    double quality;
    bool finger;
    bool pulse_ok;
} max30102_debug_t;

void max30102_get_debug(max30102_debug_t *out);
