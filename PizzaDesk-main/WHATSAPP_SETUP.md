# WhatsApp + stock integration

1. Install dependencies: `python -m pip install -r requirements.txt`.
2. Copy `.env.example` to `.env`; enter your DeepSeek key (rotate the exposed key first).
3. Start with `./start.ps1` in PowerShell. Sign in and finish the shop profile. Check the shop ID in `/api/workspace` while logged in; set `WHATSAPP_SHOP_ID` to it.
4. In Meta for Developers create a WhatsApp Cloud API app, add a test recipient, and obtain Phone Number ID, access token, and App Secret. Enter them in `.env`. Set a long random verify token and the manager phone in international digits.
5. Expose local port 8010 over HTTPS using a tunnel such as ngrok; configure Meta webhook callback `https://YOUR-PUBLIC-DOMAIN/webhooks/whatsapp`, the same verify token, and subscribe to `messages`. Restart the app after editing `.env`.
6. Test a known FAQ from a WhatsApp test recipient. Ask an unknown question, answer it in the existing manager Inbox. Customer receives the manager reply. Confirm an order in the website checkout: manager receives the complete ticket via WhatsApp.
7. For stock, while logged into the dashboard open browser developer console and run `fetch('/api/stock').then(r=>r.json()).then(console.table)` to see item IDs. Update with `fetch('/api/stock',{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify({item:'PASTE_ITEM_ID',available:false})}).then(r=>r.json()).then(console.log)`. Repeat with `available:true` to restock. Stock persists in SQLite and unavailable items are excluded from checkout.

## Limitations
- One WhatsApp phone number routes to one configured shop in this demo.
- Meta's WhatsApp test number can message only authorized test recipients. Real customer messaging requires Meta onboarding, permissions and a public HTTPS webhook.
- WhatsApp Cloud API requires approved templates for business-initiated notifications outside the 24-hour customer service window. Failed sends remain queued with up to five attempts; there is no automatic retry scheduler, so another inbound message or stock event triggers the next attempt.
- Existing website orders still use the website checkout; WhatsApp chat answers questions but does not automatically create an order from free-form messages. Send customers the storefront link for checkout.
- The manager phone must be a permitted WhatsApp recipient for test mode. Manager replies are entered through the existing dashboard, not by replying directly to WhatsApp.
- Stock matching in WhatsApp questions uses exact item names; checkout stock enforcement is authoritative. Website chat may still quote historical FAQ/menu text, so verify availability at checkout.
- API keys stay server-side in `.env`; never commit them.
