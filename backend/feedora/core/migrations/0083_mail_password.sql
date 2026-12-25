-- A mail folder's password, encrypted with the instance secret as a provider's
-- key is, apart from the address in `url` (architecture §7.2, Mail folders).
-- SQL can't encrypt: the server moves the ones still in an address at its next
-- start (sources/mail.py).
ALTER TABLE sources ADD COLUMN password_enc BLOB;
