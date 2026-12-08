---
status: accepted
---

# The public repository starts from a clean snapshot, without the Steam and PSN imports

SaveOnGames goes public as a new GitHub repository whose first commit is a snapshot of `main`. The current repository had in fact been public; it was found on 2026-11-27 and made private that day (it had no forks), and it stays private, archived, with its history. Keeping it public would go on publishing everything it holds:

- every branch, `testers` included;
- the issues and pull requests;
- the authors' personal and work e-mail addresses;
- saved copies of the stores' pages;
- scrapers for stores that never allowed us;
- the PlayStation app's client credentials.

Before the snapshot, the Steam and PSN collection imports are removed (user, 2026-11-27). The PSN import goes against Sony's terms ([ADR 0008](0008-psn-unofficial-api.md), superseded by this one). Steam's goes too: it uses an official API and was not a legal problem, but without either import the site keeps fewer outside accounts' ids and needs two fewer keys. The test fixtures become minimal pages made by hand in the stores' format. The code is published with all rights reserved for now (user, 2026-11-27): it can be read, but not reused without asking. A licence can be added later, but never taken back from a version already published. Third-party notices list the parts that come with their own licences.

## Considered options

- **Keep the current repository public.** Rejected: it keeps publishing the whole history, every branch, the issues and the pull requests.
- **Rewrite the history with `git filter-repo` and force-push.** Rejected: every clone and both servers would have to clone again. GitHub keeps old commits reachable by their hash for a while. And anything the rewrite misses is published anyway. A snapshot leaves nothing to miss.
- **Keep the Steam import and drop only PSN's.** Possible, since Steam's Web API allows it. Rejected by the user (2026-11-27): the first public version is the smaller one. It could come back later with its own ADR.

## Consequences

- Copies taken while the current repository was public (clones, code archives) can't be recalled. It held no passwords or keys, but it did hold the authors' e-mail addresses and the PlayStation app's client credentials.
- Development continues in the public repository. The private one is archived once both servers pull from the new address (DEPLOY.md's `git clone` line changes). Until then the servers can't `git pull` without credentials, since they cloned over HTTPS without any.
- Games already imported stay in people's collections, with their hours, achievements and platinum. A migration drops only the imports' ids (Steam profile, PSN player, each item's trophy list) and the "don't import again" lists.
- From Steam, two things stay, and neither calls Steam: the profile's gamer names and links (`app/services/gaming_accounts.py`), and the "Ver na Steam" link built from IGDB's Steam ids (`pipeline/igdb.py`).
- Commits to the public repository use GitHub's noreply e-mail address.
- The `testers` branch stays in the private repository. If testers are still needed, its files are brought over as a new branch from the public `main`.
