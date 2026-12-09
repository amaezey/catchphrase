"""Group semantic candidates without chaining through weaker similarities."""

from collections import defaultdict


def independent_occurrences(passages, members):
    spans = {
        (ref["unit"], ref["end"], ref["start"])
        for member in members
        for ref in passages[member]["occurrences"]
    }
    occupied = defaultdict(int)
    result = []
    for unit, end, start in sorted(spans):
        if start >= occupied[unit]:
            result.append({"unit": unit, "start": start, "end": end})
            occupied[unit] = end
    return result


def group_families(passages, pairs):
    """Merge groups only when every cross-group pair meets the threshold."""
    scores = defaultdict(dict)
    passage_ids = set()
    for pair in pairs:
        left, right = pair["left"], pair["right"]
        if left > right:
            left, right = right, left
        scores[left][right] = pair["score"]
        passage_ids.add(left)
        passage_ids.add(right)

    def pair_score(left, right):
        if left > right:
            left, right = right, left
        return scores[left].get(right)

    owners = {member: member for member in passage_ids}
    groups = {member: {member} for member in passage_ids}
    # The stable score sort keeps equally scored edges in passage order.
    edges = [
        (left, right)
        for left in sorted(scores)
        for right in sorted(scores[left])
        if left < right
    ]
    edges.sort(key=lambda edge: scores[edge[0]][edge[1]], reverse=True)
    for left, right in edges:
        first, second = sorted((owners[left], owners[right]))
        if first == second:
            continue
        a, b = groups[first], groups[second]
        if all(pair_score(i, j) is not None for i in a for j in b):
            a.update(b)
            owners.update(dict.fromkeys(b, first))
            del groups[second]

    for members in sorted(groups.values(), key=min):
        occurrences = independent_occurrences(passages, members)
        if len(occurrences) < 2:
            continue
        ordered = sorted(members)
        representative = max(
            ordered,
            key=lambda left: sum(
                pair_score(left, right) for right in ordered if left != right
            ),
        )
        similarity = min(
            (
                scores[left][right]
                for left in ordered
                for right in ordered
                if left < right
            ),
            default=1.0,
        )
        yield {
            "representative": representative,
            "members": ordered,
            "minimum_pair_similarity": similarity,
            "occurrence_count": len(occurrences),
            "unit_count": len({ref["unit"] for ref in occurrences}),
            "occurrences": occurrences,
        }
