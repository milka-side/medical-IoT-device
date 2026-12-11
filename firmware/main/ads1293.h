#pragma once

#include <stdbool.h>
#include <stdint.h>

#include "driver/spi_master.h"
#include "esp_err.h"

esp_err_t ads1293_init(spi_host_device_t host, int cs_gpio, int miso_gpio, int bus_miso_gpio);

esp_err_t ads1293_start_conversion(void);
esp_err_t ads1293_stop_conversion(void);

esp_err_t ads1293_read_lead_off(uint8_t *out_mask);

uint32_t ads1293_take_duplicate_count(void);

esp_err_t ads1293_read_sample(int32_t *out_sample, uint32_t timeout_ms);
