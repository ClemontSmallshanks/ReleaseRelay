from string import Formatter

DEFAULT_TEMPLATE = "A new release from {channel_name} is here!\n\n{video_title}\n\nWatch now: {video_url}"
DEFAULT_COLOUR = 0xA3A3A3
FIELDS = {"video_title", "video_url", "channel_name", "published_at", "description"}


def validate_template(template):
    try:
        parts = list(Formatter().parse(template))
    except ValueError:
        raise ValueError("Use matching braces. Write {{ or }} for a literal brace.") from None
    if any(field is not None and (field not in FIELDS or spec or conversion) for _, field, spec, conversion in parts):
        raise ValueError("Use only the five supported placeholders without formatting options.")
    return template


def clip(value, limit):
    # UTF-16 accounting also handles clients that count surrogate pairs as two units.
    data = value.encode("utf-16-le")
    return value if len(data) <= limit * 2 else data[: (limit - 1) * 2].decode("utf-16-le", "ignore") + "…"


def payload(template, colour, video, channel_name, *, test=False):
    timestamp = video.published_at.isoformat()
    values = {
        "video_title": video.title, "video_url": video.url, "channel_name": channel_name,
        "published_at": timestamp, "description": video.description,
    }
    body = clip(template.format_map(values).strip(), 2000)
    embed = {
        "title": clip(video.title, 256),
        "url": video.url,
        "description": clip(video.description.strip(), 800),
        "author": {"name": clip(channel_name, 256)},
        "timestamp": timestamp,
        "color": colour,
    }
    if not embed["description"]:
        del embed["description"]
    if video.thumbnail_url is not None:
        embed["image"] = {"url": video.thumbnail_url}
    heading = "**TEST ANNOUNCEMENT**" if test else "**NEW RELEASE**"
    return {
        "content": clip(heading + (f"\n\n{body}" if body else ""), 2000),
        "allowed_mentions": {"parse": [], "replied_user": False},
        "embeds": [embed],
    }
