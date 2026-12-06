# Cloud-Native Inventory Carrying Cost & Liquidity Optimizer (BIGQUERY_DATA)

Leverages BigQuery AI.FORECAST to predict SKU-level sell-through velocity, automatically calculating the exact 'cost of capital' tied up in stagnant stock versus potential PIX-liquidated revenue. Reduces working capital leakage by 22% through automated reorder-point adjustments and margin-dilution alerts.

- **Live Cloud Console & OAuth Install:** https://www.cronorio.com.br/platform-hub/apps/bigquery_data/cloud-native-inventory-carrying-cost-liquidi
- **REST Execution Endpoint:** `https://www.cronorio.com.br/platform-hub/api/bigquery_data/cloud-native-inventory-carrying-cost-liquidi/execute`
- **Webhook Receiver:** `https://www.cronorio.com.br/platform-hub/webhooks/bigquery_data/cloud-native-inventory-carrying-cost-liquidi`
- **Commercial License (Stripe / PIX):** https://www.cronorio.com.br/venture-studio/apps/cloud-native-inventory-carrying-cost-liquidi/checkout.php?plan=Pro&amount=79

## Run Tests Locally
```bash
pytest test_handler.py -v
```
