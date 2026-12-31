---
title: Email newsletters
weight: 9
---

# Email newsletters

Feedora reads newsletters from a folder of a mailbox you already have. They arrive in the same lists as everything else, and you give out no new address.

## Add a mail folder

1. Subscribe to the newsletters with your usual address.
2. At your mail provider, make a filter or a rule that files them in a folder.
3. Create an **app password** there. Most providers offer one, such as Gmail, iCloud, Fastmail and Yahoo. You can revoke it on its own, so don't use your account's password.
4. In Feedora, add the folder as a source:

   ```
   imaps://you%40example.com:app-password@imap.example.com/Newsletters
   ```

Write `@` in the user name as `%40`, and any `/`, `:` or `%` in the password the same way. Without a folder, Feedora reads the inbox.

## What Feedora does with your mail

- It only reads. It never marks, moves, deletes or sends mail.
- It stores the password encrypted, and hides it everywhere it shows the address.
- When you add a folder, it imports the 20 newest emails. After that, it imports every new email.
- It removes the tracking pixels it recognizes. The other pictures load from the sender's servers when you read the email, never before. This can tell the sender that you opened it.
- If you publish a list as a feed, its emails are in it, with their subject, sender and the short version of their summary. Your mailbox's address is not.

## Limits

- An email over 5 MB is skipped.
- An email has no Open original or Share, since it has no page on the web.
- Providers that allow only their own sign-in screen (OAuth), such as Outlook.com, can't be read.
- A mail server on your local network can't be read.
- The OPML export leaves mail folders out.
