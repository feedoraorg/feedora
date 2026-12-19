---
title: Email newsletters
weight: 9
---

# Email newsletters

Subscribe to newsletters with a mailbox you already have, have your mail provider file them in a folder (a filter or rule there), and add that folder as a source:

```
imaps://you%40example.com:app-password@imap.example.com/Newsletters
```

- Use an **app password**, which your provider lets you create and revoke on its own (Gmail, iCloud, Fastmail, Yahoo and most others offer one), rather than your account's password. Encode `@` in the user name as `%40`, and any `/`, `:` or `%` in the password the same way. With no folder, the inbox is read.
- Feedora only reads: it never marks, moves or deletes mail, and never sends any. The address's password is hidden everywhere Feedora shows it.
- The first fetch takes the folder's 20 newest emails, later fetches the new ones (50 at a time). Each email is an article with its own text, so it has no Open original or Share; its tracking pixels are removed, but its other pictures load from the sender's servers when you read it. An email over 5 MB is skipped.
- Providers that only allow their own sign-in screen (OAuth), such as Outlook.com, can't be read, nor can a mail server on your local network. OPML export leaves mail folders out.
