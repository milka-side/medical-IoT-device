#pragma once

#include <stdbool.h>
#include <stddef.h>
#include <stdio.h>

#include "driver/spi_master.h"
#include "esp_err.h"

// microSD card (FAT, /sdcard): one meas_NNNNN.jsonl per measurement, never overwritten or formatted.
// Not written during a measurement (shared SPI bus with the ADS1293). Call from one task only.

// Mounts the card; on failure logging is just unavailable for now -
// sd_logger_file_begin() retries the mount.
esp_err_t sd_logger_init(spi_host_device_t host, int cs_gpio);

bool sd_logger_is_mounted(void);

// Unmounts and re-initialises the card: after the ADS1293 has run on the shared bus the card stops
// answering until a fresh init, so this runs before every batch of card work.
bool sd_logger_reinit(void);

// Creates the next meas_NNNNN.jsonl. False if there's no usable card.
bool sd_logger_file_begin(void);

// Appends raw bytes to the open file. False (and the file is dropped) on a
// write error.
bool sd_logger_file_write(const void *data, size_t len);

// Closes the file, making it complete on the card. False on error.
bool sd_logger_file_end(void);

// Number of non-empty measurement files on the card waiting to be sent to
// the server; -1 while no card is mounted.
int sd_logger_pending_files(void);

// --- uploading (web/server.js /api/sd-upload, see sd_upload.c) ---

// Lowest-numbered measurement file: its number and size. False if none.
bool sd_logger_oldest_file(int *index, long *size);
// Opens measurement file `index` for reading (NULL on error).
FILE *sd_logger_open_read(int index);
// Deletes measurement file `index` (after the server confirmed it).
bool sd_logger_delete(int index);
// "meas_00012.jsonl"
void sd_logger_file_name(int index, char *out, size_t cap);
