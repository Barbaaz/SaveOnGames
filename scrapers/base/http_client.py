"""
HTTP for the scrapers, built to stay polite so the stores don't block us:

- One request at a time, at least MIN_INTERVAL seconds (+ random jitter) between requests
  to the same site, retries included. A larger Crawl-delay in robots.txt wins.
- URLs disallowed by the site's robots.txt are never fetched (wildcard rules included: robots.py).
- 403 / 429 (after Retry-After) stop the run: StoreBlocked, also when robots.txt is the one refused.
  We don't keep knocking.
- At most `max_requests` per run: RequestBudgetExceeded.
"""
import logging
import random
import time
from urllib.parse import urlsplit

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from .robots import RobotsRules

log = logging.getLogger(__name__)

# Every request says who is asking (docs/adr/0017, user, 2026-11-27), with a page that tells a store
# what the bot reads and how to stop it. CSTech's agents.md asked for this first (2026-10-31); a
# browser's User-Agent before that (2026-10-08)
BOT_INFO_URL = "https://github.com/Barbaaz/SaveOnGames/blob/main/docs/bot.md"
HEADERS = {
    "User-Agent": f"SaveOnGamesBot/1.0 (+{BOT_INFO_URL})"
}

MIN_INTERVAL = 3.0      # seconds between requests to the same site
JITTER = 2.0            # + random 0..JITTER seconds, so requests don't come at a fixed rhythm
MAX_REQUESTS = 600      # per store per run (a full Press Start run needs ~150)


class StoreBlocked(Exception):
    """The store answered 403 / 429: stop scraping it for now."""


class RequestBudgetExceeded(Exception):
    """More requests than allowed in one run; something is looping."""


class RobotsDisallowed(Exception):
    """The site's robots.txt asks crawlers not to fetch this URL."""


class ServerErrorRetry(Retry):
    """
    urllib3 also retries 429 / 413 when they carry Retry-After, sleeping it out each time (CSTech,
    2026-10-07: three 60 s waits, four requests on a 429). Only a 503's Retry-After is waited for.
    """
    RETRY_AFTER_STATUS_CODES = frozenset({503})


class HttpClient:
    def __init__(self, timeout=30, retries=3, min_interval=MIN_INTERVAL, jitter=JITTER, max_requests=MAX_REQUESTS,
                 user_agent=None):
        self.timeout = timeout
        self.user_agent = user_agent or HEADERS["User-Agent"]
        self.min_interval = min_interval
        self.jitter = jitter
        self.max_requests = max_requests
        self.request_count = 0
        self._last_request = {}     # host → time of the last request
        self._rules = {}            # host → RobotsRules: what may be fetched, Crawl-delay (None: robots.txt unreadable)

        self.session = requests.Session()
        self.session.headers.update(HEADERS)
        self.session.headers["User-Agent"] = self.user_agent

        # Retries only for temporary server errors, with growing waits (2, 4, 8 s).
        # 403 / 429 are not retried here: they mean "slow down / go away".
        retry = ServerErrorRetry(
            total=retries,
            backoff_factor=2,
            status_forcelist=[500, 502, 503, 504],
            allowed_methods=["GET"],
            respect_retry_after_header=True,
        )
        adapter = HTTPAdapter(max_retries=retry)
        self.session.mount("http://", adapter)
        self.session.mount("https://", adapter)

    def get(self, url, params=None):
        return self.request("GET", url, params=params)

    def post_json(self, url, data, headers=None):
        """
        A POST that answers JSON, for listings a store loads by script (Rádio Popular's
        "load more"). Same rules as GET: robots.txt, pause, budget, stop on 403 / 429; not retried.
        """
        return self.request("POST", url, data=data, headers=headers).json()

    def request(self, method, url, params=None, data=None, headers=None):
        host = urlsplit(url).netloc
        if not self._allowed(url, host):
            raise RobotsDisallowed(url)

        if self.request_count >= self.max_requests:
            raise RequestBudgetExceeded(f"{self.request_count} requests to {host} in this run")

        self._wait(host)
        self.request_count += 1
        response = self.session.request(method, url, params=params, data=data, headers=headers, timeout=self.timeout)
        self._last_request[host] = time.monotonic()

        if response.status_code in (403, 429):
            wait = response.headers.get("Retry-After")
            raise StoreBlocked(f"{host} answered {response.status_code}"
                               + (f" (Retry-After: {wait})" if wait else "") + f" for {url}")

        response.raise_for_status()
        return response

    def get_text(self, url, params=None):
        response = self.get(url, params)

        # Without a charset header requests assumes ISO-8859-1, which breaks accents
        if "charset" not in response.headers.get("content-type", "").lower():
            response.encoding = response.apparent_encoding

        return response.text

    def get_json(self, url, params=None):
        return self.get(url, params).json()

    # --- politeness ------------------------------------------------------

    def _wait(self, host):
        last = self._last_request.get(host)
        if last is None:
            return
        interval = max(self.min_interval, self._crawl_delay(host)) + random.uniform(0, self.jitter)
        remaining = interval - (time.monotonic() - last)
        if remaining > 0:
            time.sleep(remaining)

    def _robots_for(self, host):
        if host not in self._rules:
            try:
                robots_url = f"https://{host}/robots.txt"
                response = self.session.get(robots_url, timeout=self.timeout)
                self._last_request[host] = time.monotonic()
                # the site refuses even robots.txt: a block like a 403 on a page (paused for a day,
                # scheduler/jobs.py), not a failure to try again at the next run
                if response.status_code in (401, 403, 429):
                    raise StoreBlocked(f"{host} answered {response.status_code} for {robots_url}")
                # it can't serve it (5xx: RFC 9309 says assume everything is disallowed): crawl nothing
                if response.status_code >= 500:
                    self._rules[host] = RobotsRules.parse("User-agent: *\nDisallow: /", self.user_agent)
                else:
                    # No robots.txt (404) means everything is allowed
                    self._rules[host] = RobotsRules.parse(response.text if response.ok else "", self.user_agent)
            except requests.RequestException as e:
                log.warning("robots.txt of %s unreadable (%s); continuing with the default delay", host, e)
                self._rules[host] = None
        return self._rules[host]

    def _allowed(self, url, host):
        rules = self._robots_for(host)
        return rules is None or rules.allowed(url)

    def _crawl_delay(self, host):
        rules = self._robots_for(host)
        return float(rules.crawl_delay or 0) if rules else 0.0
