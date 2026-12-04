#pragma once

#include <stdbool.h>
#include <stdint.h>

// "Завантажити дані з SD": sends every meas_* file to the server, oldest first, and deletes each
// once confirmed. Blocks; call from the sender task while nothing is measuring.
bool sd_upload_all(uint32_t boot_id);
