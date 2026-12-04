#pragma once

#include <stdbool.h>
#include <stddef.h>

#include "esp_err.h"

// HTTP is used only for "Завантажити дані з SD": live telemetry and
// dashboard commands go through Azure IoT Hub (telemetry_azure.h).

// Sends one piece of an SD-card file to POST /api/sd-upload (in order; `last` ends the file).
// ESP_OK only once the server confirmed the piece.
esp_err_t telemetry_http_upload_part(const char *file_name, int part, bool last, uint32_t boot_id,
                                     long long uptime_s, const char *data, size_t len);
