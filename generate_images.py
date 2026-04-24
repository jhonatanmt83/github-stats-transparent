#!/usr/bin/python3

import asyncio
import os
import re
from datetime import datetime

import aiohttp
from dotenv import load_dotenv

from github_stats import Stats

load_dotenv()


################################################################################
# Helper Functions
################################################################################

def generate_output_folder() -> None:
    """
    Create the output folder if it does not already exist
    """
    if not os.path.isdir("generated"):
        os.mkdir("generated")


################################################################################
# Individual Image Generation Functions
################################################################################

async def generate_overview(s: Stats) -> None:
    """
    Generate an SVG badge with summary statistics
    :param s: Represents user's GitHub statistics
    """
    with open("templates/overview.svg", "r") as f:
        output = f.read()

    output = re.sub("{{ name }}", await s.name, output)
    output = re.sub("{{ stars }}", f"{await s.stargazers:,}", output)
    output = re.sub("{{ forks }}", f"{await s.forks:,}", output)
    output = re.sub("{{ contributions }}", f"{await s.total_contributions:,}",
                    output)
    if os.getenv("SKIP_LINES_CHANGED"):
        changed = 0
    else:
        changed = (await s.lines_changed)[0] + (await s.lines_changed)[1]
    output = re.sub("{{ lines_changed }}", f"{changed:,}", output)
    output = re.sub("{{ views }}", f"{await s.views:,}", output)
    output = re.sub("{{ repos }}", f"{len(await s.all_repos):,}", output)

    generate_output_folder()
    with open("generated/overview.svg", "w") as f:
        f.write(output)


async def generate_languages(s: Stats) -> None:
    """
    Generate an SVG badge with summary languages used
    :param s: Represents user's GitHub statistics
    """
    with open("templates/languages.svg", "r") as f:
        output = f.read()

    progress = ""
    lang_list = ""
    sorted_languages = sorted((await s.languages).items(), reverse=True,
                              key=lambda t: t[1].get("size"))
    delay_between = 150
    for i, (lang, data) in enumerate(sorted_languages):
        color = data.get("color")
        color = color if color is not None else "#000000"
        ratio = [.98, .02]
        if data.get("prop", 0) > 50:
            ratio = [.99, .01]
        if i == len(sorted_languages) - 1:
            ratio = [1, 0]
        progress += (f'<span style="background-color: {color};'
                     f'width: {(ratio[0] * data.get("prop", 0)):0.3f}%;'
                     f'margin-right: {(ratio[1] * data.get("prop", 0)):0.3f}%;" '
                     f'class="progress-item"></span>')
        lang_list += f"""
<li style="animation-delay: {i * delay_between}ms;">
<svg xmlns="http://www.w3.org/2000/svg" class="octicon" style="fill:{color};"
viewBox="0 0 16 16" version="1.1" width="16" height="16"><path
fill-rule="evenodd" d="M8 4a4 4 0 100 8 4 4 0 000-8z"></path></svg>
<span class="lang">{lang}</span>
<span class="percent">{data.get("prop", 0):0.2f}%</span>
</li>

"""

    output = re.sub(r"{{ progress }}", progress, output)
    output = re.sub(r"{{ lang_list }}", lang_list, output)

    generate_output_folder()
    with open("generated/languages.svg", "w") as f:
        f.write(output)


async def generate_repos_breakdown(s: Stats) -> None:
    """
    Generate a Markdown file listing all repositories grouped by owner/org,
    split into: counted for stats, ignored, and explicitly excluded. For
    counted repos, also shows stars/forks/top language plus the user's own
    commits/PRs/reviews per repo.
    """
    considered = set(await s.repos)
    all_repos = set(await s.all_repos)
    ignored = all_repos - considered
    excluded = set(s._exclude_repos) if s._exclude_repos else set()

    details = await s.repo_details
    contribs = await s.contribs_per_repo

    def split_owner(full_name: str):
        owner, _, name = full_name.partition("/")
        return owner or "(unknown)", name or full_name

    def group(repos):
        orgs = {}
        for r in repos:
            owner, name = split_owner(r)
            orgs.setdefault(owner, []).append((r, name))
        return orgs

    def top_language(d):
        langs = (d or {}).get("languages") or {}
        if not langs:
            return "-"
        return max(langs.items(), key=lambda kv: kv[1].get("size", 0))[0]

    def lang_breakdown(repo_names):
        totals = {}
        for n in repo_names:
            for lang, data in ((details.get(n) or {}).get("languages") or
                               {}).items():
                totals[lang] = totals.get(lang, 0) + data.get("size", 0)
        total = sum(totals.values())
        if total == 0:
            return []
        return sorted(
            ((lang, size, 100 * size / total)
             for lang, size in totals.items()),
            key=lambda t: -t[1],
        )

    def fmt_top_langs(breakdown, top_n=5):
        if not breakdown:
            return "-"
        return " · ".join(
            f"{lang} {pct:.1f}%" for lang, _, pct in breakdown[:top_n])

    def contrib_row(full_name):
        c = contribs.get(full_name) or {}
        return c.get("commits", 0), c.get("prs", 0), c.get("reviews", 0)

    lines = [
        "# Repositories breakdown",
        "",
        f"- Generated: {datetime.now().isoformat(timespec='seconds')}",
        f"- User: {await s.name}",
        f"- `COUNT_STATS_FROM_FORKS`: {s._consider_forked_repos}",
        f"- `COUNT_ORG_REPOS`: {s._consider_org_repos}",
        "",
        "## Summary",
        "",
        f"- Considered for stats: **{len(considered)}**",
        f"- Ignored (contributed but not counted): **{len(ignored)}**",
        f"- Explicitly excluded (via `EXCLUDED` env var): **{len(excluded)}**",
        "",
    ]

    global_breakdown = lang_breakdown(considered)
    lines.append("## Language breakdown (all considered repos)")
    lines.append("")
    lines.append(
        "> GitHub reports language **size in bytes**, not commits or files. "
        "Verbose languages (HTML, CSS) can dominate totals even with little "
        "actual work.")
    lines.append("")
    if not global_breakdown:
        lines.append("_No language data._")
        lines.append("")
    else:
        lines.append("| Language | Size (bytes) | % |")
        lines.append("|----------|-------------:|--:|")
        for lang, size, pct in global_breakdown:
            lines.append(f"| {lang} | {size:,} | {pct:.2f}% |")
        lines.append("")

    considered_by_org = group(considered)
    lines.append(f"## Considered for stats ({len(considered)})")
    lines.append("")
    if not considered_by_org:
        lines.append("_None_")
        lines.append("")
    for org in sorted(considered_by_org.keys(), key=str.lower):
        repos = sorted(considered_by_org[org], key=lambda x: x[1].lower())
        org_stars = sum(
            (details.get(full) or {}).get("stars", 0) for full, _ in repos)
        org_forks = sum(
            (details.get(full) or {}).get("forks", 0) for full, _ in repos)
        org_commits = sum(contrib_row(full)[0] for full, _ in repos)
        org_prs = sum(contrib_row(full)[1] for full, _ in repos)
        org_reviews = sum(contrib_row(full)[2] for full, _ in repos)

        org_langs = lang_breakdown([full for full, _ in repos])

        lines.append(f"### {org} ({len(repos)} repos)")
        lines.append("")
        lines.append(
            f"- **Repo totals** — Stars: {org_stars:,} · "
            f"Forks: {org_forks:,}")
        lines.append(
            f"- **My contributions** — Commits: {org_commits:,} · "
            f"PRs: {org_prs:,} · Reviews: {org_reviews:,}")
        lines.append(f"- **Top languages** — {fmt_top_langs(org_langs)}")
        lines.append("")
        lines.append(
            "| Repo | Stars | Forks | Top lang | My commits | My PRs | "
            "My reviews |")
        lines.append(
            "|------|------:|------:|----------|-----------:|-------:|"
            "-----------:|")
        for full, name in repos:
            d = details.get(full) or {}
            commits, prs, reviews = contrib_row(full)
            lines.append(
                f"| {name} | {d.get('stars', 0):,} | {d.get('forks', 0):,} "
                f"| {top_language(d)} | {commits:,} | {prs:,} | {reviews:,} |")
        lines.append("")

    def render_flat_section(title, repos_set, note):
        by_org = group(repos_set)
        lines.append(f"## {title} ({len(repos_set)})")
        lines.append("")
        lines.append(f"> {note}")
        lines.append("")
        if not by_org:
            lines.append("_None_")
            lines.append("")
            return
        for org in sorted(by_org.keys(), key=str.lower):
            repos = sorted(by_org[org], key=lambda x: x[1].lower())
            lines.append(f"### {org} ({len(repos)})")
            lines.append("")
            for _, name in repos:
                lines.append(f"- {name}")
            lines.append("")

    render_flat_section(
        "Ignored",
        ignored,
        "Repos where the user contributed but were not counted (forks when "
        "`COUNT_STATS_FROM_FORKS` is off, org repos when `COUNT_ORG_REPOS` is "
        "off, or repos owned by other users).",
    )
    render_flat_section(
        "Explicitly excluded",
        excluded,
        "Repos listed in the `EXCLUDED` env var.",
    )

    generate_output_folder()
    with open("generated/repos-breakdown.md", "w") as f:
        f.write("\n".join(lines))


################################################################################
# Main Function
################################################################################

async def main() -> None:
    """
    Generate all badges
    """
    access_token = os.getenv("ACCESS_TOKEN")
    if not access_token:
        # access_token = os.getenv("GITHUB_TOKEN")
        raise Exception("A personal access token is required to proceed!")
    user = os.getenv("GITHUB_ACTOR")
    exclude_repos = os.getenv("EXCLUDED")
    exclude_repos = ({x.strip() for x in exclude_repos.split(",")}
                     if exclude_repos else None)
    exclude_langs = os.getenv("EXCLUDED_LANGS")
    exclude_langs = ({x.strip() for x in exclude_langs.split(",")}
                     if exclude_langs else None)
    consider_forked_repos = bool(os.getenv("COUNT_STATS_FROM_FORKS"))
    consider_org_repos = bool(os.getenv("COUNT_ORG_REPOS"))
    async with aiohttp.ClientSession() as session:
        s = Stats(user, access_token, session, exclude_repos=exclude_repos,
                  exclude_langs=exclude_langs,
                  consider_forked_repos=consider_forked_repos,
                  consider_org_repos=consider_org_repos)
        await s.get_stats()
        await asyncio.gather(
            generate_languages(s),
            generate_overview(s),
            generate_repos_breakdown(s),
        )


if __name__ == "__main__":
    asyncio.run(main())
