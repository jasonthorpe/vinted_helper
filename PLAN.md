# Receipt Automation Agent - Implementation Plan

## Overview

A Python agent running locally that:
1. Polls a dedicated email inbox for forwarded expense/receipt emails
2. Uses Claude to parse and classify the email (identify vendor, amount, date, etc.)
3. Uses Playwright + Claude tool-use to log into vendor portals and download PDF/image receipts
4. Uploads the receipt to Zoho Books and attaches it to the matching expense record
5. Prompts the user for credentials when encountering a new vendor, then stores them securely

---

## Architecture

```
┌─────────────────────────────────────────────────────────────────┐
│                        Local Machine                            │
│                                                                 │
│  ┌──────────────┐    ┌──────────────┐    ┌──────────────────┐   │
│  │  Email Poller │───▶│ Claude Agent │───▶│ Playwright       │   │
│  │  (IMAP/Graph) │    │ (Classifier  │    │ Browser Sessions │   │
│  └──────────────┘    │  + Planner)  │    └───────┬──────────┘   │
│                      └──────┬───────┘            │              │
│                             │                    │              │
│                      ┌──────▼───────┐    ┌───────▼──────────┐   │
│                      │ Zoho Books   │    │ Receipt Store    │   │
│                      │ API Client   │    │ (local downloads)│   │
│                      └──────────────┘    └──────────────────┘   │
│                                                                 │
│  ┌──────────────────────────────────────────────────────────┐   │
│  │  Credential Vault (keyring / encrypted local store)      │   │
│  └──────────────────────────────────────────────────────────┘   │
│                                                                 │
│  ┌──────────────────────────────────────────────────────────┐   │
│  │  SQLite DB (processed emails, vendor configs, audit log) │   │
│  └──────────────────────────────────────────────────────────┘   │
└─────────────────────────────────────────────────────────────────┘
```

---

## Component Breakdown

### 1. Email Inbox & Poller

**Decision: Gmail vs Office 365**

| Feature | Gmail (IMAP + App Password) | Office 365 (Microsoft Graph API) |
|---|---|---|
| Setup complexity | Low - app password + IMAP | Medium - Azure AD app registration |
| Auth | App-specific password | OAuth 2.0 (more robust) |
| Rate limits | Generous for personal use | 10,000 req/10 min |
| Attachments | Via IMAP FETCH | Via Graph REST API |
| Push notifications | IMAP IDLE | Webhooks / delta queries |

**Recommendation: Gmail with IMAP** - simpler setup, good enough for a personal forwarding inbox. Can always switch later since the poller is abstracted behind an interface.

**Implementation:**
- `email_poller/base.py` - Abstract `EmailPoller` interface
- `email_poller/gmail.py` - Gmail IMAP implementation
- `email_poller/office365.py` - Office 365 Graph API implementation (future)
- Poll interval: configurable, default 60 seconds
- Mark emails as read after processing
- Store `Message-ID` in SQLite to avoid reprocessing

### 2. Email Parser & Classifier (Claude)

Uses Claude API to extract structured data from email content.

**Input:** Raw email (subject, body text, HTML body, attachment list)

**Output (structured):**
```python
@dataclass
class ParsedReceipt:
    vendor: str            # e.g. "Uber", "Trainline", "Cursor", "Anthropic"
    vendor_key: str        # normalised slug e.g. "uber", "trainline"
    amount: Decimal
    currency: str          # ISO 4217
    date: date
    description: str       # human-readable summary
    order_id: str | None   # order/trip/invoice reference
    has_pdf_attachment: bool
    receipt_url: str | None  # direct link to receipt if present in email
    confidence: float      # 0-1 how confident the parse is
```

**Implementation:**
- `agent/email_parser.py` - Claude-based email parsing
- Uses structured output / tool-use to guarantee schema
- If a PDF receipt is already attached to the email, skip browser automation entirely
- If email contains a direct "View Receipt" URL, try that first before full login flow

### 3. Vendor Receipt Downloaders (Playwright + Claude)

This is the most complex component. Two approaches per vendor:

#### Approach A: Vendor-Specific Scrapers (preferred where stable)
Hand-coded Playwright scripts for known vendors with stable UIs:
- `vendors/uber.py` - Login to Uber, navigate to trip receipts, download PDF
- `vendors/trainline.py` - Login to Trainline, find booking, download receipt
- `vendors/anthropic.py` - Login to Anthropic console, download invoice
- `vendors/cursor.py` - Login to Cursor billing, download invoice

Each vendor module implements:
```python
class VendorDownloader(Protocol):
    vendor_key: str
    async def download_receipt(
        self,
        browser: BrowserContext,
        credentials: dict,
        parsed: ParsedReceipt,
    ) -> Path:
        """Download receipt, return path to local file."""
        ...
```

#### Approach B: Claude Computer-Use / Agent Fallback
For unknown or rare vendors, use Claude with Playwright as a tool:
- Agent gets a screenshot of the page
- Claude decides what to click/type next
- Iterates until receipt is downloaded

**Implementation:**
- `vendors/base.py` - Protocol + registry
- `vendors/registry.py` - Maps `vendor_key` -> downloader class
- `vendors/generic_agent.py` - Claude-powered generic browser agent
- `vendors/<vendor>.py` - Vendor-specific implementations

**Browser session management:**
- Persistent browser contexts (cookies survive between runs)
- Stored in `~/.receipt_agent/browser_profiles/<vendor>/`
- Reduces re-authentication frequency

### 4. Credential Management

**When a new vendor is encountered:**
1. Agent sends a desktop notification / terminal prompt: "New vendor detected: X. Please provide credentials."
2. User enters credentials via a simple local web UI or terminal prompt
3. Credentials are stored securely

**Storage options (in preference order):**
1. **System keyring** (`keyring` library) - uses OS credential store (macOS Keychain, Windows Credential Vault, Linux Secret Service)
2. **Encrypted local file** - fallback using `cryptography.fernet` with a master password

**Implementation:**
- `credentials/manager.py` - Credential CRUD operations
- `credentials/prompt.py` - User prompting (terminal + optional simple Flask UI)
- Credentials stored as `{vendor_key: {username: ..., password: ..., totp_secret: ...}}`
- Support TOTP 2FA where needed (user provides TOTP secret, agent generates codes)

### 5. Zoho Books Integration

Zoho Books has a REST API. Flow:
1. Search for matching expense by date + amount + vendor
2. If found: attach receipt file, add note with description
3. If not found: create expense record, then attach receipt

**Implementation:**
- `zoho/client.py` - Zoho Books API wrapper (OAuth 2.0)
- `zoho/expense_matcher.py` - Logic to find/create matching expenses
- Zoho OAuth tokens stored via the credential manager
- Uses Zoho's file upload API for receipt attachment

### 6. Local Database (SQLite)

Tracks processing state and provides auditability.

**Tables:**
- `processed_emails` - message_id, vendor, amount, date, status, processed_at
- `vendor_configs` - vendor_key, downloader_type, notes
- `download_log` - receipt files downloaded, paths, zoho_expense_id
- `error_log` - failed processing attempts with error details

**Implementation:**
- `db/models.py` - SQLAlchemy models (or plain sqlite3)
- `db/migrations.py` - Schema setup/migration

### 7. Orchestrator / Main Loop

Ties everything together:

```
loop:
    emails = poller.fetch_new_emails()
    for email in emails:
        parsed = email_parser.parse(email)

        if parsed.has_pdf_attachment:
            receipt_path = save_attachment(email)
        elif parsed.receipt_url:
            receipt_path = download_from_url(parsed.receipt_url)
        else:
            creds = credential_manager.get(parsed.vendor_key)
            if not creds:
                creds = credential_manager.prompt_user(parsed.vendor_key)
            downloader = vendor_registry.get(parsed.vendor_key)
            receipt_path = await downloader.download_receipt(browser, creds, parsed)

        zoho.attach_receipt(parsed, receipt_path)
        db.mark_processed(email.message_id)

    sleep(poll_interval)
```

**Implementation:**
- `main.py` - Entry point, CLI with click/typer
- `agent/orchestrator.py` - Main processing loop

---

## Project Structure

```
vinted_helper/
├── main.py                     # CLI entry point
├── config.py                   # Configuration (env vars, .env file)
├── requirements.txt
├── .env.example
│
├── email_poller/
│   ├── __init__.py
│   ├── base.py                 # Abstract interface
│   └── gmail.py                # Gmail IMAP implementation
│
├── agent/
│   ├── __init__.py
│   ├── orchestrator.py         # Main processing loop
│   ├── email_parser.py         # Claude-based email parsing
│   └── browser_agent.py        # Claude-powered generic browser agent
│
├── vendors/
│   ├── __init__.py
│   ├── base.py                 # Protocol + registry
│   ├── registry.py             # Vendor key -> downloader mapping
│   ├── uber.py
│   ├── trainline.py
│   ├── anthropic_billing.py
│   └── cursor.py
│
├── credentials/
│   ├── __init__.py
│   ├── manager.py              # Credential CRUD
│   └── prompt.py               # User prompting
│
├── zoho/
│   ├── __init__.py
│   ├── client.py               # Zoho Books API client
│   └── expense_matcher.py      # Find/create expenses
│
├── db/
│   ├── __init__.py
│   └── models.py               # SQLite schema + queries
│
├── tests/
│   ├── test_email_parser.py
│   ├── test_vendors.py
│   └── test_zoho.py
│
└── data/                       # gitignored
    ├── receipts/               # Downloaded receipt files
    └── receipt_agent.db        # SQLite database
```

---

## Implementation Phases

### Phase 1: Foundation (Email + Parsing)
1. Project scaffolding (config, DB, CLI)
2. Gmail IMAP poller
3. Claude email parser with structured output
4. SQLite tracking of processed emails
5. **Deliverable:** Forward an email, see it parsed and logged

### Phase 2: Zoho Books Integration
1. Zoho OAuth 2.0 setup
2. Expense search/match logic
3. Receipt attachment upload
4. **Deliverable:** Parse email with attached PDF -> create/update Zoho expense

### Phase 3: Vendor Downloaders (Core)
1. Credential manager (keyring-based)
2. Playwright browser session management
3. Uber receipt downloader
4. Trainline receipt downloader
5. **Deliverable:** Forward Uber/Trainline email -> receipt auto-downloaded and uploaded to Zoho

### Phase 4: More Vendors + Generic Agent
1. Anthropic billing downloader
2. Cursor billing downloader
3. Claude-powered generic browser agent for unknown vendors
4. **Deliverable:** Any vendor email triggers either specific or generic download

### Phase 5: Polish & Reliability
1. Error handling, retries, and notifications
2. Desktop notifications for user prompts
3. Systemd/launchd service for auto-start
4. Logging and monitoring dashboard (optional)

---

## Key Dependencies

```
anthropic          # Claude API client
playwright         # Browser automation
keyring            # Secure credential storage
python-dotenv      # Environment config
sqlalchemy         # Database ORM (or sqlite3 directly)
httpx              # HTTP client for Zoho API
typer              # CLI framework
rich               # Terminal UI for prompts/progress
pyotp              # TOTP 2FA code generation
```

---

## Security Considerations

- **Credentials never in plaintext on disk** - system keyring or encrypted store
- **TOTP secrets** stored alongside credentials in the vault
- **OAuth tokens** (Zoho, Gmail) stored in keyring, auto-refreshed
- **Browser profiles** stored locally, contain session cookies - folder permissions restricted
- **`.env` file** for non-secret config (poll interval, Zoho org ID, etc.)
- **No credentials in git** - `.gitignore` covers `data/`, `.env`, browser profiles
- **Audit log** in SQLite for traceability

---

## Open Questions / Decisions Needed

1. **Gmail vs Office 365?** - Plan assumes Gmail, easy to switch
2. **Zoho Books authentication method?** - Self-client (server-to-server) vs user OAuth flow?
3. **Notification method for credential prompts?** - Terminal only? Desktop notification? Telegram/Slack bot?
4. **How to handle 2FA challenges during browser automation?** - TOTP auto-generation if secret provided, otherwise pause and prompt user?
5. **Should the agent run as a daemon or on-demand?** - Plan assumes daemon with polling loop, but could also be cron-triggered
