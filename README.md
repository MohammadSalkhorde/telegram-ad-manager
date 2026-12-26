<div align="center">

<img src="./banner.svg" alt="Telegram Ad Manager" width="100%">

![Python 3.12+](https://img.shields.io/badge/Python%203.12%2B-1e293b?style=for-the-badge) ![Aiogram](https://img.shields.io/badge/Aiogram-1e293b?style=for-the-badge) ![Gemini API](https://img.shields.io/badge/Gemini%20API-1e293b?style=for-the-badge) ![SQLAlchemy](https://img.shields.io/badge/SQLAlchemy-1e293b?style=for-the-badge) ![Alembic](https://img.shields.io/badge/Alembic-1e293b?style=for-the-badge) ![pytest](https://img.shields.io/badge/pytest-1e293b?style=for-the-badge)

</div>

**English** | [Persian](./README.fa.md)

## Overview

A Telegram bot that builds multi-message advertisements once and publishes them to many channels, now or on a schedule. It also keeps a reviewed language memory that teaches the AI the Achomi (Bastaki) dialect. The bot interface is in Persian.

## Features

- Registers channels automatically when the bot becomes an admin
- Ads with text, photo, video, audio, files, GIFs and albums
- AI rewriting with Gemini, keeping the original text untouched
- Immediate or scheduled publishing with Jalali or Gregorian dates
- Resumes after a restart without resending confirmed messages
- Owner and admin roles, delivery reports, automated tests

## Quick start

```bash
git clone https://github.com/MohammadSalkhorde/telegram-ad-manager.git
cd telegram-ad-manager
python -m venv .venv
source .venv/bin/activate    # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python -m scripts.generate_key   # value for MASTER_KEY
python main.py
python -m pytest                  # tests
```

## Configuration

Create a `.env` file (see `.env.example`):

| Variable | Purpose |
| --- | --- |
| `BOT_TOKEN` | Token from @BotFather |
| `OWNER_IDS` | Your numeric Telegram ID |
| `MASTER_KEY` | Output of the key generator |

## Documentation

- [Full documentation](./DOCUMENTATION.md) (Persian)
- [Architecture](./docs/ARCHITECTURE.md)
- [Database design](./docs/DATABASE_DESIGN.md)
- [Implementation status](./docs/IMPLEMENTATION_STATUS.md)

**Status:** version 0.1.0. Tests run against fake Telegram and Gemini clients; Linux deployment has not been tested yet.

---

<div align="center">

Built by [**Mohammad Salkhorde**](https://github.com/MohammadSalkhorde), Python Backend Developer

[LinkedIn](https://www.linkedin.com/in/mohammad-salkhorde/) | [Email](mailto:m.salkhorde444@gmail.com)

</div>
