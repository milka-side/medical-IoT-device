#pragma once

#include <stdbool.h>

#include "driver/gpio.h"

void power_init(void);
void power_update(bool measuring, bool network_busy);

void power_enable_button_wakeup(gpio_num_t pin);
