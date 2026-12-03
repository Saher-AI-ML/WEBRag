import re

HEADING = re.compile(r"^(#{1,6})\s+(.*\S)\s*$")


def fixed_chunks(text, size=1000, overlap=150):
    """Baseline: blind sliding window over characters."""
    chunks, start = [], 0
    while start < len(text):
        chunks.append({"heading_path": "", "text": text[start:start + size]})
        start += size - overlap
    return chunks


def _sections(markdown):
    """Split markdown into (heading_path, body) sections."""
    path, buf, out = [], [], []

    def flush():
        body = "\n".join(buf).strip()
        if body:
            out.append((" > ".join(h for _, h in path), body))
        buf.clear()

    for line in markdown.splitlines():
        m = HEADING.match(line)
        if m:
            flush()
            level, title = len(m.group(1)), m.group(2).replace("¶", "").strip()
            while path and path[-1][0] >= level:
                path.pop()
            path.append((level, title))
        else:
            buf.append(line)
    flush()
    return out


def _split_long(body, max_chars):
    """Split an oversized section on paragraph boundaries."""
    parts, cur = [], ""
    for para in re.split(r"\n\s*\n", body):
        if cur and len(cur) + len(para) + 2 > max_chars:
            parts.append(cur)
            cur = para
        else:
            cur = f"{cur}\n\n{para}" if cur else para
    if cur:
        parts.append(cur)
    return parts


def heading_chunks(markdown, max_chars=1500, min_chars=250):
    """Structure-aware: one chunk per section, heading path kept as metadata."""
    chunks = []
    for path, body in _sections(markdown):
        for part in _split_long(body, max_chars):
            # merge tiny sections into the previous chunk when it fits
            if (len(part) < min_chars and chunks
                    and len(chunks[-1]["text"]) + len(part) < max_chars):
                chunks[-1]["text"] += "\n\n" + part
            else:
                chunks.append({"heading_path": path, "text": part})
    return chunks
