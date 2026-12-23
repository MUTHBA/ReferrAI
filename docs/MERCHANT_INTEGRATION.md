# Connect a shop to ReferrAI

For the shop's developer. When a visitor follows a partner's link, ReferrAI sends them to the shop with a click ID in the address. The shop keeps that ID, stores it on the order, and sends it back once the order is paid.

```
/r/abc123  →  https://shop.example.com/shoes?rai_click_id=4f0c6a0e-…
           →  cookie on the shop  →  order in the shop's database  →  ReferrAI API
```

## 1. Set up ReferrAI

In the ReferrAI admin area:

1. Under **Settings → Referrals → Shop websites**, add the shop's exact name, such as `shop.example.com`. Add `www.` and other subdomains on their own lines. Links to any other site still work, but carry no click ID.
2. Under **API keys**, create a key and store it as a secret on the shop's server.

## 2. Keep the click ID

On any page request with a valid `rai_click_id`:

- Add it to a cookie set by the **server**, with `HttpOnly; Secure; SameSite=Lax; Path=/`. Safari can limit cookies set by JavaScript to 24 hours after a visit like this ([WebKit](https://webkit.org/tracking-prevention/)).
- Keep the first ID and the latest nine. ReferrAI chooses between them using its first-click or last-click setting.
- Make the cookie last as long as the **Attribution window** in ReferrAI's settings, which is 30 days by default.
- Redirect to the same address without `rai_click_id`. Otherwise a customer who shares the address shares their click too, and only one order can be credited to it.

Check whether your cookie consent rules cover this cookie.

## 3. Save the IDs on the order

At checkout, copy the IDs from the cookie, and any partner code the customer typed, onto the order in your database. From then on nothing depends on the browser. Clear the cookie on the order confirmation page.

## 4. Send the sale

When the payment succeeds, send the order from a background job. Checkout must never wait for ReferrAI or fail because of it. Take the amount and currency from the order in your database, never from the browser. Skip orders with neither a click ID nor a code.

[MERCHANT_API.md](MERCHANT_API.md) lists the fields and every answer.

## Example for Node.js and Express

This needs Node 18 or later and no extra packages.

```js
// referrai.js
const { REFERRAI_URL, REFERRAI_API_KEY } = process.env
const PARAM = 'rai_click_id'
const COOKIE = 'rai_clicks'
const MAX_AGE = 30 * 24 * 60 * 60 // seconds; match the attribution window in ReferrAI
const UUID = /^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i

/** The click IDs this customer collected. Save them on the order at checkout. */
function clickIds(req) {
  const cookie = (req.headers.cookie || '').split(/;\s*/).find((c) => c.startsWith(`${COOKIE}=`)) || ''
  return cookie.slice(COOKIE.length + 1).split('.').filter((id) => UUID.test(id))
}

/** Middleware. Use it before your page routes. */
function rememberClick(req, res, next) {
  const url = new URL(req.originalUrl, 'http://shop')
  const id = url.searchParams.get(PARAM)
  if (req.method !== 'GET' || id === null) return next()

  const ids = clickIds(req)
  if (UUID.test(id) && !ids.includes(id)) {
    ids.push(id)
    const kept = ids.length > 10 ? [ids[0], ...ids.slice(-9)] : ids
    res.append('Set-Cookie', `${COOKIE}=${kept.join('.')}; Max-Age=${MAX_AGE}; Path=/; HttpOnly; Secure; SameSite=Lax`)
  }
  url.searchParams.delete(PARAM)
  res.set('Cache-Control', 'no-store')
  // One leading slash only: "//other.example" would send the visitor to another site.
  res.redirect(302, url.pathname.replace(/^\/+/, '/') + url.search)
}

/** Call this on the order confirmation page. */
function forgetClicks(res) {
  res.append('Set-Cookie', `${COOKIE}=; Max-Age=0; Path=/; HttpOnly; Secure; SameSite=Lax`)
}

/**
 * Call this from a background job for each paid order. Returns 'sent' or 'refused': do not send
 * that order again. Throws on a temporary problem: try again later, waiting longer each time.
 */
async function sendSale(order) {
  const res = await fetch(`${REFERRAI_URL}/api/v1/merchant/conversions`, {
    method: 'POST',
    headers: { 'X-API-Key': REFERRAI_API_KEY, 'Content-Type': 'application/json' },
    body: JSON.stringify({
      external_reference: order.number,
      conversion_value: order.total, // a string such as '149.00'
      currency: order.currency,
      click_ids: order.clickIds,
      referral_code: order.referralCode || null,
    }),
    signal: AbortSignal.timeout(10_000),
  })
  if (res.ok || res.status === 409) return 'sent' // 409: ReferrAI already has this order
  const answer = await res.text()
  if (res.status === 401 || res.status === 429 || res.status >= 500) {
    throw new Error(`ReferrAI answered ${res.status}: ${answer}`)
  }
  console.warn(`ReferrAI refused order ${order.number}: ${answer}`)
  return 'refused'
}

module.exports = { clickIds, rememberClick, forgetClicks, sendSale }
```

## Test it before going live

1. Create a referral link to a page on the shop, and open it in a private window.
2. Check that the address has no `rai_click_id` once the page loads, and that the `rai_clicks` cookie exists.
3. Place an order. In ReferrAI, **Sale decisions** should show it as paid and "credited by a click".
4. Send the same order again. The answer should be 409, and the partner's wallet should not change.

If the cookie is missing, check that the website name in step 1 of the setup matches the link exactly.
