"""Generate the README stats cards from GitHub's API. Standard library only."""

import itertools
import json
import math
import os
import urllib.request
from collections import Counter
from datetime import date, datetime, timedelta
from html import escape
from pathlib import Path
from zoneinfo import ZoneInfo

USER = "InfinityDude007"
TIMEZONE = "Europe/London"
LANGUAGE_COUNT = 5
GRAPH_DAYS = 31

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "stats"
FONT = "'Segoe UI', Ubuntu, sans-serif"
ACCENT, MUTED = "#207598", "#7d8590"


def graphql(query, **variables):
    request = urllib.request.Request(
        "https://api.github.com/graphql",
        data=json.dumps({"query": query, "variables": variables}).encode(),
        headers={
            "Authorization": f"Bearer {os.environ['GITHUB_TOKEN']}",
            "Content-Type": "application/json",
            "Time-Zone": TIMEZONE,
        },
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        result = json.load(response)
    if result.get("errors"):
        raise RuntimeError(result["errors"])
    return result["data"]["user"]


def fetch_days(today):
    """Return {date: contribution count} from account creation to today."""
    created = graphql("query($u:String!){user(login:$u){createdAt}}", u=USER)[
        "createdAt"
    ]
    start = datetime.fromisoformat(created).astimezone(ZoneInfo(TIMEZONE)).date()
    query = """query($u:String!,$from:DateTime!,$to:DateTime!){user(login:$u){
        contributionsCollection(from:$from,to:$to){contributionCalendar{
        weeks{contributionDays{date contributionCount}}}}}}"""
    zone = ZoneInfo(TIMEZONE)
    days = {}
    for year in range(start.year, today.year + 1):
        user = graphql(
            query,
            u=USER,
            **{
                "from": datetime(year, 1, 1, tzinfo=zone).isoformat(),
                "to": datetime(year, 12, 31, 23, 59, 59, tzinfo=zone).isoformat(),
            },
        )
        for week in user["contributionsCollection"]["contributionCalendar"]["weeks"]:
            for day in week["contributionDays"]:
                when = date.fromisoformat(day["date"])
                count = day["contributionCount"]
                early = when == today + timedelta(days=1) and count
                if when.year == year and start <= when and (when <= today or early):
                    days[when] = count
    return dict(sorted(days.items()))


def fetch_languages():
    """Return [(name, colour, bytes)] across owned, public, non-fork repositories."""
    query = """query($u:String!,$after:String){user(login:$u){
        repositories(first:100,after:$after,ownerAffiliations:OWNER,isFork:false,privacy:PUBLIC){
        pageInfo{hasNextPage endCursor}
        nodes{languages(first:100){edges{size node{name color}}}}}}}"""
    sizes, colours, after = Counter(), {}, None
    while True:
        page = graphql(query, u=USER, after=after)["repositories"]
        for repo in page["nodes"]:
            for edge in repo["languages"]["edges"]:
                name = edge["node"]["name"]
                sizes[name] += edge["size"]
                colours[name] = edge["node"]["color"] or "#858585"
        if not page["pageInfo"]["hasNextPage"]:
            break
        after = page["pageInfo"]["endCursor"]
    top = [
        (name, colours[name], size) for name, size in sizes.most_common(LANGUAGE_COUNT)
    ]
    other = sum(sizes.values()) - sum(size for _, _, size in top)
    return top + ([("Other", MUTED, other)] if other else [])


def streaks(days, today):
    """Return (current, longest), each as (length, first day, last day)."""
    longest = run = (0, today, today)
    for day, count in days.items():
        if count:
            run = (run[0] + 1, run[1] if run[0] else day, day)
            if run[0] > longest[0]:
                longest = run
        elif day != today:
            run = (0, today, today)
    return run, longest


def label(day, today, always_year=False):
    text = f"{day:%b} {day.day}"
    return f"{text}, {day.year}" if always_year or day.year != today.year else text


def span(streak, today):
    first, last = label(streak[1], today), label(streak[2], today)
    return first if first == last else f"{first} - {last}"


def streak_card(days, today):
    current, longest = streaks(days, today)
    values = {
        "total": f"{sum(days.values()):,}",
        "total_range": f"{label(next(iter(days)), today, always_year=True)} - Present",
        "current": f"{current[0]:,}",
        "current_range": span(current, today),
        "longest": f"{longest[0]:,}",
        "longest_range": span(longest, today),
    }
    svg = (ROOT / "scripts" / "streak_template.svg").read_text()
    for key, value in values.items():
        svg = svg.replace("{{" + key + "}}", value)
    return svg


def card(width, height, title, body):
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" font-family="{FONT}">
        <title>{title}</title>
        <rect x=".5" y=".5" width="{width - 1}" height="{height - 1}" rx="6" fill="none" stroke="{MUTED}" stroke-opacity=".35"/>
        <text x="24" y="36" font-size="15" font-weight="600" fill="{ACCENT}">{title}</text>
        {body}
    </svg>
"""


def language_card(languages):
    """A stacked bar with a two-column legend, the same height as the streak card."""
    total = sum(size for _, _, size in languages) or 1
    x, bar, legend = 24.0, [], []
    for index, (name, colour, size) in enumerate(languages):
        width = size / total * 302
        bar.append(
            f'<rect x="{x:.2f}" y="56" width="{width:.2f}" height="10" fill="{colour}"/>'
        )
        x += width
        column, row = divmod(index, 3)
        left, y = 24 + column * 160, 100 + row * 30
        legend.append(
            f'<circle cx="{left + 5}" cy="{y - 4}" r="5" fill="{colour}"/>'
            f'<text x="{left + 17}" y="{y}" font-size="13" fill="{MUTED}">{escape(name)}</text>'
            f'<text x="{left + 142}" y="{y}" font-size="13" font-weight="600" fill="{MUTED}" text-anchor="end">{size / total:.1%}</text>'
        )
    body = "\n  ".join(
        [
            '<clipPath id="bar"><rect x="24" y="56" width="302" height="10" rx="5"/></clipPath>',
            '<g clip-path="url(#bar)">' + "".join(bar) + "</g>",
            *legend,
        ]
    )
    return card(350, 195, "Most Used Languages", body)


def smooth_path(points):
    """Monotone cubic curve, so the line never dips below zero between days."""
    slopes = [b[1] - a[1] for a, b in itertools.pairwise(points)]
    tangents = [slopes[0]]
    for a, b in itertools.pairwise(slopes):
        tangents.append(2 * a * b / (a + b) if a * b > 0 else 0)
    tangents.append(slopes[-1])
    # end tangents of a full slope stay monotone because they are under 3x the slope
    path = f"M{points[0][0]:.1f},{points[0][1]:.1f}"
    for i, ((x0, y0), (x1, y1)) in enumerate(itertools.pairwise(points)):
        third = (x1 - x0) / 3
        path += (
            f" C{x0 + third:.1f},{y0 + tangents[i] / 3:.1f}"
            f" {x1 - third:.1f},{y1 - tangents[i + 1] / 3:.1f} {x1:.1f},{y1:.1f}"
        )
    return path


def activity_card(days):
    recent = list(days.items())[-GRAPH_DAYS:]
    left, right, top, bottom = 52, 822, 64, 206
    peak = max(count for _, count in recent)
    step = next(s for s in (1, 2, 5, 10, 20, 50, 100, 200, 500, 1000) if s * 5 >= peak)
    ceiling = step * max(1, math.ceil(peak / step))
    width = (right - left) / (len(recent) - 1)
    points = [
        (left + i * width, bottom - count / ceiling * (bottom - top))
        for i, (_, count) in enumerate(recent)
    ]
    line = smooth_path(points)
    marks = []
    for value in range(0, ceiling + 1, step):
        y = bottom - value / ceiling * (bottom - top)
        marks.append(
            f'<line x1="{left}" y1="{y:.1f}" x2="{right}" y2="{y:.1f}" stroke="{MUTED}" stroke-opacity=".2"/>'
            f'<text x="{left - 12}" y="{y + 4:.1f}" text-anchor="end">{value}</text>'
        )
    # Label every fifth day, counting back from today.
    for i in range(len(recent) - 1, -1, -5):
        day, x = recent[i][0], points[i][0]
        anchor = "end" if i == len(recent) - 1 else "start" if i == 0 else "middle"
        marks.append(
            f'<text x="{x:.1f}" y="{bottom + 24}" text-anchor="{anchor}">{day:%b} {day.day}</text>'
        )
    dots = "".join(
        f'<circle cx="{x:.1f}" cy="{y:.1f}" r="3"/>'
        for (_, count), (x, y) in zip(recent, points)
        if count
    )
    body = f"""<g font-size="12" fill="{MUTED}">{"".join(marks)}</g>
        <path d="{line} L{right},{bottom} L{left},{bottom} Z" fill="{ACCENT}" fill-opacity=".18"/>
        <path d="{line}" fill="none" stroke="{ACCENT}" stroke-width="2.5"/>
        <g fill="{ACCENT}">{dots}</g>"""
    return card(849, 250, f"Contributions in the Last {len(recent)} Days", body)


def main():
    today = datetime.now(ZoneInfo(TIMEZONE)).date()
    days = fetch_days(today)
    today = max(days)
    cards = {
        "streak.svg": streak_card(days, today),
        "languages.svg": language_card(fetch_languages()),
        "activity.svg": activity_card(days),
    }
    OUT.mkdir(exist_ok=True)
    for name, svg in cards.items():
        (OUT / name).write_text(svg)


if __name__ == "__main__":
    main()
