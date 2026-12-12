# Прошивка ESP32-C6 (ESP-IDF)

Прошивка для Seeed XIAO ESP32-C6 на C під **ESP-IDF v5.4**. Вона:
- вимірює ЕКГ (ADS1293, SPI), пульс і SpO₂ (MAX30102, I²C), температуру шкіри (TMP117, I²C) у фіксованих вікнах;
- фільтрує ЕКГ і рахує пульс, SpO₂ і температуру на самій платі;
- раз на секунду надсилає JSON-пакет в **Azure IoT Hub** (MQTT/TLS) і приймає команди з вебпанелі (direct methods);
- без зв'язку зберігає дані у флеш-пам'ять і на microSD, а потім завантажує їх на сервер по HTTPS;
- економить енергію: датчики вимикаються між вимірюваннями, частота процесора 40–160 МГц, легкий сон у простої від батареї.

Загальний опис проєкту, формат даних і API — у [кореневому README](../README.md).

## Модулі (`main/`)

| Файл | Що робить |
|---|---|
| `main.c` | прогрів після ввімкнення, вікна вимірювань, кнопка, формування й відправлення пакетів, офлайн-логіка |
| `ads1293.c` | налаштування ADS1293 (відведення I, драйвер правої ноги, детектор відриву електродів), читання за DRDY, цифрові фільтри |
| `max30102.c` | читання фотоплетизмограми, пульс (автокореляція) і SpO₂ (відношення відношень) |
| `tmp117.c` | читання температури |
| `telemetry_azure.c` | MQTT/TLS до Azure IoT Hub, SAS-токени, QoS 1 з чергою підтверджень, direct method `command` |
| `offline_log.c` | флеш-розділ `measbuf` (1 МБ) для пакетів, які не вдалося відправити під час вимірювання |
| `sd_logger.c` | файли `meas_NNNNN.jsonl` на microSD |
| `sd_upload.c`, `telemetry_http.c` | завантаження файлів із SD на сервер частинами по 8 КБ (`POST /api/sd-upload`, HTTP або HTTPS) |
| `power.c` | динамічна частота процесора і легкий сон |
| `wifi_connect.c`, `device_commands.c` | Wi-Fi, розбір команд |
| `pins.h` | розпіновка |

## Розпіновка

| Сигнал | GPIO | Пін XIAO |
|---|---|---|
| SPI SCK / MOSI (ADS1293 і SD, спільні) | 19 / 18 | D8 / D10 |
| MISO ADS1293 / MISO SD (окремі лінії) | 20 / 2 | D9 / D2 |
| CS ADS1293 / CS SD | 17 / 21 | D7 / D3 |
| DRDY ADS1293 | 16 | D6 |
| I²C SDA / SCL (MAX30102 і TMP117) | 22 / 23 | D4 / D5 |
| Кнопка (0 у спокої, 1 при натисканні) | 1 | D1 |

SD-модуль і ADS1293 мають спільні SCK/MOSI, але окремі MISO: драйвер перемикає вхід MISO через GPIO-матрицю на кожну транзакцію. Під час ЕКГ картку не чіпаємо — після роботи з нею ADS1293 перестає віддавати відліки; тому пакети без зв'язку спершу пишуться у флеш, а на картку переносяться після вимірювання.

## Збірка і прошивка

Через Docker (встановлювати ESP-IDF не потрібно):

```bash
cd firmware
docker run --rm -e SDKCONFIG_DEFAULTS="sdkconfig.defaults;sdkconfig.defaults.local" \
  -v "$PWD":/project -w /project espressif/idf:v5.4 idf.py build
docker run --rm --device=/dev/ttyACM0 -e SDKCONFIG_DEFAULTS="sdkconfig.defaults;sdkconfig.defaults.local" \
  -v "$PWD":/project -w /project espressif/idf:v5.4 idf.py -p /dev/ttyACM0 flash
```

Defaults застосовуються лише до ключів, яких ще немає в `sdkconfig`, тому після зміни `sdkconfig.defaults*` треба видалити `firmware/sdkconfig` і зібрати заново.

## Налаштування

Усе — в `idf.py menuconfig` → *Medical IoT Device* або у файлах defaults:
- `sdkconfig.defaults` — загальні налаштування в git (ціль, розділи, енергозбереження, калібрування, Wi-Fi, адреса сервера);
- `sdkconfig.defaults.local` — **секрети, у git не потрапляє**: рядок підключення Azure, ключ API.

```
CONFIG_MIOT_AZURE_ENABLE=y
CONFIG_MIOT_AZURE_CONNECTION_STRING="HostName=<hub>.azure-devices.net;DeviceId=<device>;SharedAccessKey=<key>"
CONFIG_MIOT_API_KEY="<той самий ключ, що API_KEY на сервері>"
```

| Параметр | За замовчуванням | Призначення |
|---|---|---|
| `MIOT_WIFI_SSID`, `MIOT_WIFI_PASSWORD` | — | мережа Wi-Fi |
| `MIOT_SERVER_URL` | — | сервер для завантаження з SD: `https://<app>.azurewebsites.net` або `http://<IP ноутбука>:3000` |
| `MIOT_API_KEY` | порожній | заголовок `X-API-Key` для завантаження з SD |
| `MIOT_DEVICE_ID` | `esp32c6-01` | `device_id` у пакетах |
| `MIOT_AZURE_ENABLE`, `MIOT_AZURE_CONNECTION_STRING` | увімкнено, порожній | телеметрія в Azure IoT Hub |
| `MIOT_AZURE_IDLE_PERIOD_S` | 60 | як часто слати статус, коли нічого не змінюється |
| `MIOT_BOOT_LOCKOUT_S` | 600 | прогрів після ввімкнення, с (0 — вимкнено) |
| `MIOT_LIGHT_SLEEP` | увімкнено | легкий сон у простої від батареї |
| `MIOT_SPO2_COEF_A_X100`, `MIOT_SPO2_COEF_B_X100` | 11430, 2500 (у defaults) | калібрування SpO₂ = A − B·R |
| `MIOT_MAX30102_LEDS_SWAPPED` | так (у defaults) | на нашому модулі червоний та ІЧ світлодіоди переставлені |
| `MIOT_CALIBRATION_MODE` | вимкнено | сирі значення датчиків у серійний порт, усе завжди ввімкнено; лише для калібрування |

## Особливості плати

- USB-з'єднання з ноутбуком часом обривається (помилка -71) — допомагає інший порт або кабель; плата при цьому працює далі.
- Відкриття серійного порту з перемиканням DTR/RTS перезапускає плату (і прогрів починається спочатку) — для читання логу без перезапуску відкривайте порт пасивно.
- Поки плата підключена по USB до комп'ютера, легкий сон не вмикається, тож прошивка і лог працюють як завжди.
