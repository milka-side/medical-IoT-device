#!/usr/bin/env bash
# Deploys the ECG analysis Azure Function (Flex Consumption, Python 3.11). Needs Azure CLI + az login.
# Usage: APP=<unique-name> ./deploy.sh [RG=..] [LOCATION=..]; prints the lines for web/.azure.env.
set -euo pipefail

APP="${APP:?set APP to a globally unique function app name, e.g. medical-iot-ecg-$RANDOM}"
RG="${RG:-medical-iot-rg}"
LOCATION="${LOCATION:-northeurope}"
# Storage account names: 3-24 lowercase letters/digits, globally unique.
STORAGE="${STORAGE:-$(echo "${APP}st" | tr -cd 'a-z0-9' | cut -c1-24)}"

cd "$(dirname "$0")"

echo ">> resource group $RG ($LOCATION)"
az group create --name "$RG" --location "$LOCATION" --output none

echo ">> storage account $STORAGE"
az storage account create --name "$STORAGE" --resource-group "$RG" --location "$LOCATION" \
  --sku Standard_LRS --allow-blob-public-access false --output none

echo ">> function app $APP"
if ! az functionapp show --name "$APP" --resource-group "$RG" --output none 2>/dev/null; then
  az functionapp create --name "$APP" --resource-group "$RG" --storage-account "$STORAGE" \
    --flexconsumption-location "$LOCATION" --runtime python --runtime-version 3.11 --output none
fi

echo ">> deploying code (dependencies are installed by Azure: remote build)"
rm -f app.zip
zip -q app.zip function_app.py ecg_analysis.py requirements.txt host.json
az functionapp deployment source config-zip --name "$APP" --resource-group "$RG" \
  --src app.zip --build-remote true --output none
rm -f app.zip

HOST=$(az functionapp show --name "$APP" --resource-group "$RG" --query defaultHostName --output tsv)
# Right after a deploy the function may not be indexed yet: retry for ~2 min.
KEY=""
for _ in $(seq 1 12); do
  KEY=$(az functionapp function keys list --name "$APP" --resource-group "$RG" \
    --function-name analyze_ecg --query default --output tsv 2>/dev/null) && [ -n "$KEY" ] && break
  sleep 10
done
[ -n "$KEY" ] || { echo "function key not available yet - run: az functionapp function keys list -n $APP -g $RG --function-name analyze_ecg"; exit 1; }

echo
echo "Done. Add these two lines to web/.azure.env and restart the server:"
echo "AZURE_ECG_ANALYSIS_URL=\"https://${HOST}/api/analyze-ecg\""
echo "AZURE_ECG_ANALYSIS_KEY=\"${KEY}\""
