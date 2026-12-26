### Fixed

- A `TZ` that browsers don't know, such as `localtime`, is refused at startup with the reason, instead of leaving pages blank.
- A `FEEDORA_PUBLIC_URL` whose host has accents or another script works as written. Every change was refused unless it was given as `xn--…`.
