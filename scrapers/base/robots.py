"""
robots.txt rules with wildcards, as Google reads them (RFC 9309): `*` matches anything, `$` ends
the path, the longest matching rule wins and Allow wins a tie. Python's urllib.robotparser has
no wildcards, so a rule like "Disallow: *query=*" (Techinn) or "Disallow: /catalogo/*" read as
allowed there (found 2026-10-03). The group used is the one naming our user agent, else "*", and
its Crawl-delay with it (review, 2026-11-27: Python's parser took the delay of any group whose name
is a word inside ours, such as "bot").
"""
import re
from urllib.parse import urlsplit

# a User-agent line names a product token: letters, "_" and "-" (RFC 9309), so "SaveOnGamesBot/1.0"
# or our whole User-Agent copied from a log names SaveOnGamesBot
PRODUCT_TOKEN = re.compile(r"[a-z_-]+")


class RobotsRules:
    def __init__(self, rules=(), crawl_delay=None):
        self.rules = list(rules)        # [(allow: bool, pattern text, compiled regex)]
        self.crawl_delay = crawl_delay  # seconds the chosen group asks between requests, or None

    @classmethod
    def parse(cls, text, user_agent):
        """The rules and Crawl-delay for `user_agent` from a robots.txt's text."""
        groups, agents, rules, delays, in_rules = [], [], [], [], False
        for line in text.splitlines():
            line = line.split("#", 1)[0].strip()
            if ":" not in line:
                continue
            field, value = (part.strip() for part in line.split(":", 1))
            field = field.lower()
            if field == "user-agent":
                if in_rules:                    # a new group starts
                    groups.append((agents, rules, delays))
                    agents, rules, delays, in_rules = [], [], [], False
                agents.append(_token(value))
            elif field in ("allow", "disallow"):
                in_rules = True
                if value:                       # "Disallow:" (empty) allows everything
                    rules.append((field == "allow", value))
            elif field == "crawl-delay":
                in_rules = True
                try:
                    delays.append(float(value))
                except ValueError:
                    pass
        if agents:
            groups.append((agents, rules, delays))

        ours = _token(user_agent)
        chosen = [g for g in groups if ours in g[0]] or [g for g in groups if "*" in g[0]]
        delays = [d for _, _, ds in chosen for d in ds]
        return cls(((allow, pattern, _regex(pattern)) for _, rules, _ in chosen for allow, pattern in rules),
                   max(delays) if delays else None)

    def allowed(self, url):
        parts = urlsplit(url)
        path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
        best = None                     # (length, allow)
        for allow, pattern, regex in self.rules:
            if regex.match(path):
                key = (len(pattern), allow)
                if best is None or key > best:
                    best = key
        return best is None or best[1]


def _token(agent):
    """A User-agent value or our User-Agent as its product token, in lower case; "*" stays "*"."""
    match = PRODUCT_TOKEN.match(agent.strip().lower())
    return match.group() if match else agent.strip()


def _regex(pattern):
    """A robots.txt path pattern as a regex matched from the start of the path."""
    end = pattern.endswith("$")
    body = pattern[:-1] if end else pattern
    return re.compile("".join(".*" if c == "*" else re.escape(c) for c in body) + ("$" if end else ""))
