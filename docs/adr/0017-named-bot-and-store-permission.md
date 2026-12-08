---
status: accepted
---

# Stores are read by a named bot, and the big chains only with their written permission

Requests to the stores say who is asking: `SaveOnGamesBot/1.0`, with a link to a page that says what the bot reads, how often, and how to ask it to stop. This replaces the browser User-Agent chosen in [ADR 0004](0004-polite-scraping.md) on 2026-10-08. Only CSTech has had a named bot since 2026-10-31, because its agents.md asks for one. ADR 0004's other rules stay: the gaps between requests, robots.txt, the request budget, and stopping at a 403 or 429.

A store that refuses the named bot is switched off until it agrees. We don't go back to looking like a browser for that store: that would work around a refusal aimed at us, which ADR 0004 already rules out.

The big chains (Worten, Fnac, El Corte Inglés) are added only with their written permission. Fnac and Worten keep automated visitors out with a captcha or Cloudflare (ADR 0004). If a chain has a product feed, such as the ones some stores send to price comparators, that feed is the preferred way in: it is read instead of the chain's pages.

## Considered options

- **Keep the browser User-Agent.** Rejected: a store can't see who is asking. If a store ever objected, under its terms or its right over its database, it would find that we had hidden from the block it set.
- **Ask every store before reading it, the current ones included.** Not now. The current stores allow our pages in their robots.txt, and ADR 0004's limits apply. Each one is still asked in the same round as the big chains, and a store that says no is switched off.
- **Get past the big chains' captcha or Cloudflare.** Rejected: that is working around a refusal.

## Consequences

- CSTech already asks bots to identify themselves, so the change reaches the other stores. A store that answers the named bot with a 403 or 429 shows up in the first runs after the change.
- A robots.txt group naming `SaveOnGamesBot` now decides for us; before, only the `*` group did.
- The stores' answers (the e-mails) are kept privately, outside the repository.
- Reading a feed needs a new kind of scraper. It gets its own plan once a store agrees to send one.
