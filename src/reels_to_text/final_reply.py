"""Reader-facing Markdown derived from the validated extraction."""

import re
from collections.abc import Callable
from html import escape
from urllib.parse import urlsplit

from reels_to_text.models import BilingualName, ExtractionResult, Recommendation

FINAL_REPLY_FILENAME = "final-reply.md"
FINAL_REPLY_HTML_FILENAME = "final-reply.html"

_ICONS = {
    "accommodation": "\U0001f3e8",
    "cafe": "\u2615",
    "destination": "\U0001f4cd",
    "restaurant": "\U0001f37d\ufe0f",
    "shopping": "\U0001f6cd\ufe0f",
}
_MEANING_ICONS = {
    "waterfall": "\U0001f4a6",
    "mountain": "\U0001f3d4\ufe0f",
    "nature": "\U0001f33f",
    "old_town": "\U0001f9f1",
    "nightlife": "\U0001f319",
    "water_park": "\U0001f3ca",
    "soup": "\U0001f372",
    "food": "\U0001f37d\ufe0f",
    "coffee": "\u2615",
    "shopping": "\U0001f6cd\ufe0f",
    "hotel": "\U0001f3e8",
    "transport": "\U0001f68c",
    "landmark": "\U0001f4cd",
}
_POST = (
    "\u05ea\u05d9\u05d0\u05d5\u05e8 "
    "\u05d4\u05e4\u05d5\u05e1\u05d8(?: \u05e9\u05e1\u05d5\u05e4\u05e7)?"
)
_VIDEO = "\u05d4\u05e1\u05e8\u05d8\u05d5\u05df|\u05d4\u05d5\u05d5\u05d9\u05d3\u05d0\u05d5"
_ATTRIBUTION = (
    "\u05dc\u05e4\u05d9 "
    rf"(?:(?:{_VIDEO})(?: \u05d5{_POST})?|"
    rf"\u05d4\u05d3\u05d5\u05d1\u05e8|{_POST})"
)
_SOURCE_PREFIX = re.compile(rf"(^|[.!?]\s+){_ATTRIBUTION}[,:]?\s+", re.MULTILINE)
_SOURCE_ASIDE = re.compile(
    rf"\s*\({_ATTRIBUTION}\)|"
    rf"\s+{_ATTRIBUTION}(?=[,.;!?]|$)|"
    r", \u05db\u05da \u05e0\u05d0\u05de\u05e8 \u05d1\u05d5\u05d5\u05d9\u05d3\u05d0\u05d5"
)
_SOURCE_ONLY_NOTE = re.compile(
    "\u05d4\u05e9\u05dd [^.!?\n]+ \u05de\u05d5\u05e4\u05d9\u05e2 \u05e8\u05e7 "
    "\u05d1\u05ea\u05d9\u05d0\u05d5\u05e8 \u05d4\u05e4\u05d5\u05e1\u05d8 "
    "\u05e9\u05e1\u05d5\u05e4\u05e7 \u05d5\u05dc\u05d0 \u05e0\u05d0\u05de\u05e8 "
    "\u05d1\u05d5\u05d5\u05d9\u05d3\u05d0\u05d5\\.?"
)


_READER_NOTE = (
    "\u05d4\u05e4\u05e8\u05d8\u05d9\u05dd \u05de\u05d1\u05d5\u05e1\u05e1\u05d9\u05dd "
    "\u05e2\u05dc \u05d4\u05e1\u05e8\u05d8\u05d5\u05df \u05d0\u05d5 \u05e2\u05dc "
    "\u05ea\u05d9\u05d0\u05d5\u05e8 \u05d4\u05e4\u05d5\u05e1\u05d8 \u05e9\u05e1\u05d5\u05e4\u05e7 "
    "\u05d5\u05dc\u05d0 \u05d0\u05d5\u05de\u05ea\u05d5 \u05de\u05d5\u05dc \u05de\u05e7\u05d5\u05e8 "
    "\u05d7\u05d9\u05e6\u05d5\u05e0\u05d9. "
    "\u05d0\u05d9\u05d5\u05ea \u05d1\u05d0\u05e0\u05d2\u05dc\u05d9\u05ea "
    "\u05dc\u05e9\u05de\u05d5\u05ea \u05d6\u05e8\u05d9\u05dd \u05d9\u05db\u05d5\u05dc "
    "\u05dc\u05d4\u05d9\u05d5\u05ea \u05de\u05e9\u05d5\u05e2\u05e8."
)


def name_formatter(
    names: list[BilingualName],
    english_markup: Callable[[str], str] = lambda english: (
        f'<bdi dir="ltr">{escape(english)}</bdi>'
    ),
    *,
    text_markup: Callable[[str], str] = escape,
) -> Callable[[str], str]:
    spellings: dict[str, set[tuple[str, str]]] = {}
    for name in names:
        if not re.search(r"[\u05d0-\u05ea]", name.hebrew) or not re.search(
            r"[a-zA-Z]", name.english
        ):
            continue
        pair = (name.hebrew, name.english)
        for spelling in pair:
            spellings.setdefault(spelling.casefold(), set()).add(pair)
    unique = {
        key: pair
        for key, pairs in spellings.items()
        if len(pairs) == 1
        for pair in pairs
        if all(len(spellings[side.casefold()]) == 1 for side in pair)
    }
    if not unique:
        return text_markup
    existing_pairs = [
        rf"{re.escape(hebrew)}\s*\({re.escape(english)}\)"
        for hebrew, english in set(unique.values())
    ]
    alternatives = "|".join(
        [*existing_pairs, *(re.escape(key) for key in sorted(unique, key=len, reverse=True))]
    )
    pattern = re.compile(
        rf"(?<!\w)(?P<prefix>[\u05d5\u05d1\u05db\u05dc\u05de\u05e9\u05d4]{{0,2}})"
        rf"(?P<name>{alternatives})(?!\w)",
        re.IGNORECASE,
    )

    def format_names(text: str) -> str:
        parts = []
        end = 0
        for match in pattern.finditer(text):
            parts.append(text_markup(text[end : match.start()]))
            pair = unique.get(match["name"].casefold())
            if pair is None:
                parts.append(text_markup(match[0]))
            else:
                hebrew, english = pair
                parts.append(f"{text_markup(match['prefix'] + hebrew)} ({english_markup(english)})")
            end = match.end()
        parts.append(text_markup(text[end:]))
        return "".join(parts)

    return format_names


def render_final_reply(result: ExtractionResult, *, source_url: str | None = None) -> str:
    return _render_reader_content(result, source_url=source_url, html_headings=False)


def recommendation_title(recommendation: Recommendation) -> str:
    if title := recommendation.name or recommendation.title_he:
        return " ".join(title.split())
    words = recommendation.description_he.split()
    excerpt = " ".join(words[:8]).rstrip(".,:;")
    return f"{excerpt}\u2026" if len(words) > 8 else excerpt


def _recommendation_label(
    recommendation: Recommendation, format_names: Callable[[str], str]
) -> str:
    icon = (
        _MEANING_ICONS[recommendation.reader_icon]
        if recommendation.reader_icon is not None
        else _ICONS.get(recommendation.category, "\U0001f4cc")
    )
    return f"{icon} {format_names(recommendation_title(recommendation))}"


def render_telegram_reply(result: ExtractionResult, *, source_url: str | None = None) -> str:
    """Reader layout of the final reply in Telegram HTML (b, i, a only), without evidence IDs.

    Blocks are separated by blank lines and every line closes its own tags, so the
    text can be split at line boundaries without breaking the markup.
    """
    format_names = name_formatter(result.bilingual_names, escape)

    def prose(text: str) -> str:
        return format_names(" ".join(text.split()))

    blocks = ["<b>\u05d4\u05de\u05dc\u05e6\u05d5\u05ea</b>"]
    for number, recommendation in enumerate(result.recommendations, start=1):
        lines = [
            f"<b>{number}. {_recommendation_label(recommendation, format_names)}</b>",
            prose(recommendation.description_he),
        ]
        lines.extend(
            f"\u2022 <b>{prose(detail.label_he)}:</b> {prose(detail.value)}"
            for detail in recommendation.details
        )
        lines.extend(
            f"<i>\u05d0\u05d9-\u05d5\u05d3\u05d0\u05d5\u05ea:</i> {prose(note)}"
            for note in recommendation.uncertainty_notes
        )
        blocks.append("\n".join(lines))
    if not result.recommendations:
        blocks.append(
            "\u05dc\u05d0 \u05e0\u05de\u05e6\u05d0\u05d5 \u05d4\u05de\u05dc\u05e6\u05d5\u05ea."
        )
    if result.cautions:
        blocks.append(
            "\n".join(
                [
                    "<b>\u26a0\ufe0f \u05d0\u05d6\u05d4\u05e8\u05d5\u05ea</b>",
                    *(f"\u2022 {prose(caution.description_he)}" for caution in result.cautions),
                ]
            )
        )
    if source_url is not None and _is_safe_source_url(source_url):
        blocks.append(
            f'\U0001f3ac <a href="{escape(source_url)}">'
            "\u05dc\u05e1\u05e8\u05d8\u05d5\u05df \u05d4\u05de\u05e7\u05d5\u05e8\u05d9</a>"
        )
    blocks.append(f"<i>{prose(_READER_NOTE)}</i>")
    return "\n\n".join(blocks)


def _is_safe_source_url(value: str) -> bool:
    try:
        parsed = urlsplit(value)
        if (
            parsed.scheme not in {"http", "https"}
            or not parsed.hostname
            or parsed.username is not None
            or parsed.password is not None
        ):
            return False
        _ = parsed.port
        return True
    except ValueError:
        return False


def _render_reader_content(
    result: ExtractionResult, *, source_url: str | None, html_headings: bool
) -> str:
    format_names = name_formatter(result.bilingual_names)

    def _prose(text: str) -> str:
        return format_names(" ".join(text.split()))

    def heading(level: int, label: str) -> str:
        return f"<h{level}>{label}</h{level}>" if html_headings else f"{'#' * level} {label}"

    lines = [heading(1, "\u05d4\u05de\u05dc\u05e6\u05d5\u05ea"), ""]
    if result.recommendations:
        lines.append('<ol dir="rtl">')
    for number, recommendation in enumerate(result.recommendations, start=1):
        name_label = _recommendation_label(recommendation, format_names)
        if html_headings:
            marker = f'<bdi class="recommendation-number" dir="ltr">{number}.</bdi>'
            name_label = f"{marker} {name_label}"
        lines.extend(["", '<li dir="rtl">', f"<strong>{name_label}</strong>"])
        lines.append(f"<p>{_prose(recommendation.description_he)}</p>")
        if recommendation.details:
            lines.append('<ul dir="rtl">')
            lines.extend(
                f"<li><strong>{_prose(detail.label_he)}:</strong> {_prose(detail.value)}</li>"
                for detail in recommendation.details
            )
            lines.append("</ul>")
        notes = recommendation.uncertainty_notes
        if notes:
            lines.extend(
                f"<p><strong>\u05d0\u05d9-\u05d5\u05d3\u05d0\u05d5\u05ea:</strong> "
                f"{_prose(note)}</p>"
                for note in notes
            )
        lines.append("</li>")

    if result.recommendations:
        lines.extend(["", "</ol>", ""])

    if not result.recommendations:
        lines.extend(
            [
                '<p dir="rtl">\u05dc\u05d0 \u05e0\u05de\u05e6\u05d0\u05d5 '
                "\u05d4\u05de\u05dc\u05e6\u05d5\u05ea.</p>",
                "",
            ]
        )

    if result.cautions:
        lines.extend(
            [
                heading(2, "\u05d0\u05d6\u05d4\u05e8\u05d5\u05ea"),
                "",
                '<ul dir="rtl">',
            ]
        )
        lines.extend(f"<li>{_prose(caution.description_he)}</li>" for caution in result.cautions)
        lines.extend(["</ul>", ""])

    if source_url is not None and _is_safe_source_url(source_url):
        lines.extend(
            [
                f'<p dir="rtl">\U0001f3ac <a href="{escape(source_url)}">'
                "\u05dc\u05e1\u05e8\u05d8\u05d5\u05df \u05d4\u05de\u05e7\u05d5\u05e8\u05d9</a></p>",
                "",
            ]
        )
    lines.extend(["", f'<p dir="rtl">{_prose(_READER_NOTE)}</p>', ""])
    return "\n".join(lines).rstrip("\n")


def render_final_reply_html(result: ExtractionResult, *, source_url: str | None = None) -> str:
    return _render_html_document(
        _render_reader_content(result, source_url=source_url, html_headings=True)
    )


def _render_html_document(body: str) -> str:
    return f"""<!doctype html>
<html lang="he" dir="rtl">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>\u05d4\u05de\u05dc\u05e6\u05d5\u05ea</title>
<style>
:root {{ color-scheme: light; font-family: system-ui, sans-serif;
         color: #24292f; background: #fff; }}
body {{ box-sizing: border-box; max-width: 52rem; margin: 0 auto;
        padding: 2rem 1.25rem; line-height: 1.8; }}
h1 {{ margin-block: 0 1.5rem; padding-block-end: .5rem;
      border-bottom: 1px solid #d0d7de; }}
h2 {{ margin-block-start: 2rem; }}
ol, ul {{ padding-inline-start: 2rem; }}
ol {{ list-style: none; padding-inline-start: 0; }}
ol > li {{ padding-inline-start: .4rem; margin-block: 1.5rem; }}
.recommendation-number {{ color: #57606a; font-variant-numeric: tabular-nums; }}
ul > li {{ margin-block: .25rem; }}
a {{ color: #0969da; }}
button {{ font: inherit; padding: .25rem .75rem; cursor: pointer; }}
textarea {{ box-sizing: border-box; width: 100%; font: inherit; }}
@media (max-width: 36rem) {{ body {{ padding: 1.25rem 1rem; }} }}
</style>
</head>
<body>
<button type="button" id="copy-message">
  \u05d4\u05e2\u05ea\u05e7\u05d4 \u05dc\u05d4\u05d5\u05d3\u05e2\u05d4
</button>
<span id="copy-status" role="status"></span>
<textarea id="message-text" aria-labelledby="copy-message" rows="8" readonly hidden></textarea>
<main>
{body}
</main>
<script>
const copyButton = document.querySelector('#copy-message');
const copyStatus = document.querySelector('#copy-status');
const main = document.querySelector('main');
const rtl = '\\u200f';

function messageText() {{
  const blocks = [];
  for (const element of main.children) {{
    if (element.tagName === 'OL') {{
      for (const item of element.children) {{
        const lines = [];
        for (const part of item.children) {{
          if (part.tagName === 'UL') {{
            for (const detail of part.children) lines.push(rtl + '\\u2022 ' + detail.textContent);
          }} else if (part.matches('strong, p')) {{
            const number = part.querySelector('.recommendation-number');
            const text = part.textContent;
            lines.push(rtl + (number
              ? '\\u2066' + number.textContent + '\\u2069' + text.slice(number.textContent.length)
              : text));
          }}
        }}
        blocks.push(lines.join('\\n'));
      }}
    }} else if (element.tagName === 'UL') {{
      blocks.push(Array.from(element.children, item => rtl + '\\u2022 ' + item.textContent)
        .join('\\n'));
    }} else {{
      const link = element.querySelector('a');
      blocks.push(rtl + element.textContent + (link ? ':\\n' + link.href : ''));
    }}
  }}
  return blocks.join('\\n\\n');
}}

copyButton.addEventListener('click', async () => {{
  const text = messageText();
  try {{
    await navigator.clipboard.writeText(text);
    copyStatus.textContent = '\u05d4\u05d5\u05e2\u05ea\u05e7';
  }} catch {{
    const field = document.querySelector('#message-text');
    field.value = text;
    field.hidden = false;
    field.focus();
    field.select();
    copyStatus.textContent = '\u05dc\u05d4\u05e2\u05ea\u05e7\u05d4: Ctrl+C';
  }}
}});
</script>
</body>
</html>
""".rstrip("\n")
