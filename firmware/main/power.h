#pragma once

#include <stdbool.h>

#include "driver/gpio.h"

// Power management: CPU 40-160 MHz (+ light sleep with MIOT_LIGHT_SLEEP) - full speed while measuring
// ECG or pulse, while a computer is attached over USB, and for 30 s after every reset.
void power_init(void);
// network_busy: not connected to Wi-Fi/Azure yet, or a message is still going out - stay awake.
void power_update(bool measuring, bool network_busy);

// Lets a button (high while pressed) wake the chip from light sleep, in
// addition to its normal GPIO interrupt.
void power_enable_button_wakeup(gpio_num_t pin);
