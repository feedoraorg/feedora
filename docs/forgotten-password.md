---
title: Forgotten password
weight: 5
---

# Forgotten password

Set a new password from the host, while Feedora runs:

```sh
docker exec -it feedora feedora reset-password
```

The command shows your username and asks for the new password twice. What you type stays hidden. Every device is then signed out.

After several wrong passwords, Feedora makes you wait up to 5 minutes before you can try again. A new password doesn't end this wait, but restarting Feedora does:

```sh
docker restart feedora
```
