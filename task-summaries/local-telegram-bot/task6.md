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

## Follow-up: Bangkok reel feedback

The CLI and reader layouts now use descriptive Hebrew titles for general tips, without treating them as unnamed venues. Recommendations for a specific but unidentified place keep their uncertainty. The CLI and Telegram show conventional English spellings in parentheses for identified names when available. These spellings are model suggestions, not live web verification.

The saved Bangkok attempt submitted 21 of 40 possible frames. It offered neighboring title cards for two separate recommendations. OCR suggestions no longer replace nearby cue frames; the selector keeps both within the same submission limit. A local replay of the saved candidates selected 37 frames. The replay verified selection, not a new provider response.
