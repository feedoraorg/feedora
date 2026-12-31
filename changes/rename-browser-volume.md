### Changed

- The signed-in browser's volume in `compose.yaml` is now `browser_data` (it was `browser-data`), so Portainer and Compose show it as `feedora_browser_data`. If you copy the new lines over an existing install, the browser starts with an empty volume and you sign in to your sites again; keeping your current file changes nothing.
