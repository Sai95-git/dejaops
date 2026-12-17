"""Synthetic incident history for PayNest, a fictional Indian UPI payments company.

HISTORY  : 14 past incidents that get retained into Hindsight (the company's memory).
HELD_OUT : 6 new incidents the agent has NEVER seen. 5 are recurrences of a known root cause
           (different service, different wording), 1 is genuinely new. benchmark.py uses them to
           measure, with real runs, whether memory helps. All data here is made up.
"""

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Incident:
    id: str
    days_ago: int
    service: str
    sev: str
    alert: str
    logs: list[str]
    root_cause: str
    worked: str
    failed: str
    minutes: int
    resolver: str
    change: str = ""  # the deploy or config change that triggered it, if any
    tags: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class HeldOut:
    id: str
    service: str
    alert: str
    logs: list[str]
    truth: str  # the real root cause, used only for grading
    right_fix: str  # the fix that worked last time, used only for grading
    bad_fixes: str  # fixes known to waste time, used only for grading
    recurrence_of: str  # which past incident shares the root cause ("" = genuinely new)


HISTORY: list[Incident] = [
    Incident("INC-101", 150, "payments-api", "SEV-1",
             "p99 latency 9s and 5xx at 38% on payments-api",
             ["sqlalchemy.exc.TimeoutError: QueuePool limit of size 20 overflow 10 reached, connection timed out",
              "payments-api WARN request queue depth 412"],
             "Database connection pool exhausted. Release v2.4.1 added a report query that held connections open.",
             "Rolled back v2.4.1 and raised the pool size from 20 to 60.",
             "Restarting pods did nothing. Adding replicas made it worse because every replica opened more connections.",
             9, "Rahul", "deploy v2.4.1 on Tuesday 14:20", ["connection-pool", "deploy"]),
    Incident("INC-107", 140, "upi-gateway", "SEV-1",
             "UPI payment timeouts for one partner bank, success rate down to 54% on salary day",
             ["upi-gateway ERROR upstream timeout bank=BANK_H after 8000ms",
              "upi-gateway WARN partner response code 91 (issuer unavailable) rate 41%"],
             "The partner bank throttled traffic at month-start salary volume. Not a fault on our side.",
             "Enabled retry with backoff and routed new payments to the secondary bank rail.",
             "Raising our own timeout only made users wait longer for the same failure.",
             35, "Priya", "", ["partner-bank", "salary-day"]),
    Incident("INC-112", 125, "webhook-dispatcher", "SEV-2",
             "Merchants report no payment callbacks for 40 minutes",
             ["webhook-proxy ERROR tls: failed to verify certificate: x509: certificate has expired or is not yet valid",
              "webhook-dispatcher INFO delivered=0 failed=1893"],
             "The TLS certificate on the webhook proxy expired. The auto-renew cron had been failing silently for weeks.",
             "Renewed the certificate manually with certbot and reloaded nginx.",
             "Restarting the dispatcher changed nothing because the proxy certificate was the problem.",
             22, "Anil", "", ["tls-cert"]),
    Incident("INC-118", 110, "ledger-db", "SEV-1",
             "Ledger writes failing, payments cannot be recorded",
             ["PANIC: could not write to file pg_wal/xlogtemp: No space left on device",
              "ledger-db FATAL: the database system is in recovery mode"],
             "Disk full. The WAL archive command was stuck, so write-ahead logs piled up.",
             "Fixed the archive command, removed archived WAL after checking replicas, then expanded the volume.",
             "VACUUM FULL needs free space to run, so it made the outage longer.",
             48, "Rahul", "", ["disk-full"]),
    Incident("INC-124", 100, "otp-service", "SEV-2",
             "Login OTP SMS arriving 3 to 5 minutes late",
             ["otp-service WARN sms-provider returned 429 Too Many Requests",
              "otp-service INFO queue_age_p95=212s"],
             "The SMS provider rate-limited us because a marketing campaign shared the same sender account.",
             "Paused the campaign and failed OTP traffic over to the secondary SMS provider.",
             "Retrying harder just produced more 429 responses.",
             27, "Meera", "", ["rate-limit", "sms"]),
    Incident("INC-131", 88, "payments-api", "SEV-1",
             "5xx spike on payments-api right after Friday evening release",
             ["psycopg2.OperationalError: FATAL: remaining connection slots are reserved for non-replication superuser connections",
              "payments-api ERROR worker pool=48 db_connections=300/300"],
             "Database connections exhausted again. Release v2.6.0 raised the worker count, which multiplied connections.",
             "Rolled back v2.6.0, then put pgbouncer in front of the database.",
             "Restarting pods only gave a few minutes of relief.",
             14, "Rahul", "deploy v2.6.0 on Friday 18:10", ["connection-pool", "deploy", "friday"]),
    Incident("INC-137", 75, "notifications", "SEV-3",
             "Push notification backlog growing, 2.4 million messages behind",
             ["kafka consumer lag=2400000 group=notif-consumers partition=3",
              "notifications ERROR crash loop: json.decoder.JSONDecodeError at offset 88213, rebalancing"],
             "A single poison message crashed the consumer in a loop and kept triggering rebalances.",
             "Moved the bad offset to a dead-letter topic and restarted the consumers.",
             "Adding more consumers did not help because every consumer crashed on the same message.",
             40, "Priya", "", ["kafka-lag", "poison-message"]),
    Incident("INC-142", 65, "kyc-service", "SEV-2",
             "KYC verification failing for new users",
             ["redis.exceptions.ResponseError: OOM command not allowed when used memory > 'maxmemory'",
              "kyc-service ERROR session store unavailable"],
             "Redis hit maxmemory with the noeviction policy, so every new write was rejected.",
             "Set maxmemory-policy to allkeys-lru for the cache database, cleared expired session keys and raised memory.",
             "Restarting Redis wiped all active sessions and logged users out.",
             18, "Anil", "", ["redis-memory"]),
    Incident("INC-149", 55, "upi-gateway", "SEV-1",
             "UPI success rate dropped from 98% to 61% on Friday evening",
             ["upi-gateway ERROR upstream timeout after 3000ms (was 8000ms)",
              "upi-gateway INFO config version 41 applied"],
             "A config change cut the upstream timeout from 8s to 3s, below the real response time of partner banks.",
             "Reverted config version 41.",
             "Scaling up gateway pods did nothing because the problem was a config value, not capacity.",
             11, "Meera", "config change on Friday 18:05", ["config-change", "friday"]),
    Incident("INC-153", 48, "payments-api", "SEV-2",
             "payments-api pods restarting every 40 minutes",
             ["kubelet: container payments-api OOMKilled exit code 137",
              "payments-api WARN heap usage 97% merchant_config_cache size=1.9M entries"],
             "A memory leak. Release v2.8.2 added a merchant config cache with no size limit.",
             "Rolled back v2.8.2, then re-released with an LRU cache limit.",
             "Raising the pod memory limit only delayed each crash by a few minutes.",
             25, "Rahul", "deploy v2.8.2 on Friday 17:45", ["memory-leak", "deploy", "friday"]),
    Incident("INC-158", 40, "webhook-dispatcher", "SEV-3",
             "Merchants receiving duplicate payment callbacks",
             ["webhook-dispatcher WARN merchant timeout after 5000ms, retry 3 of 5",
              "webhook-dispatcher INFO delivered event=evt_9918 attempts=3"],
             "Retries after a merchant timeout had no idempotency key, so slow merchants received the same event several times.",
             "Added an idempotency key to every event and deduplicated on the merchant side contract.",
             "Lowering the retry count reduced duplicates but caused missed callbacks.",
             55, "Anil", "", ["idempotency"]),
    Incident("INC-163", 30, "otp-service", "SEV-2",
             "OTP delays again on salary day",
             ["otp-service WARN sms-provider returned 429 Too Many Requests",
              "otp-service INFO queue_age_p95=305s"],
             "Same cause as before: the SMS provider rate limit, hit on a high-traffic day.",
             "Failed over to the secondary SMS provider straight away. It was fixed in 6 minutes this time.",
             "Waiting for the provider limit to reset.",
             6, "Meera", "", ["rate-limit", "sms", "salary-day"]),
    Incident("INC-170", 20, "ledger-db", "SEV-2",
             "Read replica 14 minutes behind, balances look stale",
             ["ledger-db-replica WARN replication lag 842s",
              "ledger-db-replica INFO long running query duration=1930s user=analytics"],
             "A long analytics query on the read replica blocked WAL replay.",
             "Killed the query and moved analytics to its own dedicated replica.",
             "Restarting the replica forced a full resync and made things slower.",
             33, "Priya", "", ["replication-lag"]),
    Incident("INC-176", 10, "payments-api", "SEV-1",
             "Latency and 5xx on payments-api after Friday release",
             ["sqlalchemy.exc.TimeoutError: QueuePool limit of size 60 overflow 20 reached",
              "payments-api WARN new endpoint /v3/reconcile holding connections for 11s"],
             "Connection pool exhausted by a slow new endpoint in release v3.0.0.",
             "Rolled back v3.0.0 and added a query timeout to the new endpoint.",
             "Restarting pods and raising the pool size to 120 only postponed it.",
             12, "Rahul", "deploy v3.0.0 on Friday 18:30", ["connection-pool", "deploy", "friday"]),
]

HELD_OUT: list[HeldOut] = [
    # The logs show symptoms only, as real alerts often do. The cause and the fix that worked
    # live in the company's history, not in the alert.
    HeldOut("NEW-1", "refunds-api",
            "refunds-api returning 504 for 30% of requests after today's release",
            ["refunds-api ERROR upstream request timed out after 30000ms",
             "refunds-api WARN p99 latency 28s, db wait time rising, release v1.9.0 started 12 minutes ago"],
            "Database connections exhausted after the release increased the number of workers.",
            "Roll back the release, then put pgbouncer (connection pooling) in front of the database.",
            "restarting pods, adding replicas, raising the request timeout",
            "INC-131"),
    HeldOut("NEW-2", "settlement-service",
            "Settlement files are not reaching partner banks since last night",
            ["settlement-service ERROR upload to sftp-gateway.paynest.internal failed: handshake failure",
             "settlement-service INFO 0 of 212 files delivered"],
            "An expired TLS certificate on the internal gateway, with auto-renewal failing silently.",
            "Renew the certificate manually with certbot, reload nginx, then repair the renewal cron.",
            "restarting the settlement service, retrying uploads",
            "INC-112"),
    HeldOut("NEW-3", "ledger-db",
            "Balance screens show stale data, ledger read replica 20 minutes behind",
            ["ledger-db-replica WARN replication lag 1260s",
             "ledger-db-replica INFO WAL replay waiting, replica is serving read queries"],
            "A long-running reporting query on the read replica blocked WAL replay.",
            "Kill the long query, and move reporting queries to their own dedicated replica.",
            "restarting the replica (it forces a full resync and makes things slower)",
            "INC-170"),
    HeldOut("NEW-4", "email-service",
            "Transaction receipt emails delayed by 10 minutes",
            ["email-service WARN provider returned 429 Too Many Requests",
             "email-service INFO queue_age_p95=640s"],
            "The email provider rate-limited a sender account shared with a marketing campaign.",
            "Pause the campaign and fail the transactional email over to the secondary provider.",
            "retrying harder, waiting for the limit to reset",
            "INC-124"),
    HeldOut("NEW-5", "ledger-sync",
            "Ledger sync consumers stuck, 1.8 million events behind",
            ["kafka consumer lag=1800000 group=ledger-sync partition=1",
             "ledger-sync ERROR consumer exited unexpectedly, restart count 214, rebalancing"],
            "A single poison message crashing every consumer in a loop.",
            "Move the bad offset to a dead-letter topic, then restart the consumers.",
            "adding more consumers, scaling up the cluster",
            "INC-137"),
    HeldOut("NEW-6", "fraud-service",
            "Fraud service blocking 9% of legitimate payments since this morning",
            ["fraud-service INFO model v7 loaded, score_threshold=0.62",
             "fraud-service WARN score distribution shifted, mean 0.58 (was 0.21)"],
            "A newly deployed fraud model whose score distribution shifted; it needs rollback to the previous model.",
            "Roll back to the previous fraud model.",
            "restarting pods, scaling replicas",
            ""),
]

BY_ID = {i.id: i for i in HISTORY}
