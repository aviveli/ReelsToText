# Task 6: Reader-layout replies in Telegram

## What we completed

- **6.1:** The bot now sends the `final-reply.md` reader layout, not the evidence-cited `reply.txt` text. The new `render_telegram_reply` function in `final_reply.py` writes Telegram HTML with only `<b>`, `<i>`, and `<a>` tags:
  - A bold "המלצות" header.
  - One numbered block for each recommendation, with the icon and name, the description, `•` detail bullets, and italic uncertainty notes.
  - A "⚠️ אזהרות" block, the link to the source video, and the italic reader note.

  The text has no `[speech-…]` or `[description-…]` identifiers. The run folder still keeps `reply.txt`, `final-reply.md`, and the evidence files. Bilingual names show as `עברית (English)` without `<bdi>`, which Telegram does not support.

## Architecture

```
validated ExtractionResult --> render_telegram_reply --> split_message (4096)
    --> send_message(html=True) --rejected--> strip tags, unescape --> send as plain text
```

Every line closes its own tags, and blocks are separated by blank lines. Thus `split_message` can split the text at line boundaries without breaking the markup. `_recommendation_label` is shared with the existing reader renderer, and `_name_formatter` takes the markup to use for English names. The `Transport.send_message` method has a new `html` flag that sets `parse_mode="HTML"`.

## Checks and limitations

New tests cover the layout, HTML escaping of `<` and `&`, absent evidence identifiers, balanced tags in each chunk of a long reply, and the plain-text fallback. The full suite passes: 918 passed and 32 real-media checks skipped. The new format was not checked against live Telegram. Restart the bot to use it.

## Checkpoint

Subtask 6.1 is complete. 18 of 18 tasks are complete overall. Next, do a live run, then review and archive the change.
