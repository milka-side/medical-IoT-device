#include "power.h"

#include "esp_log.h"
#include "esp_sleep.h"
#include "esp_timer.h"

#if CONFIG_PM_ENABLE
#include "driver/usb_serial_jtag.h"
#include "esp_pm.h"
#endif

static const char *TAG = "power";

// Awake period after every reset, so flashing right after a reset works even
// before the USB connection is detected.
#define BOOT_AWAKE_US (30LL * 1000 * 1000)

#if CONFIG_PM_ENABLE

typedef struct {
    esp_pm_lock_handle_t no_sleep, cpu_max;
    bool held;
    const char *name;
} awake_lock_t;

static awake_lock_t s_measuring = {.name = "measuring"};
static awake_lock_t s_usb = {.name = "usb_host"};
static esp_pm_lock_handle_t s_net_lock; // no light sleep while (re)connecting or sending
static bool s_net_held;

static void awake_create(awake_lock_t *l)
{
    esp_pm_lock_create(ESP_PM_NO_LIGHT_SLEEP, 0, l->name, &l->no_sleep);
    esp_pm_lock_create(ESP_PM_CPU_FREQ_MAX, 0, l->name, &l->cpu_max);
}

static void awake_set(awake_lock_t *l, bool want)
{
    if (want == l->held || l->no_sleep == NULL || l->cpu_max == NULL) {
        return;
    }
    l->held = want;
    if (want) {
        esp_pm_lock_acquire(l->no_sleep);
        esp_pm_lock_acquire(l->cpu_max);
    } else {
        esp_pm_lock_release(l->cpu_max);
        esp_pm_lock_release(l->no_sleep);
    }
}

void power_init(void)
{
    esp_pm_config_t pm = {
        .max_freq_mhz = 160,
        .min_freq_mhz = 40,
#ifdef CONFIG_MIOT_LIGHT_SLEEP
        .light_sleep_enable = true,
#else
        .light_sleep_enable = false,
#endif
    };
    esp_err_t err = esp_pm_configure(&pm);
    if (err != ESP_OK) {
        ESP_LOGW(TAG, "esp_pm_configure failed: %s - running at full speed", esp_err_to_name(err));
        return;
    }
    awake_create(&s_measuring);
    awake_create(&s_usb);
    esp_pm_lock_create(ESP_PM_NO_LIGHT_SLEEP, 0, "network", &s_net_lock);
    awake_set(&s_usb, true); // released by power_update() once on battery and past the boot window
    ESP_LOGI(TAG, "power management on: 40-160 MHz%s", pm.light_sleep_enable ? ", light sleep when idle on battery" : "");
}

void power_update(bool measuring, bool network_busy)
{
    if (s_usb.no_sleep == NULL) {
        return; // esp_pm_configure failed: running at full speed, nothing to switch
    }
    awake_set(&s_measuring, measuring);
    if (s_net_lock && network_busy != s_net_held) {
        s_net_held = network_busy;
        network_busy ? esp_pm_lock_acquire(s_net_lock) : esp_pm_lock_release(s_net_lock);
    }
    bool usb = esp_timer_get_time() < BOOT_AWAKE_US || usb_serial_jtag_is_connected();
    if (usb != s_usb.held) {
        ESP_LOGI(TAG, "%s", usb ? "computer attached over USB - staying awake" : "no computer on USB - power saving on");
    }
    awake_set(&s_usb, usb);
}

#else // !CONFIG_PM_ENABLE

void power_init(void)
{
    ESP_LOGI(TAG, "power management disabled in this build");
}

void power_update(bool measuring, bool network_busy)
{
    (void)measuring;
    (void)network_busy;
}

#endif

void power_enable_button_wakeup(gpio_num_t pin)
{
    gpio_wakeup_enable(pin, GPIO_INTR_HIGH_LEVEL);
    esp_sleep_enable_gpio_wakeup();
}
