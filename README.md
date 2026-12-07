# Vandhan Connect

Forest-products marketplace and supply network: React + Vite, Flask, MongoDB, Docker Compose.
Built from *Part 1: Product Vision, Roles & End-to-End Workflows*.

## Run it
```bash
cp .env.example .env                 # change the secrets
docker compose up --build            # web on :8081, API on :5003
docker compose exec backend python seed.py   # optional demo data
```
Local dev: `cd backend && pip install -r requirements.txt && python run.py` (needs MongoDB) and `cd frontend && npm install && npm run dev`.
Tests (no MongoDB needed): `cd backend && python -m pytest`.

Demo logins (after `seed.py`), password `Vandhan@123`: `customer@`, `seller@`, `dealer@`, `partner@`, `admin@`, `sysadmin@` + `vandhan.test`.

## Logging in
Users can log in with their email or their 10-digit mobile number (with or without +91 or a leading 0). Mobile numbers are unique across accounts, so a number always identifies one account. Registration rejects a number that is already in use.

Seeded demo accounts (password `Vandhan@123`):

| Role | Email | Mobile |
|---|---|---|
| System admin | sysadmin@vandhan.test | 9000000001 |
| Admin | admin@vandhan.test | 9000000002 |
| Delivery partner | partner@vandhan.test | 9000000003 |
| Customer | customer@vandhan.test | 9000000004 |
| Seller | seller@vandhan.test | 9000000005 |
| Dealer | dealer@vandhan.test | 9000000006 |

## Online payment demo
Checkout creates the order and opens the demo payment sheet straight away, so the flow reads as: cart, checkout, pay, confirmed. Retail buyers and approved dealers can also choose cash on delivery (COD); COD orders become confirmed immediately and become paid only after the partner confirms cash collection at completion. When the seller marks an order packed, the system offers it to the nearest approved partner with a fresh, consented location. If GPS is unavailable, it prefers the same service district and then the least-busy partner. The partner is assigned only after accepting. The sheet shows the order number and the amount. It has three outcomes: pay (success), a simulated decline (the customer can then try again with a fresh payment), or close. Nothing is charged and no card, UPI PIN or bank details are collected. Online orders are marked paid only after the server verifies the gateway signature. Live payments need a real gateway account (see *Not included*).

## Languages
English (default), Telugu (తెలుగు) and Hindi (हिन्दी). Users choose one in the header; the choice is saved to their account and used for their notifications.
- Labels in inputs, selects, tabs, status badges, empty states, the visitor landing page, dashboard shell and dashboard home screens are translated. Missing translations fall back to English.
- Notification text is written in the recipient's language. Admin message overrides in settings apply to English only.
- Some detailed forms, prompts and admin detail screens remain English.
- Translations were written for this project and should be reviewed by a native speaker before launch.
- Keys are the English text. `npm test` fails if a `t('...')` key used in the code has no Telugu or Hindi translation.

## Roles (document section 3)
| Role | What it can do here |
|---|---|
| Visitor | View the forest-products landing page; login is required to browse products |
| Customer | Addresses (optional consented GPS), cart, retail checkout, pay, track, private order chat, seven-day return requests, cancel, review after delivery, support requests |
| Seller | Application + approval, product photo uploads, retail/wholesale price, MOQ, stock, orders, private order chat, return decisions, credit-term decisions |
| Dealer | Application + approval, wholesale browse, bulk orders (online, COD or credit terms), receive stock, resale listings linked to source order, customer orders |
| Delivery Partner | Admin approval, consented availability GPS/service district, nearest-order offers claimed by acceptance, pickup, GPS/ETA sharing, delivery completion (code or proof photo; COD cash confirmation), failed |
| Admin | Approve/reject accounts; product oversight is limited to pausing listings and recording evidence-based verification, plus users, orders, assignment, refunds, tickets and dashboard |
| System Admin | Admin accounts, platform settings, audit log |

## Statuses (section 6)
User: pending_verification, active, suspended, rejected, closed. Application: draft, submitted, under_review, approved, rejected, suspended.
Listing: newly created listings are published automatically as active (or out_of_stock when stock is zero). On startup, legacy pending_review listings are migrated to active when in stock, or out_of_stock when empty; product verification is separate and does not block visibility. Draft, rejected, paused and archived states remain supported. Admins approve accounts, not products. Only seller accounts may attach or upload product photos; dealer resale listings reuse the original seller's photos. Dealers see seller listings only when the seller enables wholesale, sets the wholesale price and MOQ, and stock is at least 50 kg/litres (or the equivalent 50,000 g/ml; 50 for other units). Orders add: pending_payment, confirmed, preparing, ready_for_pickup, in_transit, delivered, delivery_failed, returned, cancelled. COD payment status starts at cod_pending and becomes paid only after confirmed delivery.

## Acceptance criteria (section 8) -> tests in `backend/tests/test_flows.py`
- Other vendors' products/orders by ID return 404: `test_idor_private_products_and_orders`
- Customer buys only active, in-stock items: `test_customer_cannot_exceed_stock_or_buy_inactive`
- Dealer MOQ / stock limits and resale <= received inventory: `test_wholesale_moq_stock_inventory_and_resale_limits`
- Unapproved seller/dealer blocked, suspension blocks everything: `test_unapproved_seller_and_dealer_blocked`, `test_suspension_blocks_operations_and_pauses_listings`
- Admin decisions and order/payment changes audited: `test_refund_and_audit_trail`
- Payment never trusted from the browser (HMAC webhook, amount check, idempotent): `test_payment_is_server_verified_and_idempotent`
- Paid and COD orders are offered after seller preparation; a partner is assigned only after acceptance. GPS/ETA is limited to the buyer and assigned partner: `test_retail_cod_offer_acceptance_tracking_and_cash_settlement`, `test_wholesale_cod_requires_partner_cash_confirmation`
- Cancelled COD orders release reserved stock and never appear as paid: `test_cancelled_retail_cod_releases_stock_and_payment_state`

## Design decisions worth knowing
- All authorization is enforced in Flask (`app/core.py: auth()`); the UI only hides buttons.
- Stock is reserved atomically at checkout and released on cancel/expiry. Unpaid orders expire (setting) via the admin "cancel expired" action or any new checkout; schedule `POST /api/admin/maintenance/expire-unpaid` with cron for production.
- "Verified" shows only when an admin records evidence; otherwise the product page says origin is seller-supplied.
- Seller/customer contact data is revealed per role and order state (e.g. delivery partners see addresses only for their assigned jobs).
- Customer address GPS and delivery-partner availability GPS are opt-in. Availability GPS is used for nearest-partner offers, is not exposed to customers or other partners, and expires for matching after 30 minutes. A service district can be saved without GPS. Precise customer coordinates are kept out of the shipping address shown to an unaccepted partner.
- Delivery partners explicitly start live GPS sharing after pickup; only the buyer for that order, the assigned partner and staff can see the latest point. Completed jobs clear live tracking, and browser geolocation requires HTTPS (localhost is also a secure context).
- Buyer/dealer and seller chat is private to the participants in that order. Retail returns can be requested within seven days of delivery; the seller approves or rejects, and online refunds remain pending until provider confirmation. COD returns create a support request rather than claiming an automatic refund.
- Photos are public; application documents are private (owner and admins).

## Not included / before going live
These need outside accounts, keys, or a business decision. Everything else in the spec is built.
- **Real payment gateway**: the demo gateway follows the Razorpay-style flow (see *Online payment demo*). Going live needs your merchant account and keys (`PAYMENT_KEY_ID`, `PAYMENT_KEY_SECRET`), a server-side call that creates each gateway order, a real refund API call (send `notes.vc_refund_id` so the `refund.processed` webhook can be matched), webhooks registered with the gateway, and `PAYMENT_MODE=live`, which disables the simulator endpoints (`mock-checkout`, `mock-confirm`).
- **Email and SMS**: notifications are stored in-app and queued in the `outbox` collection for email. Sending needs a mail or SMS provider; the queue is ready for one.
- **Cloudinary**: product photos go to Cloudinary when configured. Without it, photos are stored on the API server's disk. The Cloudinary path has not been tested against a real account.
- **Money as integer paise**: amounts are still rounded decimals. Moving to paise changes every API response, so it needs a data migration and a decision from you.
- **Automatic image moderation**: there is no automated photo moderation; admins can inspect product photos and pause listings.
- **Telugu and Hindi**: some detailed forms, prompts and admin detail screens are still English. See *Languages*.
- **Part 1 document**: it was not in the upload, so the workflows are checked against Parts 2 and 3 only.
- Production operations: HTTPS, backups (`mongodump`), monitoring, secret management, cron jobs for `expire-unpaid` and `purge-orphan-images`, and rate limiting beyond login lockout.

## Role dashboards
Every signed-in role lands on `/dashboard`, inside a shared dashboard shell (`frontend/src/dash/`). The sidebar only shows the pages that role can use, and the home cards read from the same API endpoints the role's pages already use. Authorization stays in Flask; the dashboards only change what is shown.

| Role | Home shows |
|---|---|
| Customer | Orders, spend, weekly activity, recent orders |
| Seller | Published listings by status, paused listings, new orders, stock alerts, earnings |
| Dealer | Stock lots, bulk purchases, resale listings, customer orders |
| Delivery partner | New assignments, on-route jobs, completed and failed deliveries |
| Admin | Account applications, unassigned deliveries, support, refunds, paid volume, account health |
| System admin | Admin accounts, audit activity, platform settings snapshot |

## Part 2: marketplace, seller catalogue and dealer wholesale
Built from *Part 2: Marketplace, Seller Catalog & Dealer Wholesale*. Seller listings and dealer resale listings are separate records; a resale listing keeps an internal link to the source seller and source bulk order.

| Document section | Where it lives |
|---|---|
| 2 Seller product form (units kg, g, litre, ml, piece, pack, bundle, dozen; seller sets wholesale price and MOQ; dealer feed requires 50 kg/litres or equivalent stock) | `routes_catalog.py` create/edit, `Vendor.jsx` add and edit form |
| 3 Seller product photos: up to 8, cover = first photo ("Make cover"), type checked from file content, 100 to 8000 px, 5 MB, owner-linked; dealer resale reuses the source seller photo | `routes_catalog.py`, `routes_auth.py`, `Vendor.jsx` |
| 3 Cloudinary: server signs a short-lived upload, browser uploads directly, server verifies Cloudinary's response signature before accepting the URL | `POST /api/uploads/sign`, `POST /api/uploads/image/register`; set `CLOUDINARY_*` in `.env` |
| 3 Orphaned images removed after retention | `POST /api/admin/maintenance/purge-orphan-images` (setting `image_retention_days`, default 30). Run it from cron. |
| 4 Stock movement history: opening, sale, dealer bulk sale, return, adjustment, damaged | `stock_movements` collection, `GET /api/vendor/stock-movements`, "Stock history" tab |
| 5 Dealer role request | `POST /api/me/role-upgrade` (customer only, admin approval still needed, one role per account), Account page |
| 6 Bulk order: MOQ, volume price tiers, tax, shipping, ship-to address, price snapshot | `GET /api/wholesale/quote`, `POST /api/wholesale/orders`; settings `wholesale_tax_percent`, `wholesale_shipping_fee` |
| 6 Receipt confirmation with optional photo and short-delivery dispute | `POST /api/dealer/orders/<id>/receive` |
| 7 Dealer inventory: received, unlisted, in listings, reserved, sold, returned, damaged | `GET /api/dealer/inventory`; `POST /api/dealer/inventory/<id>/adjust` (damage and returns need a reason and a photo) |
| 9 Marketplace screens: products require login; seller or dealer label, "sold by" and availability filters, stock level, delivery area, gallery; admin product oversight shows seller, photos and per-listing history but does not approve products | `Market.jsx`, `Product.jsx`, `Admin.jsx`, `GET /api/admin/listings/<id>/history` |
| 10 Acceptance tests | `backend/tests/test_flows.py` (second half of the file) |

Decisions worth knowing:
- Dealer inventory can only grow through a confirmed receipt. The adjustment screen can write units off or restore units that customers returned from delivered orders; it cannot add stock.
- "Sold" and "reserved" on an inventory lot are calculated from the retail orders on its resale listings, so they cannot drift from the orders.
- Delivery area is the optional "Service / delivery area" field on the seller's or dealer's business profile.
- Money is stored as numbers rounded to 2 decimals, with `currency: "INR"` on products and orders. It has not been converted to integer paise.
- The "approved exception" that lets a wholesale price exceed retail is not built; the API always rejects it.
- Images are checked by an admin looking at the preview in the review queue. There is no automatic image moderation.

## Part 3 status (orders, payments, delivery, admin)
| Part 3 requirement | Status |
|---|---|
| Retail and wholesale lifecycles, atomic stock reservation, cancellation and refund states | Built. Names: `confirmed` = placed, `preparing` = processing, `in_transit` = picked up, `returned` added |
| Payments created on the backend, signature verified, webhooks idempotent | Built in the demo. Real gateway keys still needed |
| Credit terms: explicit limit, due date, outstanding balance | Built. Admin sets a dealer's limit; seller sets the credit period on accept (1 to 90 days) and marks payment received; the dealer sees the balance on *Credit account*; overdue orders are counted |
| Partial receipt and short-delivery dispute | Built |
| Delivery: attempts (counted), retries, proof or code, failed delivery | Built |
| Delivery offer/acceptance, nearest matching, buyer GPS tracking and partner-estimated ETA | Built. Fresh consented GPS distance wins, then same service district, then least busy; assignment occurs only after acceptance. Tracking is shared only with the order's buyer and requires partner consent |
| COD for retail and wholesale | Built. Cash is confirmed by the delivery partner at completion; COD orders are counted in paid-volume reports only after collection |
| Return to seller after failed delivery | Built. Stock is restored and any payment goes to refund |
| Retail customer returns within seven days, seller review and restock/refund workflow | Built. Online refunds await payment-provider confirmation; COD returns create a support ticket |
| Private customer/dealer–seller communication for an order | Built. Only the order parties can read or send messages |
| Customer order timeline, expected delivery date and accepted-partner details | Built. The buyer sees placed → confirmed → packed → shipped → delivered, expected date, partner name/phone and live ETA when shared |
| Notifications (in-app, email queued) | Built in-app with editable message templates. Email/SMS sending needs a provider |
| Refund confirmed by the payment provider | Built: a refund is a request until `refund.processed` (or the demo confirm) arrives |
| Admin: dashboard, users, verification, moderation, order ops, audit log | Built |
| Admin configuration: commission, delivery districts, message templates | Built. Districts are enforced at checkout; commission shows in payouts |
| Operational reports | Built: `/api/admin/reports` and the *Reports* screen |
| Wholesale above retail (Part 2 exception) | Built: the admin approves an exception per listing, and it is recorded in the audit log |

## Browser test
`e2e/browser_smoke.py` starts nothing itself. Run `e2e/serve_seeded.py` (API on :5000 with seeded in-memory data) and `npm run dev` in `frontend/`, then `python e2e/browser_smoke.py` with Playwright installed. If port 5000 is occupied, set `VC_API_PORT` when starting the seeded API and set `API_URL` for Vite plus `VC_API` and `VC_APP` for the browser test. Install Playwright Chromium, or point `VC_BROWSER_EXECUTABLE` at an installed Chrome/Edge executable.

## Mapping to the four design documents
Status as of this version. "Built" means in the code and tested; "Partly" means in the code but with gaps listed.

| Document | Area | Status | Where / notes |
|---|---|---|---|
| Part 1 | Roles, statuses, acceptance criteria | Built | `core.py` (`ROLES`, `is_approved`), `test_flows.py` |
| Part 1 | Telugu/English labels | Partly | Telugu and Hindi added for main screens; see *Languages* |
| Part 2 | Listings, photos, retail/wholesale pricing, MOQ, dealer inventory, resale | Built | `routes_catalog.py`, `Vendor.jsx`, `Market.jsx`, `Product.jsx` |
| Part 2 | Wholesale above retail | Built | Admin-approved exception: `POST /api/admin/listings/<id>/wholesale-exception` |
| Part 2 | Money in integer paise | Not built | Amounts are rounded decimals; changing this needs a migration (decision pending) |
| Part 2 | Automatic image moderation | Not built | Admin reviews photos in the queue |
| Part 3 | Retail and wholesale lifecycles, credit terms, refunds, delivery attempts, return to seller | Built | `routes_orders.py`, `routes_admin.py` |
| Part 3 | Notifications | Partly | In-app and queued email; sending needs a provider |
| Part 3 | Razorpay payments and webhooks | Partly | Razorpay-style flow with signature checks and idempotent webhooks, tested with the demo gateway. Live keys and the live refund call are still needed |
| Part 3 | Operational reports | Built | `GET /api/admin/reports`, Reports screen |
| Part 4 | Flask, MongoDB, React+Vite, Docker Compose | Built | |
| Part 4 | Authentication | Partly | bcrypt for passwords (older hashes are upgraded at login). JWT is still PyJWT with token-version revocation, not Flask-JWT-Extended: the revocation rules are already tested, and switching would not add behaviour. Change it if you want the library |
| Part 4 | Cloudinary | Built, not tested live | Signed uploads with server-side verification |
| Part 4 | Rate limits on login, registration, upload signing | Built | In-process, per IP. Use a shared store (for example Redis) when running several workers |
| Part 4 | Security headers, request IDs, readiness check | Built | `X-Request-Id` on every response and in audit entries; `GET /api/ready` for health checks |
| Part 4 | CI (pytest, frontend tests, build, compose check) | Built | `.github/workflows/ci.yml` |
| Part 4 | Frontend tests | Partly | Vitest unit tests for translations. Component tests not written |
| Part 4 | Backups | Built, not tested | `scripts/backup.sh`, `scripts/restore.sh`. Run a restore test before go-live |
| Part 4 | Sentry, Postman collection | Not built | Optional in the plan |
| Part 4 | Backend and frontend folder structure (routes/services/models, features/) | Not built | The code is organised as blueprint files plus `core.py`. Reorganising is a large change and was deferred |

Collection and endpoint names differ from the proposed contract. The mapping:
- `role_applications` → `applications`; `dealer_listings` → `products` with `vendor_role: dealer`; `dealer_inventory` → `inventory`; `audit_logs` → `audit`; deliveries are stored inside `orders.delivery`; reviews are in `reviews`.
- `POST /api/dealer/apply` → `POST /api/me/role-upgrade`; `POST /api/orders` → `POST /api/checkout` (retail) and `POST /api/wholesale/orders` (bulk); `POST /api/dealer/bulk-orders` → `POST /api/wholesale/orders`; `POST /api/dealer/receipts` → `POST /api/dealer/orders/<id>/receive`; `POST /api/dealer/listings` → `POST /api/vendor/products` (dealer)
- `GET /api/products/my` → `GET /api/vendor/products`; `PATCH /api/products/:id` → `PUT /api/vendor/products/<id>`; `POST /api/uploads/signature` → `POST /api/uploads/sign`
- `POST /api/payments/create-order` → `POST /api/orders/<id>/pay`; `GET /api/orders/my` → `GET /api/orders`
- `PATCH /api/deliveries/:id/status` → `POST /api/delivery/jobs/<id>/update`; `GET /api/admin/overview` → `GET /api/admin/dashboard`; `PATCH /api/admin/applications/:id` → `POST /api/admin/applications/<id>/approve|reject|suspend`

## Browser and unit tests
- Backend: `cd backend && python -m pytest` (53 tests).
- Frontend unit: `cd frontend && npm test` (translation coverage and fallback).
- Browser end-to-end test: `e2e/serve_seeded.py` (API on :5000 with seeded in-memory data) and `npm run dev` in `frontend/`, then `python e2e/browser_smoke.py` with Playwright Chromium. It checks customer/dealer product feeds, delivery offers after seller preparation and partner acceptance, GPS/ETA sharing and OTP delivery, plus every sidebar item, dealer credit, system-admin tabs, notifications and Hindi/Telugu navigation.

## Verification status of this update
- Every backend and frontend file compiles, and the front end bundles with esbuild (all local imports resolve).
- Backend: `cd backend && python -m pytest` passes (53 tests). If `mongomock` fails with `No module named pkg_resources`, install `setuptools<70`.
- Frontend: `npm run build` and `npm test` pass. Browser smoke coverage includes dashboards and navigation for every role, retail checkout/delivery, live tracking, notifications, dealer credit and Hindi/Telugu navigation.
- Cloudinary and a real payment gateway have not been tested against live accounts.
