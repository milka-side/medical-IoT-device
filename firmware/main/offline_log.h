#pragma once

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include "esp_err.h"

esp_err_t offline_log_init(void);

void offline_log_session_start(uint32_t boot_id);

void offline_log_append(const char *line, size_t len);

bool offline_log_has_data(void);

bool offline_log_copy_to_sd(void);
