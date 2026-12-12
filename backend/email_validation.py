"""Conservative local email syntax and DNS checks; never probes SMTP mailboxes."""
from __future__ import annotations

import os
from dataclasses import asdict, dataclass
from typing import Any

import dns.exception
import dns.resolver
from email_validator import EmailNotValidError, validate_email


def _dns_timeout() -> float:
    try:
        configured = float(os.getenv("EMAIL_VALIDATION_DNS_TIMEOUT_SECONDS", "2"))
    except ValueError:
        configured = 2.0
    return max(0.25, min(configured, 3.0))


@dataclass(frozen=True)
class EmailCheck:
    status: str
    syntax_status: str
    domain_status: str
    mx_status: str
    risk_status: str
    mailbox_status: str
    dns_records: dict[str, Any]
    result_details: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _unknown_dns_result(
    *, syntax_status: str, dns_records: dict[str, Any], details: str
) -> EmailCheck:
    return EmailCheck(
        status="unknown",
        syntax_status=syntax_status,
        domain_status="unknown",
        mx_status="unknown",
        risk_status="unknown",
        mailbox_status="unknown",
        dns_records=dns_records,
        result_details=details,
    )


def validate_business_email(
    email_address: str,
    *,
    resolver: Any | None = None,
    timeout_seconds: float | None = None,
) -> EmailCheck:
    """Check syntax and domain MX/A/AAAA records with bounded DNS requests.

    A positive DNS result does not verify a mailbox. No SMTP connection is made.
    Resolver injection keeps the behavior testable without external DNS traffic.
    """
    address = email_address.strip() if isinstance(email_address, str) else ""
    try:
        parsed = validate_email(
            address,
            check_deliverability=False,
            allow_smtputf8=False,
            allow_display_name=False,
            # Keep syntax classification separate from DNS classification. Reserved
            # or single-label domains can parse and are marked domain-invalid below.
            test_environment=True,
        )
    except EmailNotValidError:
        return EmailCheck(
            status="invalid",
            syntax_status="invalid_syntax",
            domain_status="not_checked",
            mx_status="not_checked",
            risk_status="risky",
            mailbox_status="not_checked",
            dns_records={},
            result_details="The email address syntax or domain name is invalid. DNS and mailbox checks were skipped.",
        )

    timeout = timeout_seconds if timeout_seconds is not None else _dns_timeout()
    timeout = max(0.25, min(float(timeout), 3.0))
    dns_client = resolver or dns.resolver.Resolver()
    try:
        dns_client.timeout = timeout
        dns_client.lifetime = timeout
    except (AttributeError, TypeError):
        pass

    domain = parsed.ascii_domain
    records: dict[str, Any] = {"MX": [], "A": [], "AAAA": []}
    try:
        mx_answer = dns_client.resolve(domain, "MX", lifetime=timeout)
    except dns.resolver.NXDOMAIN:
        return EmailCheck(
            status="invalid", syntax_status="valid_syntax", domain_status="domain_invalid",
            mx_status="mx_missing", risk_status="risky", mailbox_status="unknown",
            dns_records=records,
            result_details="The domain does not exist in DNS. Mailbox existence was not checked.",
        )
    except dns.resolver.NoAnswer:
        mx_answer = None
    except (dns.resolver.NoNameservers, dns.resolver.LifetimeTimeout, dns.exception.Timeout, dns.exception.DNSException):
        return _unknown_dns_result(
            syntax_status="valid_syntax", dns_records=records,
            details="DNS could not determine whether the domain has mail records. Mailbox existence was not checked.",
        )

    if mx_answer is not None:
        mx_entries: list[dict[str, Any]] = []
        for item in mx_answer:
            exchange = str(getattr(item, "exchange", "")).rstrip(".")
            preference = int(getattr(item, "preference", 0))
            mx_entries.append({"preference": preference, "exchange": exchange or "."})
        records["MX"] = mx_entries[:20]
        # RFC 7505 Null MX explicitly states the domain accepts no mail.
        has_mail_exchanger = any(entry["exchange"] != "." for entry in mx_entries)
        if has_mail_exchanger:
            return EmailCheck(
                status="unknown", syntax_status="valid_syntax", domain_status="domain_valid",
                mx_status="mx_present", risk_status="not_risky", mailbox_status="unknown",
                dns_records=records,
                result_details="Syntax is valid and MX records are present. The specific mailbox was not tested and may not exist.",
            )
        return EmailCheck(
            status="risky", syntax_status="valid_syntax", domain_status="domain_valid",
            mx_status="mx_missing", risk_status="risky", mailbox_status="unknown",
            dns_records=records,
            result_details="The domain publishes a Null MX record and does not accept email. Mailbox existence was not checked.",
        )

    # An absent MX record can still be a valid mail domain if it has A/AAAA records.
    address_lookup_uncertain = False
    for record_type in ("A", "AAAA"):
        try:
            answer = dns_client.resolve(domain, record_type, lifetime=timeout)
            records[record_type] = [str(item) for item in answer][:20]
        except dns.resolver.NoAnswer:
            continue
        except dns.resolver.NXDOMAIN:
            # Continue in case another address family has an answer.
            continue
        except (dns.resolver.NoNameservers, dns.resolver.LifetimeTimeout, dns.exception.Timeout, dns.exception.DNSException):
            address_lookup_uncertain = True

    if records["A"] or records["AAAA"]:
        return EmailCheck(
            status="risky", syntax_status="valid_syntax", domain_status="domain_valid",
            mx_status="mx_missing", risk_status="risky", mailbox_status="unknown",
            dns_records=records,
            result_details="The domain resolves but has no MX record. This is a risk signal; mailbox existence was not checked.",
        )
    if address_lookup_uncertain:
        return _unknown_dns_result(
            syntax_status="valid_syntax", dns_records=records,
            details="DNS could not determine whether the domain resolves. Mailbox existence was not checked.",
        )
    return EmailCheck(
        status="invalid", syntax_status="valid_syntax", domain_status="domain_invalid",
        mx_status="mx_missing", risk_status="risky", mailbox_status="unknown",
        dns_records=records,
        result_details="The domain has no MX, A, or AAAA records. Mailbox existence was not checked.",
    )
