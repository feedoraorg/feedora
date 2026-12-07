# Audio digest: the script's labels and its first and last lines

`source` is a section's source line in the data of `audio_sections.md`, and
`previous` the line before its stories that names the heading said just
before them. `greeting` asks for the greeting as part 0, or `hook` for a
theme's opening sentence, `more` for the line that leads into the round-up
the app reads after the parts, `takeaway` for a theme's last word, `framing` for a deep dive's part 0
and `watch` for its line on what to watch, `next` for
the handoff to the next episode and `sign_off` for the last line, in
`audio_sections.md` and `audio_frame.md`; `greeting` also in
`audio_overview.md`, with `theme`, a theme's name line in its data, and
`others`, its line on the stories in no theme. `other_stories` names the
episode of those stories when the one before hands over to it.

## source

Source: ${name}

## previous

The story said just before these: ${heading}

## greeting

First write part 0: a short greeting that says this digest has ${stories}
stories in all, and nothing about which ones come first.

## more

After the last part, write one short line that leads into a quick round-up
of ${stories} more stories, one sentence each, ending with "[more]".

## sign_off

Last, end with one short sign-off line, ending with "[end]".

## hook

First write part 0: one sentence on why the theme “${name}” matters, as this
part of the podcast opens on it.

## takeaway

Then write one sentence on what this theme's stories add up to, ending with
"[takeaway]".

## next

Then write one short line that hands over to the next part of the podcast,
on ${name}, ending with "[next]".

## other_stories

the other stories of the day

## theme

Name: ${name}

## others

After the last theme's line, write part ${number}: one line saying that ${stories}
more stories, on other subjects, close the podcast.

## framing

First write part 0: a short opening that greets the listener and frames
this deep dive on one subject: what it is about, the span its ${stories}
stories cover, from ${first} to ${last}, and where it stands now, from the
newest of them. Its stories follow in date order, oldest first: tell them as
how the subject got where it is, and say where sources disagree.

## watch

Then write one sentence on what the stories say to watch next, ending with
"[watch]".
