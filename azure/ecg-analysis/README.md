# Аналіз ЕКГ в Azure Function

HTTP-функція `POST /api/analyze-ecg`, яку викликає сервер (`web/server.js`), коли на сайті натискають
«Проаналізувати в Azure». Сервер надсилає один збережений запис ЕКГ (`{"fs": 200, "samples": [...]}`),
функція повертає результат у JSON.

## Що рахується

Бібліотека [NeuroKit2](https://neuropsychology.github.io/NeuroKit/) (очищення сигналу, пошук R-зубців,
індекс якості, перевірка полярності, розмітка зубців) + власна статистика в `ecg_analysis.py`.

1. **Перевірка, чи запис придатний.** Запис ділиться на ділянки по 10 с. Ділянка придатна, якщо:
   індекс якості NeuroKit2 (Zhao 2018) не «Unacceptable», комплекси QRS схожі між собою (кореляція з
   усередненим QRS ≥ 0,75; у шумі «удари» випадкові) і кількість ударів відповідає пульсу 30–220.
   Потрібно щонайменше 30 с придатної ЕКГ, інакше вердикт «непридатний» з поясненням.
2. **Аналіз лише за придатними ділянками:** пульс (середній, мін., макс.), інтервали RR, варіабельність
   (SDNN, RMSSD, pNN50), регулярність ритму, ознаки бради-/тахікардії у спокої, від'ємний QRS у
   відведенні I, орієнтовні PR / QRS / QT / QTc, усереднений удар і графік RR для сайту.

Одне відведення, навчальний пристрій — результати не для діагностики.

## Розгортання (на підписці, де є хаб)

Потрібні [Azure CLI](https://learn.microsoft.com/cli/azure/install-azure-cli) і `az login`.

```bash
cd azure/ecg-analysis
APP=medical-iot-ecg-<щось-унікальне> ./deploy.sh
# необов'язково: RG=medical-iot-rg LOCATION=northeurope
```

Скрипт створює групу ресурсів, сховище і Function App (план Flex Consumption, Python 3.11), завантажує код
(залежності Azure встановлює сам) і в кінці друкує два рядки. Їх треба додати у `web/.azure.env`
(у git він не потрапляє) і перезапустити сервер:

```
AZURE_ECG_ANALYSIS_URL="https://<app>.azurewebsites.net/api/analyze-ecg"
AZURE_ECG_ANALYSIS_KEY="<ключ функції>"
```

Якщо регіон не підтримує Flex Consumption, задайте інший, наприклад `LOCATION=swedencentral`.

Вартість: план Flex Consumption має щомісячний безкоштовний обсяг викликів; для кількох аналізів на день
плата практично нульова (платне лише сховище — центи на місяць).

## Перевірка без Azure

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python -c "import neurokit2 as nk; from ecg_analysis import analyze; \
  print(analyze(nk.ecg_simulate(duration=120, sampling_rate=200).tolist(), 200)['verdict'])"
```
