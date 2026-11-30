# Backup servisi: python slim (stdlib sqlite3 online backup) + pinlangan age binari.
# age release'lari rasmiy checksum fayli bermaydi (faqat .proof); SHA256 yuklab olingan
# arxivdan 2026-11-30 da hisoblab pinlandi. Yangilashda RUNBOOK 7.6.
FROM scratch AS age-amd64
ADD --checksum=sha256:cbe24006683f8eb669266162894b9a522a1af52f2665fbc63a4bb032ed26ac10 \
    https://github.com/FiloSottile/age/releases/download/v1.3.2/age-v1.3.2-linux-amd64.tar.gz /age.tgz
FROM scratch AS age-arm64
ADD --checksum=sha256:6b8dc4333c53a5a57c9e5834e3a48f92605d7154014cd07269ff3327db5d37f4 \
    https://github.com/FiloSottile/age/releases/download/v1.3.2/age-v1.3.2-linux-arm64.tar.gz /age.tgz

ARG TARGETARCH
FROM age-${TARGETARCH} AS age

FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
RUN groupadd --system --gid 10001 app \
    && useradd --system --uid 10001 --gid app --home-dir /nonexistent --shell /usr/sbin/nologin app
RUN --mount=from=age,source=/age.tgz,target=/tmp/age.tgz \
    tar -xzf /tmp/age.tgz -C /usr/local/bin --strip-components=1 age/age age/age-keygen \
    && age --version
# Holat volume'i (backup yozadi, bot read-only o'qiydi): uid 10001 egaligi named volume'ga ko'chadi.
RUN mkdir -p /backup-status && chown 10001:10001 /backup-status
COPY docker/backup/ /opt/backup/
RUN chmod 0755 /opt/backup/*.sh
USER app
HEALTHCHECK --interval=1h --timeout=5s --start-period=10m --retries=1 \
    CMD ["sh", "-c", "test -n \"$(find /tmp/last_ok -mmin -1560 2>/dev/null)\""]
ENTRYPOINT ["/opt/backup/loop.sh"]
