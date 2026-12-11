#pragma once

typedef enum {
    MEASURE_NONE = 0,
    MEASURE_ECG = 1 << 0,
    MEASURE_VITALS = 1 << 1,
    MEASURE_TEMP = 1 << 2,
    MEASURE_ALL = MEASURE_ECG | MEASURE_VITALS | MEASURE_TEMP,
    CMD_SD_UPLOAD = 1 << 3,
    CMD_FORCE = 1 << 4,
} measure_cmd_t;

measure_cmd_t device_commands_parse(const char *body);
