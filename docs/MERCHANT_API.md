# Merchant API

Your server sends each referred sale to ReferrAI once the payment succeeds. ReferrAI checks the referral, then credits the partner's commission.

To collect the click IDs you send here, follow [MERCHANT_INTEGRATION.md](MERCHANT_INTEGRATION.md).

## Get a key

An admin creates a key under **API keys** in the ReferrAI admin area. The full key is shown once.

- Keep it as a secret on your server. Never put it in a web page or mobile app.
- Always call ReferrAI over HTTPS.
- To replace a key, create a new one, switch your server to it, then revoke the old one.

## Send a sale

```http
POST /api/v1/merchant/conversions
X-API-Key: rai_...
Content-Type: application/json

{
  "external_reference": "order-10482",
  "conversion_value": "149.00",
  "currency": "USD",
  "click_ids": ["4f0c6a0e-6f0b-4b8e-9a53-0f3f0a6f5a11"],
  "referral_code": null
}
```

| Field | Required | Meaning |
|---|---|---|
| `external_reference` | Yes | Your order number. Each order can be recorded once. |
| `conversion_value` | Yes | Order amount as a string, above 0, with at most two decimals. Send what the customer paid after discounts, before tax and shipping. |
| `currency` | Yes | `USD`. Amounts in any other currency are refused, never converted. |
| `click_ids` | One of these two | Every ReferrAI click ID you hold for this customer, up to 20. ReferrAI picks the one to credit. |
| `referral_code` | One of these two | The partner code the customer entered at checkout. |

If you send both, the clicks decide, and the code must belong to the same partner. Do not send orders that have neither.

## Read the answer

| Status | Meaning | What to do |
|---|---|---|
| 201 | Sale recorded | Mark the order as sent |
| 409 `duplicate_order` | Already recorded | Mark the order as sent |
| 401 | Key is missing, wrong or revoked | Fix the key, then send again |
| 404 `code_not_found` | Code is unknown, inactive or another partner's | Do not retry |
| 422 | Sale cannot be credited, or a field is invalid | Do not retry; log the answer |
| 429 or 5xx | Temporary problem, or no answer | Retry with increasing delays |

An unusually large order also gets 201. ReferrAI holds its commission until an admin checks the order, and you do not need to do anything.

Retrying is safe: the order number stops a sale from being recorded twice.

A refused sale explains itself:

```json
{
  "detail": {
    "code": "click_not_eligible",
    "message": "No submitted click is eligible for attribution",
    "clicks": { "4f0c6a0e-6f0b-4b8e-9a53-0f3f0a6f5a11": "outside_window" }
  }
}
```

| `code` | Meaning |
|---|---|
| `click_not_eligible` | Every click is `unknown_click`, `outside_window` (too old) or `already_credited` |
| `no_click_or_code` | Neither click IDs nor a code was sent |
| `currency_not_supported` | The order is not in the platform's currency |
| `partner_inactive` | The partner is suspended or not yet approved |

If a field is invalid, `detail` is a list of field errors instead.

## Limits

20 requests a second per address, with bursts of up to 40. Beyond that you get 429.
