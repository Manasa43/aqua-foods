-- Migration 006: Completely remove the packers module
-- Permanently drops the packers table and removes packer_id from orders

DROP TABLE IF EXISTS packers CASCADE;
ALTER TABLE orders DROP COLUMN IF EXISTS packer_id;
