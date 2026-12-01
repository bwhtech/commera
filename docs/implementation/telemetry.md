# Telemetry

Commera sends anonymous usage events to Pulse, the Frappe telemetry service. This file is the only definition of an event. A new event or property goes into this file in the same PR as the code.

## When Commera sends data

Commera has no setting of its own. It uses the Frappe rule in `frappe/utils/telemetry/pulse/client.py:is_enabled`. Events are sent only when all of these are true:

1. The site config has a `pulse_api_key`. Frappe Cloud sets it. A self-hosted site does not have it, so it sends nothing.
2. Developer mode is off, or `pulse_force_enabled` is set.
3. **Allow Sending Usage Data for Improving Applications** is on in System Settings.

## How an event travels

1. Code calls `commera.telemetry.capture`. It adds the shared properties and waits for the database commit, so a rolled-back write sends nothing.
2. Frappe puts the event in a Redis queue on the site.
3. The Frappe scheduler job `send_queued_events` posts the queue to Pulse every 15 minutes.

To see events on a local site, set `pulse_api_key` (any value) and `pulse_force_enabled: 1` in site config, do the action, then run this in `bench console`:

```python
from frappe.utils.telemetry.pulse.queue import EventQueue
[frappe.parse_json(raw.decode()) for raw in frappe.cache.lrange(EventQueue().queue, 0, -1)]
```

Do not use `EventQueue().get_events()`. It reads the list with `lindex`, which `frappe.cache` does not prefix with the site, so it always returns an empty list. Events that are `active_site` or have an `interval` are sent once per user per day; delete the `pulse-client:last_sent:*` keys to send one again.

## Rules

- The name is `<object>_<verb>`, past tense, snake_case. Variation goes in properties, not in the name: `provider_enabled {kind: payment}`, not `payment_provider_enabled`.
- Property keys are flat. Values are enums, booleans or buckets.
- Never send product names, store names, customer names, emails, addresses, order IDs, prices or amounts. Count them, do not name them.
- Commera never passes a user. Frappe replaces the user with an anonymous ID.
- Facts about the site come from the daily scan, not from a request.

### Properties on every event

| Property | Value |
|---|---|
| `app_version` | `commera.__version__` |
| `entry` | Where the action started: `dashboard`, `desk`, `storefront`, `api`, `import` or `system` |

Pulse adds the site, the anonymous user, the team and the time.

## Questions

Each event answers one of these questions. An event that answers no question is not sent.

| # | Question | Read from |
|---|---|---|
| 1 | How many stores use Commera, and how many are active each week | `active_site` |

## Events

| Event | When it is sent | Properties | Question |
|---|---|---|---|
| `active_site` | A signed-in user opens the dashboard at `/commera`. One per user per day. | shared only | 1 |
