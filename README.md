# TerraFetch

**Complete TeraBox + TeraShare Downloader Telegram Bot**

Download files from TeraBox and TeraShare directly into Telegram via a subscription or verification key system, with a full admin dashboard built inside Telegram.

---

## Features

| Feature | Details |
|---|---|
| Supported providers | TeraBox, TeraShare |
| Subscription plans | Daily ₹9 / Monthly ₹90 (configurable) |
| Payments | Razorpay (auto-verified) + Manual UPI (admin approval) |
| Verification keys | Bulk generation, expiry control, usage limits, CSV/TXT export |
| Admin dashboard | Fully inside Telegram – no website required |
| File upload | Video, audio, photo, document via correct Telegram methods |
| Database | SQLite (default) or PostgreSQL |
| Security | SSRF protection, hashed keys, signature verification, admin role checks |

---

## Quick Start – Windows

### 1. Install Python 3.12+

Download from https://python.org. During installation, tick **"Add Python to PATH"**.

Verify:
```
python --version
```

### 2. Create a Telegram bot

1. Open Telegram and start a chat with [@BotFather](https://t.me/BotFather).
2. Send `/newbot` and follow the prompts.
3. Copy the **Bot Token** you receive.

### 3. Find your Telegram user ID

Start a chat with [@userinfobot](https://t.me/userinfobot). It replies with your numeric ID.

### 4. Configure environment

```
cd TerraFetch
copy .env.example .env
notepad .env
```

Fill in at minimum:

```
BOT_TOKEN=your_bot_token_here
OWNER_TELEGRAM_IDS=your_numeric_telegram_id
```

### 5. Create virtual environment and install dependencies

```
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
```

### 6. Create required directories

```
mkdir temp_downloads
mkdir logs
```

### 7. Start the bot

```
python run.py
```

The bot starts in long-polling mode (no server or domain needed). Open Telegram and send `/start` to your bot.

---

## Quick Start – Ubuntu / VPS

### 1. Install Python and dependencies

```bash
sudo apt update && sudo apt install -y python3.12 python3.12-venv python3-pip git
```

### 2. Clone / upload the project

```bash
# If uploading manually via SFTP, skip this step
git clone https://github.com/yourrepo/TerraFetch.git
cd TerraFetch
```

### 3. Configure environment

```bash
cp .env.example .env
nano .env
```

### 4. Install dependencies

```bash
python3.12 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

### 5. Create directories and start

```bash
mkdir -p temp_downloads logs
python run.py
```

### 6. Run as a background service (systemd)

Create `/etc/systemd/system/terrafetch.service`:

```ini
[Unit]
Description=TerraFetch Telegram Bot
After=network.target

[Service]
Type=simple
User=ubuntu
WorkingDirectory=/home/ubuntu/TerraFetch
ExecStart=/home/ubuntu/TerraFetch/venv/bin/python run.py
Restart=always
RestartSec=10

[Install]
WantedBy=multi-user.target
```

Enable and start:

```bash
sudo systemctl daemon-reload
sudo systemctl enable terrafetch
sudo systemctl start terrafetch
sudo systemctl status terrafetch
```

---

## Docker Deployment

```bash
cp .env.example .env
# Edit .env with your credentials
nano .env

docker compose up -d
docker compose logs -f
```

---

## Razorpay Setup

1. Create an account at [razorpay.com](https://razorpay.com).
2. Go to Settings → API Keys → Generate Key.
3. Copy Key ID and Key Secret into `.env`.
4. For webhooks (production): Dashboard → Webhooks → add your URL `https://yourdomain.com/razorpay_webhook`, secret into `RAZORPAY_WEBHOOK_SECRET`.
5. Set `WEBHOOK_URL=https://yourdomain.com` in `.env`.

If Razorpay is not configured, the bot shows an error instead of pretending payment succeeded.

---

## Manual UPI Setup

1. Set `UPI_ID=yourname@upi` in `.env`.
2. Optionally set `UPI_QR_PATH=/path/to/qr.png`.
3. Users submit their UTR number. Admin approves or rejects from the Telegram admin panel.

**Subscriptions are never activated from screenshots** – only from UTR approval by an authorised admin.

---

## Admin Panel

Send `/admin` to your bot from your owner Telegram account.

You have access to:
- **Dashboard** – live stats
- **Generate Keys** – bulk key generation with custom duration, usage, and expiry
- **Manage Keys** – filter, enable, disable, delete
- **Manage Users** – search, extend, ban, unban
- **Subscription Management** – edit plans, prices, durations
- **Payment Management** – approve/reject manual UPI payments
- **Download Stats / History** – per-file download records
- **Manage Admins** – add/remove admins (owner only)
- **Bot Settings** – renewal mode, maintenance mode
- **Activity Logs** – full audit trail

---

## Verification Key Format

```
TF-8KX2-PQ9M-7WLA
```

Keys are generated with cryptographically secure randomness (`secrets` module). Only the **SHA-256 hash** is stored in the database. The plaintext is shown once at generation and exported to TXT/CSV.

Each key has:
- **Access duration** – how long the user gets after redeeming
- **Redeem-by window** – last date the key can be redeemed
- **Max uses** – how many different users can redeem it

---

## Running Tests

```bash
# Activate your virtual environment first
pip install pytest pytest-asyncio

# Run all tests
pytest tests/ -v

# Run specific test file
pytest tests/test_keys.py -v
pytest tests/test_security.py -v
```

---

## Provider Integration Notes

**TeraBox**: Uses publicly accessible share page HTTP API (`/api/shorturlinfo` and `/api/download`). Works only with public, non-password-protected `/s/` share links. If TeraBox changes their API structure, `ProviderError` is raised with a clear message.

**TeraShare**: Parses the share page HTML to extract the download link. Works only with public links. This provider has known limitations and may not work for all link types if TeraShare changes their page structure.

**Neither provider bypasses passwords, authentication, CAPTCHA, or any access controls.**

---

## Security Notes

- Admin access is checked on **every callback and command** via Telegram user ID, not via hidden buttons.
- Download URLs are validated for SSRF (private IPs, cloud metadata endpoints blocked).
- Verification key hashes (SHA-256) are stored; plaintext is never saved to the DB.
- Payment signatures (Razorpay HMAC-SHA256) are verified before any subscription activation.
- Subscriptions are only activated after verified payment webhook or explicit admin approval.
- Temporary files are isolated to `temp_downloads/` and deleted after upload.

---

## File Structure

```
TerraFetch/
├── run.py                     # Entry point
├── config.py                  # All configuration
├── requirements.txt
├── .env.example
├── Dockerfile
├── docker-compose.yml
├── bot/
│   ├── main.py                # Dispatcher setup
│   ├── handlers/
│   │   ├── start_handler.py   # /start, /account, /help, /id, /history
│   │   ├── payment_handler.py # Razorpay + UPI payment flow
│   │   ├── redeem_handler.py  # /redeem – key redemption
│   │   ├── download_handler.py# URL detection and routing
│   │   └── admin_notification.py
│   ├── keyboards/
│   │   └── user_keyboards.py
│   ├── middlewares/
│   │   └── auth_middleware.py # User registration + ban check
│   └── filters/
│       └── admin_filter.py
├── admin/
│   ├── telegram_admin.py      # Full admin dashboard
│   ├── keyboards.py           # Admin keyboards
│   └── permissions.py        # require_admin / require_owner
├── providers/
│   ├── base.py                # ProviderBase ABC
│   ├── terabox.py             # TeraBox adapter
│   └── terashare.py           # TeraShare adapter
├── services/
│   ├── user_service.py
│   ├── subscription_service.py
│   ├── key_service.py
│   ├── payment_service.py
│   ├── admin_service.py
│   ├── download_service.py
│   ├── upload_service.py      # Full download+upload pipeline
│   └── cleanup_service.py
├── database/
│   ├── models.py              # All SQLAlchemy ORM models
│   └── database.py            # Engine, session, init, seed
├── payments/
│   ├── base.py
│   ├── razorpay.py            # Webhook handler
│   └── upi_manual.py
├── utils/
│   ├── logger.py
│   ├── security.py            # SSRF, key hashing, signatures
│   └── validators.py          # URL, key, UTR validation
└── tests/
    ├── test_keys.py
    ├── test_subscriptions.py
    ├── test_security.py
    └── test_payments.py
```

---

## Troubleshooting

| Problem | Solution |
|---|---|
| `Required environment variable 'BOT_TOKEN' is not set` | Copy `.env.example` to `.env` and fill it in |
| `Razorpay is not configured` | Set `RAZORPAY_KEY_ID` and `RAZORPAY_KEY_SECRET` in `.env` |
| Bot doesn't respond | Check `logs/terrafetch.log` for errors |
| `Access denied` on /admin | Confirm your Telegram ID is in `OWNER_TELEGRAM_IDS` in `.env` |
| Download fails | Check the link is a public (non-password) share link |
| File too large | Telegram bots are limited to 50 MB without a local Bot API server |

---

*TerraFetch v1.0.0*
