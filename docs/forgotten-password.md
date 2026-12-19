---
title: Forgotten password
weight: 5
---

# Forgotten password

Set a new password from the host, while Feedora runs:

```sh
docker exec -it feedora feedora reset-password
```

It shows the username, asks for the new password twice without showing it, and signs out every device. If too many failed sign-ins made Feedora wait, the wait still applies; it lasts at most 5 minutes, and a restart ends it.
