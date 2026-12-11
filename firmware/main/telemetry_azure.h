#pragma once

#include <stdbool.h>
#include <stddef.h>

#include "device_commands.h"
#include "esp_err.h"

esp_err_t telemetry_azure_init(void);

bool telemetry_azure_is_connected(void);

esp_err_t telemetry_azure_publish(const char *json_body, size_t len, bool idle, bool reliable, int *out_msg_id);

typedef enum {
    AZURE_MSG_PENDING,
    AZURE_MSG_DELIVERED,
    AZURE_MSG_LOST,
} azure_msg_state_t;
azure_msg_state_t telemetry_azure_msg_state(int msg_id);

typedef int (*azure_command_handler_t)(measure_cmd_t cmds, char *reason, size_t reason_cap);
void telemetry_azure_set_command_handler(azure_command_handler_t handler);
