"""Generic email (IMAP) inbox sweep I/O — sibling of ftp_sweep.py. Pure IMAP/email parsing, no
app/DB deps (the router does the routing to parsers + processed-tracking, so no circular import).
Pulls attachments whose filename matches an fnmatch glob and returns their bytes; the router routes
each through the existing /upload pipeline exactly like the FTP sweep.

Extraction is deliberately tolerant (the recurring "the email arrives but the file won't come out"
class of bug): it unwraps .zip attachments, recovers spreadsheet/CSV parts that arrive WITHOUT a
filename (inline / octet-stream), descends nested forwarded messages, and — since 2027-01-02,
§COMMCALC-07.13 — offers every TABLE PRINTED IN THE BODY as a named CSV part, because a report that
arrives as text in the mail is a report (see `body_table_parts`). list_messages() also returns
a full MIME part inventory so Test connection can SHOW what is inside an email even when nothing matched.
"""
import email
import imaplib
import io
import os
import time
from datetime import datetime, timedelta, timezone
from email.header import decode_header

from app.core import body_limit as _bounds        # the one home for "how large may a payload be"
from app.modules.commcalc import archive_read as _archive  # THE one home for "what is in this archive" (§COMMCALC-102)
from app.modules.commcalc import email_body_table as _bodytab  # THE one home for "what tables are in this body" (§COMMCALC-07.13)
from app.modules.commcalc.ftp_sweep import match_upload_type  # shared glob → upload_type logic
from app.modules.commcalc import data_lineage_registry as _lineage  # replaces_whole_period (pure data)

# Extensions a downstream reader can actually read. `.pdf` joined them 2026-12-03 (§COMMCALC-07.7,
# owner: *"the email will come as a pdf"*): a back-office report emailed as a PDF is an ordinary feed,
# and until the platform had one home for a PDF's ruled table there was nothing to hand it to — so an
# emailed PDF was not even EXTRACTED here, which is why it never reached a parser to be refused by.
_DATA_EXTS = (".xlsx", ".xlsm", ".xlsb", ".xls", ".csv", ".txt", ".tsv", ".pdf")
# Content-Types that mean "this part is a spreadsheet/CSV" even when it has no filename.
_DATA_MIMES = {
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "application/vnd.ms-excel",
    "application/vnd.ms-excel.sheet.macroenabled.12",
    "application/vnd.ms-excel.sheet.binary.macroenabled.12",
    "text/csv", "application/csv", "application/x-csv",
    "text/comma-separated-values", "text/tab-separated-values",
    "application/pdf",
}


def _decode(s):
    """Decode an RFC2047-encoded header/filename to a plain str."""
    if not s:
        return ""
    parts = []
    for txt, enc in decode_header(s):
        if isinstance(txt, bytes):
            try:
                parts.append(txt.decode(enc or "utf-8", "replace"))
            except Exception:
                parts.append(txt.decode("utf-8", "replace"))
        else:
            parts.append(txt)
    return "".join(parts)


def _connect(cfg):
    host = (cfg.get("imap_host") or "").strip()
    if not host:
        raise ValueError("IMAP host not configured")
    port = int(cfg.get("imap_port") or (993 if cfg.get("use_ssl", True) else 143))
    user = (cfg.get("username") or "").strip()
    pw = cfg.get("password") or ""
    # Gmail / Yahoo / Outlook / iCloud App Passwords are SHOWN as 4 groups of 4 ("abcd efgh ijkl mnop"),
    # but IMAP wants the 16 characters with NO spaces — pasting them with the display spaces is the #1
    # cause of "[AUTHENTICATIONFAILED] Invalid credentials". Strip the spaces when it matches that shape
    # (16 alphanumerics once spaces are removed); otherwise just trim the ends so a normal password is safe.
    _nospace = pw.replace(" ", "")
    pw = _nospace if (" " in pw and len(_nospace) == 16 and _nospace.isalnum()) else pw.strip()
    # timeout=30 (2026-08-04 PRODUCTION OUTAGE FIX): imaplib's default socket timeout is None =
    # INFINITE. This sweep runs hourly on the web process's event loop; when the mail host wedged
    # (Bluehost, twice today) the connect/read hung forever and froze the ENTIRE backend — the
    # 000-everywhere signature. FTP (_connect in ftp_sweep.py) already had timeout=30; IMAP did not.
    if cfg.get("use_ssl", True):
        M = imaplib.IMAP4_SSL(host, port, timeout=30)
    else:
        M = imaplib.IMAP4(host, port, timeout=30)
        try:
            M.starttls()
        except Exception:
            pass
    M.login(user, pw)
    M.select((cfg.get("mailbox") or "INBOX"), readonly=True)
    return M


# A hard, non-retryable configuration problem — retrying can't fix it, so fail fast.
_CONNECT_FATAL_HINTS = ("host not configured", "nodename nor servname", "name or service not known",
                        "no address associated", "getaddrinfo")


def _connect_resilient(cfg, attempts=3, backoff=2.0):
    """Connect for the interactive TEST button, riding through a TRANSIENT block instead of surfacing it
    as a hard failure. The owner's report (2026-08-30): "tested → failed; re-entered the SAME password →
    worked." The password was never lost — mail hosts (Gmail/Outlook especially) temporarily throttle
    frequent logins and return it AS an auth error, so a one-shot test can fail while the very next
    attempt succeeds. This retries a couple of times with a short backoff so the user doesn't have to
    re-type a password that was fine all along. A genuinely wrong host fails fast (no point retrying);
    a genuinely wrong password simply fails after the retries, unchanged. Used only by the sync test
    path — the scheduled sweep is left single-shot (it self-heals on its next run, and this runs on the
    event loop where blocking sleeps are avoided)."""
    last = None
    for i in range(max(1, attempts)):
        try:
            return _connect(cfg)
        except Exception as e:  # noqa: BLE001 — classify below, re-raise the real error at the end
            last = e
            if any(h in str(e).lower() for h in _CONNECT_FATAL_HINTS):
                raise
            if i < attempts - 1:
                time.sleep(backoff)
    raise last


def _search_criteria(cfg):
    """Build IMAP search args: bound by SINCE <since_days> and optional FROM <from_filter>."""
    crit = []
    days = int(cfg.get("since_days") or 14)
    since = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%d-%b-%Y")
    crit += ["SINCE", since]
    frm = (cfg.get("from_filter") or "").strip()
    if frm:
        crit += ["FROM", frm]
    return crit


def _folder_candidates(cfg):
    """Folders the sweep searches: the configured mailbox (default INBOX) PLUS the common Junk/Spam folders.
    A daily report the mail host silently re-files to Spam is the classic 'the email stopped ingesting' cause
    that has NOTHING to do with the sweep (owner 2026-08-28: b2bsoft is email-only because the portal's 2FA
    locked us out — so the ingest path must self-heal a mis-filed report, since re-pulling from the portal is
    not an option). Only folders that actually exist + SELECT are used; a host without Junk/Spam just scans
    the primary exactly as before. All Mail is deliberately NOT scanned (it re-includes every message)."""
    primary = (cfg.get("mailbox") or "INBOX").strip() or "INBOX"
    out, seen = [primary], {primary.lower()}
    for cand in ("Junk", "Spam", "Junk E-mail", "Junk Email", "[Gmail]/Spam",
                 "INBOX.Junk", "INBOX.Spam", "Bulk Mail"):
        if cand.lower() not in seen:
            seen.add(cand.lower())
            out.append(cand)
    return out


def _iter_messages(M, cfg):
    """Yield (message_id, email.message.Message) for messages matching the search window, across the primary
    mailbox AND Junk/Spam (so a mis-filed report is still found). Folders that don't exist are skipped."""
    for folder in _folder_candidates(cfg):
        try:
            typ, _sel = M.select(folder, readonly=True)
            if typ != "OK":
                continue
        except Exception:
            continue     # folder absent on this host — skip, never fail the whole sweep
        try:
            typ, data = M.search(None, *_search_criteria(cfg))
        except Exception:
            continue
        if typ != "OK" or not data or not data[0]:
            continue
        for num in data[0].split():
            typ, msgdata = M.fetch(num, "(RFC822)")
            if typ != "OK" or not msgdata or not msgdata[0]:
                continue
            msg = email.message_from_bytes(msgdata[0][1])
            # Message-ID is stable across folders; the uid fallback is folder-scoped so it can't collide.
            mid = (msg.get("Message-ID") or msg.get("Message-Id") or "").strip() or f"uid-{folder}-{num.decode()}"
            yield mid, msg


def _ext_from_magic(payload):
    """Best-guess file extension from the leading magic bytes."""
    if not payload:
        return ""
    if payload[:4] == b"PK\x03\x04":       # ZIP container (xlsx is one too)
        return ".xlsx"
    if payload[:4] == b"\xD0\xCF\x11\xE0":  # OLE2 compound doc (legacy .xls)
        return ".xls"
    return ".csv"


def _ext_for_mime(ctype):
    ctype = (ctype or "").lower()
    if "spreadsheetml" in ctype:
        return ".xlsx"
    if "ms-excel" in ctype:
        return ".xls"
    if "tab-separated" in ctype:
        return ".tsv"
    if "csv" in ctype or "comma-separated" in ctype:
        return ".csv"
    return ""


def _looks_like_data(fname, ctype, payload):
    """Is this part a spreadsheet/CSV we can ingest — by extension, MIME, or magic bytes?
    Used ONLY for parts that arrive without a filename (so we never misread an email body as a file)."""
    if (fname or "").lower().endswith(_DATA_EXTS):
        return True
    if (ctype or "").lower() in _DATA_MIMES:
        return True
    if payload and payload[:4] in (b"PK\x03\x04", b"\xD0\xCF\x11\xE0"):
        return True
    if payload and payload[:5] == b"%PDF-":
        return True
    return False


def _sniff_csv(payload):
    """Last resort for a nameless octet-stream attachment: does its head decode to delimited text?
    (A real CSV mailed with no filename and no text/csv MIME — otherwise indistinguishable from binary.)"""
    if not payload or payload[:4] in (b"PK\x03\x04", b"\xD0\xCF\x11\xE0"):
        return False
    head = payload[:4096]
    txt = None
    for enc in ("utf-8", "latin-1"):
        try:
            txt = head.decode(enc)
            break
        except Exception:
            continue
    if not txt or ("\n" not in txt and "\r" not in txt):
        return False
    if not any(d in txt for d in (",", "\t", ";")):
        return False
    printable = sum(1 for c in txt if c.isprintable() or c in "\r\n\t")
    return printable / max(len(txt), 1) > 0.9


def _is_zip_archive(fname, payload):
    """True when a part is a real archive we should unwrap — NOT an .xlsx (which is also a PK zip).

    DEREFERENCED, never re-answered: `archive_read.looks_like_archive` (§COMMCALC-102). This sweep
    used to decide it here, and that is where the fact that an archive can be PASSWORD-PROTECTED
    had nowhere to live.
    """
    return _archive.looks_like_archive(payload, fname)


def _unzip_data(payload, *, password=None):
    """Every ingestible data file inside an archive attachment, and the PROBLEMS that stopped the
    rest coming out: `([(inner_filename, inner_bytes)], [sentence])`.

    THE PROBLEMS ARE THE POINT. This function used to be `except Exception: continue`, so an
    encrypted member, a refused password and an unsupported compression all read as an archive with
    nothing in it — the weekly statement arriving forever and never landing, with nothing that reads
    like a failure. The ceilings and the sentences are the one home's; `_DATA_EXTS` is THIS reader's
    own vocabulary, so it is passed in rather than assumed there.
    """
    try:
        out = _archive.read_members(payload, password=password, want=_DATA_EXTS)
    except _archive.UnreadableArchive as e:
        return [], [str(e)]
    return out["files"], out["problems"]


def _leaf_parts(msg):
    """Yield a descriptor for every leaf MIME part (skipping multipart/message containers, which
    walk() descends into anyway). Basis for both extraction and the Test-connection diagnostics."""
    for part in msg.walk():
        if part.get_content_maintype() == "multipart":
            continue
        if part.get_content_type() == "message/rfc822":
            continue  # container: walk() already yields its embedded message's parts
        try:
            payload = part.get_payload(decode=True)
        except Exception:
            payload = None
        disp = (part.get("Content-Disposition") or "")
        yield {
            "content_type": (part.get_content_type() or "").lower(),
            "disposition": disp,
            "filename": _decode(part.get_filename()),
            "payload": payload,
            "size": len(payload or b""),
        }


def _attachments(msg, *, archive_password=None, problems=None):
    """Yield (filename, payload_bytes) for every ingestible attachment in a message.

    `archive_password` is the mailbox's stored archive credential, handed in ALREADY OPENED by the
    caller (`portal_secret`, index §CORE-03) — this module never reads it from the database and never
    puts it in a sentence. `problems` (optional list) collects the one-sentence reasons a member of
    an archive could NOT be opened, so the caller journals them against the message instead of
    recording an archive with nothing in it. Omit it and nothing is lost but the diagnosis.

    Tolerant by design — this is where "the email is here but the file won't extract" gets fixed:
      • real .zip attachments are unwrapped and each inner data file is yielded on its own, with the
        mailbox's archive password when the member is sealed;
      • a spreadsheet/CSV part with NO filename (inline / octet-stream) is recovered and given a
        synthesized name so the pattern rules + parser have something to work with;
      • any normally-named attachment flows through exactly as before (no regression to Boost).
    """
    idx = 0
    for leaf in _leaf_parts(msg):
        payload = leaf["payload"]
        if not payload:
            continue
        fname = leaf["filename"]
        ctype = leaf["content_type"]
        disp = (leaf["disposition"] or "").lower()

        # (1) A real .zip → unwrap and yield the inner data files. A member that could NOT be
        #     opened is REPORTED, never skipped into silence (§COMMCALC-102).
        if _is_zip_archive(fname, payload):
            _files, _probs = _unzip_data(payload, password=archive_password)
            if problems is not None:
                for _p in _probs:
                    if _p not in problems:
                        problems.append(_p)
            for zn, zb in _files:
                yield zn, zb
            continue

        # (2) Any named attachment flows through unchanged (pattern-match filters it downstream).
        if fname:
            yield fname, payload
            continue

        # (3) NEW: a nameless part that is clearly a spreadsheet/CSV — by MIME, magic bytes, or (for an
        #     explicitly-marked attachment) a text sniff — gets a synthesized name so it can match + parse.
        if _looks_like_data(fname, ctype, payload):
            idx += 1
            ext = _ext_for_mime(ctype) or _ext_from_magic(payload)
            yield f"attachment-{idx}{ext}", payload
        elif "attachment" in disp and _sniff_csv(payload):
            idx += 1
            yield f"attachment-{idx}.csv", payload


def body_table_parts(msg):
    """Yield (filename, csv_bytes) for every TABLE PRINTED IN THE MESSAGE BODY.

    OWNER 2027-01-02: *"the email have data in teh body of the email not the attachment for all emails
    coming from paramount which is the master agent"*. Until this existed, `_attachments` was the only
    answer to "what data did this message carry", and it can only see parts that have bytes of their
    own — so a report printed into the body never arrived, could not go stale, and reached the platform
    only when somebody pasted it by hand.

    A body table becomes a NAMED CSV PART and nothing else changes: it is handed to the caller's loop
    beside the attachments, so the tenant's own filename rules route it, the (message_id, filename)
    journal deduplicates it, the payload ceiling bounds it and the backlog collapse applies to it. A
    routing vocabulary of its own would be a second answer to a question the globs already answer.

    THE GATE IS THE TENANT'S OWN RULE. Every email has a body, so the part is always OFFERED and only a
    declared filename rule makes it a feed; a body with no table offers nothing, and a body whose name
    matches no rule is REPORTED as unrouted rather than imported. The subject is text a stranger wrote
    — `email_body_table.safe_name` is what keeps it from being anything but a name.
    """
    html_parts, text_parts = [], []
    for leaf in _leaf_parts(msg):
        if leaf["filename"]:
            continue                      # a named part is an attachment, whatever its type
        payload = leaf["payload"]
        if not payload:
            continue
        ct = leaf["content_type"]
        if ct not in ("text/html", "text/plain"):
            continue
        try:
            txt = payload.decode("utf-8", "replace")
        except Exception:
            continue
        (html_parts if ct == "text/html" else text_parts).append(txt)
    if not html_parts and not text_parts:
        return
    tables = _bodytab.tables_in_body(html="\n".join(html_parts), text="\n".join(text_parts))
    subject = _decode(msg.get("Subject")) or "message body"
    for name, payload in _bodytab.body_parts(subject, tables):
        yield name, payload


def _part_inventory(msg):
    """Human-readable list of every leaf part (for Test-connection diagnostics). The email body
    (text/plain, text/html) is collapsed to a single 'body' note so the file parts stand out."""
    parts, bodies = [], 0
    for leaf in _leaf_parts(msg):
        ct = leaf["content_type"]
        if ct in ("text/plain", "text/html") and not leaf["filename"]:
            bodies += 1
            continue
        parts.append({
            "content_type": ct,
            "filename": leaf["filename"] or "(no filename)",
            "size": leaf["size"],
            "disposition": (leaf["disposition"] or "").split(";")[0].strip() or "(none)",
        })
    if bodies:
        parts.append({"content_type": "text/*", "filename": "(message body)", "size": 0,
                      "disposition": f"{bodies} body part(s)"})
    return parts


def list_messages(cfg, limit=50):
    """For the test/preview: recent messages with from/subject/date + the ingestible files we can
    extract (with pattern match) AND a full MIME part inventory so a non-matching email is diagnosable.
    Read-only."""
    patterns = cfg.get("patterns") or []
    M = _connect_resilient(cfg)
    out = []
    try:
        for mid, msg in _iter_messages(M, cfg):
            atts = []
            # The preview is the screen a person is LOOKING AT when they ask why nothing imported, so
            # it is the first place an unopenable archive has to say so.
            probs = []
            for fname, payload in _attachments(msg, archive_password=cfg.get("archive_password"),
                                               problems=probs):
                atts.append({"name": fname, "size": len(payload or b""),
                             "matches": match_upload_type(fname, patterns)})
            # The body's own tables, on the same list and marked as such, because "the data is in the
            # email, not in a file" is precisely what this preview is read to find out.
            for fname, payload in body_table_parts(msg):
                atts.append({"name": fname, "size": len(payload or b""), "in_body": True,
                             "matches": match_upload_type(fname, patterns)})
            out.append({"from": _decode(msg.get("From")), "subject": _decode(msg.get("Subject")),
                        "date": msg.get("Date") or "", "attachments": atts,
                        "problems": probs,
                        "parts": _part_inventory(msg)})
            if len(out) >= limit:
                break
    finally:
        try:
            M.logout()
        except Exception:
            pass
    return out


def _msg_sent_at(msg):
    """When the message was SENT, as an aware datetime — or None if the Date header is missing/unparseable.
    None is meaningful: the backlog collapse below refuses to order a group it cannot date."""
    try:
        dt = email.utils.parsedate_to_datetime(msg.get("Date"))
    except Exception:
        return None
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _collapse_superseded(entries, superseded):
    """BACKLOG COLLAPSE. Given this sweep's candidate attachments, drop the ones a NEWER copy of the same
    report will overwrite anyway, and report them on `superseded` so the caller can journal them.

    WHY (Boost, 2026-09-20). While the house mailbox's login was rejected, ~336 hourly copies of the same
    b2bsoft sales report piled up. The sweep drained them in ARRIVAL ORDER and every `daily_sales` ingest
    DELETES (org, period) and re-inserts — so it performed 336 full 1.1 MB imports to reach the state the
    newest file alone describes, ~30 per sweep, showing a part-month for hours in between, and moving the
    feed BACKWARD whenever an older message was processed after a newer one.

    THE RULE, and it is narrow on purpose:
      • only for an upload type DECLARED whole-period-replacing (`data_lineage_registry`). Anything
        incremental, append-only, or replacing a slice narrower than the period is never collapsed — the
        default for an unlisted type is to process every message.
      • grouped by (upload_type, filename, YEAR-MONTH SENT). The month key keeps a month boundary honest:
        the last August report and the first September report share a filename but are different periods,
        so both survive.
      • an UNDATEABLE message (no parseable Date header) has an unknown period, so it is never collapsed
        away and never supersedes anything: it keys its own group and is always ingested. Its dateable
        siblings still collapse among themselves — they are provably ordered. Keeping it costs one extra
        import; dropping it could cost a period, so the asymmetry is deliberate.

    The kept entry is the newest by sent_at. Superseded payloads are released immediately, so a 336-message
    backlog costs one message's bytes at a time rather than ~370 MB."""
    groups, passthrough = {}, []
    for e in entries:
        ut = e.get("upload_type")
        if not _lineage.replaces_whole_period(ut):
            passthrough.append(e)
            continue
        sent = e.get("sent_at")
        key = (ut, (e.get("name") or "").lower(), sent.strftime("%Y-%m") if sent else None)
        groups.setdefault(key, []).append(e)
    kept = []
    for (ut, _fname, month), members in groups.items():
        # month is None <=> every member of this group is undateable (the key is built from sent_at).
        if month is None or any(m.get("sent_at") is None for m in members) or len(members) == 1:
            kept.extend(members)      # unknown period, or nothing to collapse — leave exactly as it was
            continue
        members.sort(key=lambda m: m["sent_at"])
        winner = members[-1]
        for loser in members[:-1]:
            superseded.append({"message_id": loser.get("message_id"), "name": loser.get("name"),
                               "upload_type": ut, "superseded_by": winner.get("message_id")})
            loser["bytes"] = None     # release the payload the moment it is known to be redundant
        kept.append(winner)
    return passthrough + kept


def fetch_new_attachments(cfg, already, unrouted=None, superseded=None, problems=None):
    """Download every attachment matching a configured pattern that isn't already processed.
    `already` is a set of (message_id, filename). Returns [{message_id, name, size, upload_type, bytes}].

    `unrouted` (optional list): if provided, every DATA-file attachment (.xlsx/.xls/.csv) that matched NO
    pattern is appended as {message_id, name, from, subject, date}. This is the "the email HAS the data but
    the system didn't import it" signal — a report that was renamed at the source (e.g. b2b recreating a
    report as 'My Sales Transaction Details Legacy New') stops matching an old glob and would otherwise be
    dropped silently. The caller surfaces these as an alert + on the freshness banner instead.

    `problems` (optional list): if provided, every one-sentence reason a member of an ARCHIVE
    attachment could not be opened is appended — a password that is not stored, a password that was
    refused, a compression this server cannot read (§COMMCALC-102). The caller journals them, because
    the alternative is what this used to do: report an archive with nothing in it, every week.

    `superseded` (optional list): if provided, backlog collapse is ENABLED — see `_collapse_superseded`.
    Older copies of a whole-period-replacing report, which a newer copy in the same month would overwrite
    anyway, are removed from the result and appended here so the caller can journal them terminally instead
    of re-importing them on every sweep forever. Omit it and the function behaves exactly as before."""
    patterns = cfg.get("patterns") or []
    M = _connect(cfg)
    out = []
    batch_seen = set()   # (mid, fname) already collected THIS sweep — a message that exists in two scanned
                         # folders (e.g. INBOX + Spam) must not be ingested twice.
    unr_seen = set()
    try:
        for mid, msg in _iter_messages(M, cfg):
            _sent = _msg_sent_at(msg)
            atts = list(_attachments(msg, archive_password=cfg.get("archive_password"),
                                      problems=problems))
            # A REPORT PRINTED IN THE BODY IS A REPORT (§COMMCALC-07.13). Offered beside the files so
            # it rides the same rules, journal, ceiling and collapse — see `body_table_parts`.
            _body_names = set()
            for _bn, _bp in body_table_parts(msg):
                _body_names.add(_bn)
                atts.append((_bn, _bp))
            # b2bsoft attaches BOTH an .xlsx (the good one) and a same-named .csv that ingests 0 rows and
            # errors on every hourly email — pure noise. When a .csv has a same-stem .xlsx/.xls sibling in
            # the SAME message, skip the .csv (the .xlsx wins). A .csv with no Excel sibling still ingests.
            xlsx_stems = {os.path.splitext(f)[0].lower() for f, _ in atts if f.lower().endswith((".xlsx", ".xls"))}
            for fname, payload in atts:
                if fname.lower().endswith(".csv") and os.path.splitext(fname)[0].lower() in xlsx_stems:
                    continue
                ut = match_upload_type(fname, patterns)
                if not ut:
                    # A DATA-file attachment nothing matched — record it (deduped) so the caller can surface
                    # "a report arrived that no import rule matched" rather than let the feed go silently stale.
                    if (unrouted is not None and fname.lower().endswith((".xlsx", ".xls", ".csv"))
                            and (mid, fname) not in unr_seen):
                        unr_seen.add((mid, fname))
                        unrouted.append({"message_id": mid, "name": fname,
                                         "from": _decode(msg.get("From")), "subject": _decode(msg.get("Subject")),
                                         "date": _decode(msg.get("Date")),
                                         # WHERE IT ARRIVED, so "nothing matched" can say whether the
                                         # data was attached or printed in the mail (§COMMCALC-07.13).
                                         "in_body": fname in _body_names})
                    continue
                if (mid, fname) in already or (mid, fname) in batch_seen:
                    continue
                batch_seen.add((mid, fname))
                _size = len(payload or b"")
                # REFUSED BEFORE A READER IS HANDED THE BYTES (security pass 2026-12-03, §CORE-67).
                # Nobody needs an account to post an attachment here — only the mailbox address — and
                # the cost of a hostile PDF or archive lands in the API worker process, which serves
                # every tenant. The payload is DROPPED (`bytes: None`) and an `error` sentence from
                # `app/core/body_limit` is carried so the router journals a terminal reason instead
                # of re-attempting the same file on every sweep.
                _cap = _bounds.max_payload_bytes()
                if _cap and _size > _cap:
                    out.append({"message_id": mid, "name": fname, "size": _size,
                                "upload_type": ut, "bytes": None, "sent_at": _sent,
                                "error": _bounds.too_large_note("attachment", _size, _cap)})
                    continue
                out.append({"message_id": mid, "name": fname, "size": _size,
                            "upload_type": ut, "bytes": payload, "sent_at": _sent})
    finally:
        try:
            M.logout()
        except Exception:
            pass
    if superseded is not None:
        out = _collapse_superseded(out, superseded)
    return out


def _parse_msgid(raw_header_bytes):
    """Message-ID from a header-only fetch payload. Empty on any parse failure."""
    try:
        m = email.message_from_bytes(raw_header_bytes or b"")
        return (m.get("Message-ID") or m.get("Message-Id") or "").strip()
    except Exception:
        return ""


def cleanup_ingested(cfg, ok_mids):
    """Delete report emails whose data was ALREADY successfully ingested — their Message-ID is in `ok_mids`
    (the set of message-ids the sweep itself recorded as status ok + rows saved). So this NEVER deletes a
    non-report email, nor one that failed/hasn't ingested: only a redundant copy whose data already lives in
    the platform. Header-only fetch (Message-ID), WRITABLE select, expunge; scans the same folders the sweep
    reads (incl. Junk/Spam). Best-effort — returns {'deleted', 'scanned'}, never raises the sweep.

    This is the mailbox 'cleaner': it runs on the sweep's OWN authenticated connection (no separate login, no
    shared password), only when the mailbox's cleanup_mode is 'delete'."""
    ok_mids = {m for m in (ok_mids or set()) if m}
    if not ok_mids:
        return {"deleted": 0, "scanned": 0}
    M = _connect(cfg)
    deleted = scanned = 0
    try:
        for folder in _folder_candidates(cfg):
            try:
                typ, _sel = M.select(folder, readonly=False)   # WRITABLE — required to flag \Deleted
                if typ != "OK":
                    continue
            except Exception:
                continue
            try:
                typ, data = M.search(None, *_search_criteria(cfg))
            except Exception:
                continue
            if typ != "OK" or not data or not data[0]:
                continue
            exp = False
            for num in data[0].split():
                try:
                    typ, msgdata = M.fetch(num, "(BODY.PEEK[HEADER.FIELDS (MESSAGE-ID)])")
                except Exception:
                    continue
                if typ != "OK" or not msgdata or not msgdata[0]:
                    continue
                scanned += 1
                first = msgdata[0]
                raw = first[1] if isinstance(first, (tuple, list)) and len(first) > 1 else b""
                mid = _parse_msgid(raw)
                if mid and mid in ok_mids:
                    try:
                        M.store(num, "+FLAGS", "\\Deleted")
                        deleted += 1
                        exp = True
                    except Exception:
                        pass
            if exp:
                try:
                    M.expunge()
                except Exception:
                    pass
    finally:
        try:
            M.logout()
        except Exception:
            pass
    return {"deleted": deleted, "scanned": scanned}
