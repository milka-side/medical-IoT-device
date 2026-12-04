#pragma once

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include "esp_err.h"

// Flash buffer for measurement data that didn't reach Azure; copied to the SD card after the
// measurement, because the card can't be written while the ADS1293 converts.

esp_err_t offline_log_init(void);

// Marks the start of a measurement: the next line gets a header (device, boot, uptime[, epoch]).
void offline_log_session_start(uint32_t boot_id);

// Appends one telemetry JSON line (newline added).
void offline_log_append(const char *line, size_t len);

bool offline_log_has_data(void);

// Copies the buffer to a new file on the SD card and empties it.
bool offline_log_copy_to_sd(void);
