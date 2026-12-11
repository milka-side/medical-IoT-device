#pragma once

#include <stdbool.h>
#include <stddef.h>
#include <stdio.h>

#include "driver/spi_master.h"
#include "esp_err.h"

esp_err_t sd_logger_init(spi_host_device_t host, int cs_gpio);

bool sd_logger_is_mounted(void);

bool sd_logger_reinit(void);

bool sd_logger_file_begin(void);

bool sd_logger_file_write(const void *data, size_t len);

bool sd_logger_file_end(void);

int sd_logger_pending_files(void);

bool sd_logger_oldest_file(int *index, long *size);
FILE *sd_logger_open_read(int index);
bool sd_logger_delete(int index);
void sd_logger_file_name(int index, char *out, size_t cap);
