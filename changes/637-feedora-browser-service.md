### Changed

- The optional browser's service is named `feedora-browser` in `compose.yaml`, so that it can't clash with another service named `browser`, and Feedora looks for it at `http://feedora-browser:4444`. Update both images together: the 0.8 browser refuses the new name. If you copied the block with its `container_name: feedora-browser` line, your file needs no change. Without that line, rename the service, or set `FEEDORA_BROWSER_URL` to `http://browser:4444`.
