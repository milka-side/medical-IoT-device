#pragma once

#include <stdbool.h>

#include "esp_err.h"

esp_err_t wifi_connect_start(void);

bool wifi_connect_is_up(void);

void wifi_connect_set_power_save(bool enable);
