# Changelog

All notable changes to Feedora are listed here. Versions follow [Semantic Versioning](https://semver.org/). Changes not released yet have a note each in [`changes/`](changes/), until their release gathers them here.

## Unreleased

## 1.0.2 - 2027-01-02

### Changed

- On the computer that runs Feedora, the app keeps working when that computer has no internet connection.
- The link to the source code in System › About is now named **GitHub**.
- The demo's banner says that the demo is read-only and that some features are turned off on purpose.

### Fixed

- The text of a digest with several themes shows as it is written, instead of only near the end.
- A summary, translation or chat answer that was finished when the connection dropped now shows, instead of an error whose Retry made the AI provider write, and charge, it again.
- When the connection drops for a single action, such as a setting or a highlight, Feedora now says that the change may not have been made and shows what is really saved, instead of saying nothing.
- Emptying a highlight's note after a save that seemed to fail now really removes it.
- A highlight's note whose box was closed while it was being saved is no longer lost if the save fails: the box opens again with the text.
- Mark all as read no longer says it failed when it worked and only the end of the answer was lost.
- When the connection hangs while a page opens, as on a phone that changes network, "Can't reach Feedora" now shows after 30 seconds and the page recovers by itself, instead of staying without counts for minutes.
- After a phone changes network, one request left hanging no longer holds back the changes made after it.
- Without a connection, a search no longer shows the previous search's results under the new words, and opening an article shows the connection banner instead of a blank page.
- The connection banner goes away sooner once the device is online again.
- When the connection drops just after **Write digest**, the dialog closes once Feedora answers again, and the digest being written shows.
- On a phone, when you select text further down an article, messages and the audio player show above the **Highlight** and **Note** buttons. Before, a message covered the buttons, and the buttons hid half of the player.
- When an article's highlights can't load, Feedora says so and offers to reload.
- While audio is made for a digest, Feedora asks about it less often when the connection fails, and not at all while its tab is hidden.

## 1.0.1 - 2027-01-01

### Added

- An open image has **Zoom in** and **Zoom out** buttons. Once it is zoomed, the arrow keys move it, and a click or a tap centers it there.
- A list's ⋯ menu has **Undo mark as read** after Mark all as read, which stays once the message with Undo is gone: until the next marking or a reload.
- The licenses of the libraries, fonts and icons in Feedora's interface, at `/licenses.txt` of your installation.

### Changed

- The Compose file opens port 7755 to other machines (it was `127.0.0.1:7755`, this machine only), so a reverse proxy on another machine works without changing it. On a server reachable from the internet, [close the port](https://feedora.org/docs/reverse-proxy/#close-the-port-on-a-public-server). If you keep your current file, nothing changes.
- The signed-in browser's volume in `compose.yaml` is now `browser_data` (it was `browser-data`), so Portainer and Compose show it as `feedora_browser_data`. If you copy the new lines over an existing install, the browser starts with an empty volume and you sign in to your sites again; keeping your current file changes nothing.
- The oldest browsers Feedora supports are now Chrome and Edge 129, Firefox 133 and Safari 18.4: in older ones, the bar under an article on a phone and the tools beside selected text were off the screen.
- Summaries and digests cost a little less: the AI provider receives each article's text without the addresses of its links and pictures, about 10% fewer tokens. A newsletter's unsubscribe link no longer goes to it either.
- Importing an OPML file keeps the names you gave your feeds in your other reader. The [data guide](https://feedora.org/docs/data-and-backups/#move-from-another-reader) says how to move from one, and what an export to another app leaves behind.
- The search dates say **Past 7 days**, **Past 30 days** and **Past 12 months**, as they filter, in every language. Before, they said week, month and year.
- When a site says "too many requests" and for how long, all your sources on it wait, not only the one that was asked.
- arXiv's feeds and pages are asked one at a time, three seconds apart, as arXiv asks.
- A mail folder whose password is refused says so within hours, with **Edit URL** beside it. It took three days.
- **Supported sites** and its guide are shorter: sites read on a best-effort basis share one entry, Other sites, which says what they may need.
- **Prefer this browser's translator** says when a translation can still cost: the Text generation model translates what the browser can't.
- The logs no longer show the values in a web address, such as `?code=…`, so they are safer to paste in a bug report. Before, only those with a telling name, such as `token`, were hidden.
- Settings and the guides say exactly what happens to a password typed in the signed-in browser: it passes through Feedora to the browser, and is never stored.
- The guides say when a proxy needs `NO_PROXY` for an AI server on your network.

### Fixed

- A Dailymotion video opens on Dailymotion in a new tab. Its player no longer works on self-hosted sites, so **Play** showed an empty frame.
- A podcast episode shows its player once. The text no longer repeats the card for the same audio file.
- Translating an article that declares no language, when the browser finds it is already in the language asked for, asks first. Before, it went to the AI model, at its price.
- Search finds Japanese and Korean words, and accented ones, stored with their marks apart, and no longer mixes up Hindi, Bengali or Tamil words that differ by a vowel sign. Arabic and Hebrew words are found with or without their vowels. The articles concerned are indexed again once, at the first start.
- Two categories or topics whose names differ by a mark that makes another word, such as カキ and カギ, stay two.
- A title filter finds a word with an accent however the feed stores it.
- A private feed keeps its password when its site moves to https. Before, it stopped at the next fetch.
- A feed that moved to a new address for good is no longer added a second time from its old one.
- An OPML file in an older encoding, such as ISO-8859-1, keeps its accents. Before, they were lost, in folder names and in addresses.
- A page that another reader read with its own rules is listed as not added. Before, Feedora could add the site's general feed in its place.
- Feeds that an OPML file marks as commented out are left out.
- Going from one article to the next asks the server for the article alone, not again for the sources, topics, categories, saved searches and settings the app already has.
- Pinching the list zooms the page and never marks an article read or stars it; on a zoomed page a finger moves the page instead of swiping an article.
- On a phone held on its side, the bars, the sidebar, dialogs and messages stay clear of the camera's cutout.
- In Arabic, a swiped article shows the action's icon, and the sidebar and the panels slide in from the side they open on.
- The Article and Discussion tabs fit the narrowest phones in every language.
- **Last new article** counts calendar days in your time zone: an article of yesterday evening no longer shows as today's.
- Counts in sentences follow the format chosen in **Settings › Appearance & language**, as dates and prices do, such as 12 000 or 12.000.
- Names sort by the interface's language, and filters find a name whatever its capitals and accents, such as İstanbul typed with a plain i.
- Firefox: after about 50 views opened in one tab, choosing one opened long before opens it. Before, it did nothing, and every later click waited until Back was pressed.
- Where the browser blocks storage or has no room left in it, Unread | All, the order, hiding the sidebar and Focus work again, until the page is reloaded.
- Safari: a field reached with Tab no longer stays hidden behind a dialog's buttons.
- Safari: the chat keeps its newest message in view when a phone's keyboard closes.
- Safari: a double-click on a paragraph no longer makes Listen jump to it.
- On a very short screen, an address refused in Add source shows whole above its message.
- Listen stops where the device's voice no longer reads, and says so, instead of running through the whole article in silence.
- **Listen** reads Chinese, Japanese and Korean in shorter parts, as it does other languages: some voices stop after about 15 seconds.
- Play says when the browser refuses to start the audio.
- Share copies the link when the device's share sheet can't open.
- Copying that fails over https no longer blames a missing https.
- On Automatic, AI answers no longer switch to English after a start on which the interface's own language couldn't load.
- An answer in an article's chat keeps the language it was written in, for the font and screen readers, when the AI output language changes later.
- New articles from feeds and pages in Traditional Chinese show in the Traditional font. Before, their language was kept as Chinese alone, shown in the Simplified one.
- What a digest left out says it is about stories, and its sentences end with the right mark in Chinese, Japanese and Hindi.
- A few wrong or unclear words in the French, Japanese, Korean, Czech, Polish, Hindi, Indonesian, Turkish and Vietnamese interfaces.
- Windows contrast themes: the player's position and speed sliders, the unread dot and the keyboard's focus on the reader's tabs, media links and **Also covered by** links show again.
- A link inside a highlight is easy to read in both themes.
- The keyboard's focus on a summary tab is no longer cut off.
- Screen readers read an article's title and passages in lists, search and Highlights in the article's language, when it is known.
- "No source matches." and Pick articles' "No articles match." are read out, and so is a long digest's size before **Write it**.
- A wrong setup code is said on its field, which takes the focus.
- A linked picture without a description is named by its site, and an AI answer no longer holds empty links.
- A list published as a feed no longer gives your mailbox's address or an email's internal id when it holds newsletters. Your feed reader may show these emails once more as new.
- The password of a private feed that refuses it is no longer sent to other addresses of its site while looking for a feed.
- A paused source, or one that can't be fetched, no longer has its icon looked for on its site.
- A change in Hacker News search's answers shows as an error, not as a list without stories.
- Large emails that arrive together are read 25 MB at a time, so a full folder no longer fills a small server's memory.
- After the server's clock was ahead and then corrected, sources are fetched again at their usual interval instead of waiting until the wrong time comes round, Refresh all included.
- A failed download of the embedding model is tried again after a growing wait, as meant, instead of each time new articles arrive.
- Feedora keeps answering while the nightly housekeeping gives the space of many deleted texts back to the disk, and does it faster.
- Scores that did not change are no longer written again at each start and each retrain, which spares SD cards and SSDs.
- The start of a voice preview that a crash left on the disk is deleted by the nightly housekeeping.

## 1.0.0 - 2026-12-30

The first public release of Feedora, a personal, self-hosted news reader. It collects your feeds, sites, newsletters and podcasts, keeps the full text of every article, and uses AI to sort, summarize, translate and read them aloud.

To install it, follow the [install guide](https://feedora.org/docs/install/). To look around first, open the [demo](https://demo.feedora.org).

### Added

- **Sources by address:** paste the address of a feed, a site, a YouTube channel, a podcast or a community such as Hacker News, or import an OPML file.
- **Sites without a feed:** an AI model writes the rules that read the page once, and you check them before adding the source.
- **Newsletters,** read from a folder of your own mailbox.
- **Sites that need a full browser or a sign-in,** read through an optional browser container, where the site's terms allow it.
- **Full text:** the readable text of every article is kept and searchable. You can also save any page as an article.
- **Search** by words and by meaning, with searches you can keep as views.
- **Topics, a personal ranking, merged stories and Trending,** all worked out on your server by a small local AI model.
- **Filters** by age, title words and domain. What they hide can be restored for 30 days.
- **Highlights and notes** in articles, with a page that lists them all.
- **Summaries, translations and a chat** about any article, through the AI provider you choose, in the cloud or on your own machine. Feedora shows what each model is estimated to cost.
- **Digests** of up to 100 articles, grouped by theme, to read or to listen to in episodes.
- **Listening:** articles, summaries and digests read aloud by your device's own voice, for free. Podcasts play in the same player.
- **A web app for phone and desktop,** with keyboard shortcuts, light and dark themes, and an interface in 20 languages.
- **Your data in one folder:** no telemetry and no tracking. Download your database, export your sources, or follow your lists in another reader through private feeds.
- **Docker images** for amd64 and arm64, for a small server with 2 cores and 2 GB of RAM.
