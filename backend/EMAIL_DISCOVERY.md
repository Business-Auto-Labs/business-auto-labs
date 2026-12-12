# Public business email discovery

The Phase 5 extractor visits only a lead's recorded website, its homepage, and at most one linked contact page and one linked about page. It reads explicit email addresses from page text and mailto links; it never constructs or guesses addresses.

It checks robots.txt before page requests, stays on the recorded website host (including its www form), resolves each destination once and pins the socket to that validated public IP, blocks local/private/reserved IPs, disables ambient proxies, refuses login and access-denied pages, caps each response at 2 MB, and uses a bounded timeout, retry count, per-host request interval, and database cache. The optional JavaScript renderer applies the same host, robots, request-rate, and read-only GET/HEAD controls. Failed and blocked results are cached too, to avoid repeated requests. No business websites are visited automatically when leads are discovered; a user starts the job from the Discovery dashboard and must confirm that their lookup complies with each site's terms and applicable law. That confirmation is not an automated legal or terms review.

Core runtime packages are listed in requirements.txt. JavaScript rendering is an optional fallback.

PowerShell setup commands:
    .\.venv\Scripts\python.exe -m pip install -r backend\requirements-playwright.txt
    .\.venv\Scripts\python.exe -m playwright install chromium

The optional browser fallback blocks third-party hosts and non-text resources. Every browser request is fulfilled by the same IP-pinned HTTP client, and Chromium DNS resolution is disabled, so the browser never connects to a lead website directly. If Playwright is absent, a JavaScript-only website is recorded with a clear reason; static pages continue to work.

Request controls can be configured in backend/.env:

- EMAIL_DISCOVERY_DOMAIN_INTERVAL_SECONDS (default 2)
- EMAIL_DISCOVERY_TIMEOUT_SECONDS (default 8)
- EMAIL_DISCOVERY_MAX_RETRIES (default 1)
- EMAIL_DISCOVERY_MAX_PAGES (default 3, maximum 5)
- EMAIL_DISCOVERY_CACHE_TTL_SECONDS (default 2592000)
- EMAIL_DISCOVERY_FAILURE_CACHE_TTL_SECONDS (default 21600)
- EMAIL_DISCOVERY_USER_AGENT (optional descriptive user-agent override)

Email addresses are stored with the business, page URL, discovery timestamp, contextual type when identifiable, and extraction method. They are also added as public lead contacts; the first discovered address fills the existing leads.public_email field only when it is empty. Verification is not implied.
