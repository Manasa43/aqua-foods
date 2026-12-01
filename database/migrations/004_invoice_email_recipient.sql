-- Migration 004: Add email recipient column on invoices to track QuickBooks invoice delivery target

ALTER TABLE invoices
    ADD COLUMN IF NOT EXISTS qbo_email_recipient TEXT;

