#pragma once

#include <stdbool.h>

#include "driver/gpio.h"

// Power management: the CPU clock drops from 160 to 40 MHz when there is
// nothing to do, and with CONFIG_MIOT_LIGHT_SLEEP the chip light-sleeps
// between the once-a-second telemetry ticks (Wi-Fi keeps its connection
// through modem sleep). Peripherals, RAM and all state are kept; a GPIO
// interrupt, a timer or Wi-Fi wakes it within a millisecond or so.
//
// The chip stays fully awake (160 MHz, no light sleep):
//  - while ECG or pulse/SpO2 is measuring: ECG needs every DRDY interrupt
//    at 800 Hz on time, the MAX30102 is polled every 10 ms;
//  - while a computer is attached over USB, and for the first 30 s after
//    every reset: the USB Serial/JTAG port stops working in light sleep, so
//    flashing and the serial log work exactly as without power management.
//    On a battery or a USB charger there is no computer, and the savings
//    apply.
//
// Call power_init() early in app_main, power_update() once a second.
void power_init(void);
void power_update(bool measuring);

// Lets a button (high while pressed) wake the chip from light sleep, in
// addition to its normal GPIO interrupt.
void power_enable_button_wakeup(gpio_num_t pin);
