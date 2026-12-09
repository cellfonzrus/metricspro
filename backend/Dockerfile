FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
# Headless Chromium for the epay Owner Portal sweep (#5b — WAF-protected SPA, Excel reports).
# Installs the browser + its OS libraries into the image. PLAYWRIGHT_BROWSERS_PATH=0 keeps the
# browser under the python package dir so it's found at runtime regardless of $HOME/user.
ENV PLAYWRIGHT_BROWSERS_PATH=0
RUN playwright install --with-deps chromium
# Real Google Chrome (channel='chrome') for the Cloudflare-fronted VidaPay/T-CETRA login — genuine
# Chrome clears the managed challenge far more often than bundled Chromium. `|| true` so a Chrome
# install hiccup NEVER fails the image build: vidapay_sweep._launch() falls back to Chromium.
RUN playwright install --with-deps chrome || true
COPY . .
EXPOSE 8000
# Gunicorn with uvicorn workers so the API isn't a single event-loop process under punch-time load.
#
# THE WORKER COUNT AND THE TIMEOUT ARE NOT SPELLED HERE (§CORE-74, owner 2026-12-08). They come from
# `app/core/capacity.py`, the one home for "how many requests may this platform serve at once", which
# honours WEB_CONCURRENCY when an operator sets it and otherwise computes a default from the
# container's OWN cgroup cpu/memory limits. The literal `-w 2` that used to live on this line was the
# whole reason the 2026-10-28 load test's recommendation #1 — raise the worker count, 1.6x the
# throughput and every one of 228 timeouts gone, no code change — sat undone for six weeks: no test
# could assert on it and no build could fail over it. Shell form so the substitution runs at
# container start, and `|| echo` so a container ALWAYS boots: a server that will not start is a
# worse outage than a server with two workers.
# --forwarded-allow-ips: BELIEVE THE EDGE ABOUT THE CLIENT'S SCHEME (access probe run 326,
# index §CORE-43). Without it uvicorn's default of 127.0.0.1 discards the edge's
# `x-forwarded-proto: https`, scope["scheme"] stays "http", and every absolute URL the framework
# builds downgrades the caller to plaintext -- measured on production as
# `GET /api/v1/core/me/ -> 307 Location: http://...`, i.e. "resend your Bearer token in the clear".
# The container is reachable only through the edge, and no authorization decision reads this scheme.
# Override per-environment with FORWARDED_ALLOW_IPS. Rule + locks: app/core/forwarded_tls.py.
CMD gunicorn app.main:app -k uvicorn.workers.UvicornWorker $(python -m app.core.capacity || echo "-w 2 --timeout 120") -b 0.0.0.0:8000 --forwarded-allow-ips=${FORWARDED_ALLOW_IPS:-*}
