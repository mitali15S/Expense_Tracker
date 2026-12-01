# Budgetly — Daily Wallet & Indian Stock Tracker

A fast, privacy-first personal budget tracker and Indian NSE/BSE stock portfolio app built with Python 3.12 (standard library only — zero third-party dependencies) and SQLite.

## Features

- **Daily Expense Tracker (`₹ INR`):** Log expenses with **Amount**, **Name**, **Date**, and **Notes**. Search, filter by date range, sort, edit, delete, and visualize daily spending on an interactive chart.
- **Real Wallet Carry-Forward:** Unused balance automatically carries forward across months, with an **Opening Balance** setting.
- **Monthly Pocket Money Auto-Credit:** Set your monthly ₹ amount and credit day (1–31); Budgetly automatically credits it once per month without duplicates.
- **Money Received (Outside Pocket Money):** Record who gave how much money, for what occasion, date, and notes.
- **Indian Shares Portfolio (NSE / BSE):** Track holdings separately from your wallet with **Symbol**, **Exchange (NSE/BSE)**, **Quantity**, **Buy Price**, **Buy Date**, and **Notes**. Fetches live market prices in `₹ INR` with P&L and day change.
- **Dark / Light Theme & Export:** Toggle themes anytime and export your data as **CSV** or **JSON**.

## Quick Start

```bash
python run.py
```

Then open `http://127.0.0.1:8765` in your browser (opens automatically by default).

### Add App Icon to Windows Desktop

1. Double-click **`Add to Desktop.bat`** (or click **"Add Icon to Desktop"** in the Budgetly sidebar).
2. A **Budgetly** shortcut with its custom app icon (`assets/budgetly.ico`) is added to your Windows Desktop.
3. Double-clicking it launches Budgetly cleanly in a standalone app window with no console window (`launch_desktop.pyw`).

## Your Data & GitHub Privacy

All personal data is stored locally in `data/budgetly.db`.  
The `.gitignore` file excludes `data/`, `exports/`, `*.db`, and `.venv/` so **your financial data is never uploaded to GitHub** when you push this repository.
