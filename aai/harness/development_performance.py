"""Coding-only bounded history; original checkpoint history is never mutated."""
def compact_history(messages, budget, estimate, message_type):
    if not messages or sum(estimate(m.content) for m in messages) <= budget:
        return messages
    # Preserve task, newest exchange and recent diagnostics verbatim. Older
    # observations are omitted rather than sending misleading partial source.
    head = messages[0]
    tail = list(messages[1:])
    if not tail:
        return [head]
    keep = tail[-2:]
    used = estimate(head.content) + sum(estimate(m.content) for m in keep)
    for i in range(len(tail)-len(keep)-1, -1, -1):
        cost = estimate(tail[i].content)
        if used + cost + 80 > budget:
            break
        keep.insert(0, tail[i]); used += cost
    omitted = len(tail)-len(keep)
    if omitted:
        return [head, message_type("user", f"[{omitted} older messages omitted. Existing workspace and dev_plan are authoritative; read relevant files before editing. Do not recreate completed work.]")] + keep
    return [head] + keep
