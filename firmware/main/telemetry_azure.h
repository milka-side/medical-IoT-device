#pragma once

#include <stdbool.h>
#include <stddef.h>

#include "device_commands.h"
#include "esp_err.h"

// Azure IoT Hub over MQTT/TLS (port 8883) with a SAS token built from the device connection
// string and renewed every 24 h (needs SNTP time). Direct methods carry dashboard commands.
esp_err_t telemetry_azure_init(void);

// True while connected to the hub (always true when Azure is disabled, so it never blocks sleep).
bool telemetry_azure_is_connected(void);

// Publishes telemetry: reliable = QoS 1 (id in *out_msg_id), else QoS 0; idle messages go at most once
// per CONFIG_MIOT_AZURE_IDLE_PERIOD_S. Error while not connected, so the caller keeps data for SD.
esp_err_t telemetry_azure_publish(const char *json_body, size_t len, bool idle, bool reliable, int *out_msg_id);

// Fate of a QoS 1 message: pending, acknowledged by the hub, or given up by the MQTT client.
typedef enum {
    AZURE_MSG_PENDING,
    AZURE_MSG_DELIVERED,
    AZURE_MSG_LOST,
} azure_msg_state_t;
azure_msg_state_t telemetry_azure_msg_state(int msg_id);

// Direct method "command" ({"commands":["all"]}): the handler runs on the MQTT task, must be quick and
// returns the status for the server (200 accepted, 4xx refused) with an optional reason.
typedef int (*azure_command_handler_t)(measure_cmd_t cmds, char *reason, size_t reason_cap);
void telemetry_azure_set_command_handler(azure_command_handler_t handler);
