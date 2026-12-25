### Security

- A mail folder's password is stored encrypted, as AI provider keys are. Until now, the database and its copies held it readable. Copies made before still do, the one this upgrade makes in `/data/backups/` included: to make them useless, revoke the app password at your mail provider and enter a new one with the source's Edit URL.
