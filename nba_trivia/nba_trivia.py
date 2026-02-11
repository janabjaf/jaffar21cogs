from __future__ import annotations

import asyncio
import json
import random
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import aiohttp
from redbot.core import commands
from redbot.core.bot import Red
from redbot.core.config import Config

DATA_DIR = Path(__file__).parent / "data"
DATA_PATH = DATA_DIR / "dataset.json"
META_PATH = DATA_DIR / "meta.json"

# Default dataset sources (public, no-auth). Can be replaced by updating source URL via config later.
# Players: community-maintained dataset with headshots in JSON format (best-effort)
DEFAULT_DATASET_URL = (
    "https://raw.githubusercontent.com/bttmly/nba/master/data/players.json"
)

# Team logo base (ESPN CDN is stable for team ids; we store direct logo URLs in our local dataset)
# We'll build team dataset locally (current + classic/old) with logo URLs.

ANSWER_NORMALIZE_RE = re.compile(r"[^a-z0-9]+")


def _norm_answer(text: str) -> str:
    text = text.strip().lower()
    text = ANSWER_NORMALIZE_RE.sub(" ", text)
    return " ".join(text.split())


def _aliases_for_team(team_name: str) -> List[str]:
    # Add common short aliases.
    n = team_name.lower()
    aliases = {team_name}
    if "los angeles" in n:
        aliases.add(team_name.replace("Los Angeles", "LA"))
        aliases.add(team_name.replace("Los Angeles", "L.A."))
    if "new york" in n:
        aliases.add(team_name.replace("New York", "NY"))
    if "oklahoma city" in n:
        aliases.add(team_name.replace("Oklahoma City", "OKC"))
    if "san antonio" in n:
        aliases.add(team_name.replace("San Antonio", "SA"))
    if "golden state" in n:
        aliases.add(team_name.replace("Golden State", "GS"))
        aliases.add(team_name.replace("Golden State", "GSW"))
    return list(aliases)


@dataclass
class TriviaItem:
    kind: str  # "team" or "player"
    prompt: str
    image_url: str
    answers: List[str]


class NBATrivia(commands.Cog):
    """NBA picture trivia (teams and players)."""

    def __init__(self, bot: Red):
        self.bot = bot
        self._channel_tasks: Dict[int, asyncio.Task] = {}

        DATA_DIR.mkdir(parents=True, exist_ok=True)
        self.config = Config.get_conf(self, identifier=621348987123, force_registration=True)
        self.config.register_global(dataset_url=DEFAULT_DATASET_URL)

    # ---------------------- Dataset management ----------------------

    async def _fetch_json(self, url: str) -> Any:
        timeout = aiohttp.ClientTimeout(total=30)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.get(url) as resp:
                resp.raise_for_status()
                return await resp.json()

    def _load_local_dataset(self) -> Dict[str, Any]:
        if DATA_PATH.exists():
            return json.loads(DATA_PATH.read_text(encoding="utf-8"))
        return {"players": [], "teams": []}

    def _save_local_dataset(self, data: Dict[str, Any]) -> None:
        DATA_PATH.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    def _save_meta(self, meta: Dict[str, Any]) -> None:
        META_PATH.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")

    def _build_teams_dataset(self) -> List[Dict[str, Any]]:
        # Includes current and historic/old team names.
        # Logos: use a stable, direct image URL list. For classic/relocated teams, we still use a representative logo.
        # NOTE: These URLs are best-effort and can be updated via [p]nbaupdate if needed.
        teams: List[Tuple[str, str]] = [
            ("Atlanta Hawks", "https://a.espncdn.com/i/teamlogos/nba/500/atl.png"),
            ("Boston Celtics", "https://a.espncdn.com/i/teamlogos/nba/500/bos.png"),
            ("Brooklyn Nets", "https://a.espncdn.com/i/teamlogos/nba/500/bkn.png"),
            ("Charlotte Hornets", "https://a.espncdn.com/i/teamlogos/nba/500/cha.png"),
            ("Chicago Bulls", "https://a.espncdn.com/i/teamlogos/nba/500/chi.png"),
            ("Cleveland Cavaliers", "https://a.espncdn.com/i/teamlogos/nba/500/cle.png"),
            ("Dallas Mavericks", "https://a.espncdn.com/i/teamlogos/nba/500/dal.png"),
            ("Denver Nuggets", "https://a.espncdn.com/i/teamlogos/nba/500/den.png"),
            ("Detroit Pistons", "https://a.espncdn.com/i/teamlogos/nba/500/det.png"),
            ("Golden State Warriors", "https://a.espncdn.com/i/teamlogos/nba/500/gs.png"),
            ("Houston Rockets", "https://a.espncdn.com/i/teamlogos/nba/500/hou.png"),
            ("Indiana Pacers", "https://a.espncdn.com/i/teamlogos/nba/500/ind.png"),
            ("LA Clippers", "https://a.espncdn.com/i/teamlogos/nba/500/lac.png"),
            ("Los Angeles Lakers", "https://a.espncdn.com/i/teamlogos/nba/500/lal.png"),
            ("Memphis Grizzlies", "https://a.espncdn.com/i/teamlogos/nba/500/mem.png"),
            ("Miami Heat", "https://a.espncdn.com/i/teamlogos/nba/500/mia.png"),
            ("Milwaukee Bucks", "https://a.espncdn.com/i/teamlogos/nba/500/mil.png"),
            ("Minnesota Timberwolves", "https://a.espncdn.com/i/teamlogos/nba/500/min.png"),
            ("New Orleans Pelicans", "https://a.espncdn.com/i/teamlogos/nba/500/no.png"),
            ("New York Knicks", "https://a.espncdn.com/i/teamlogos/nba/500/ny.png"),
            ("Oklahoma City Thunder", "https://a.espncdn.com/i/teamlogos/nba/500/okc.png"),
            ("Orlando Magic", "https://a.espncdn.com/i/teamlogos/nba/500/orl.png"),
            ("Philadelphia 76ers", "https://a.espncdn.com/i/teamlogos/nba/500/phi.png"),
            ("Phoenix Suns", "https://a.espncdn.com/i/teamlogos/nba/500/phx.png"),
            ("Portland Trail Blazers", "https://a.espncdn.com/i/teamlogos/nba/500/por.png"),
            ("Sacramento Kings", "https://a.espncdn.com/i/teamlogos/nba/500/sac.png"),
            ("San Antonio Spurs", "https://a.espncdn.com/i/teamlogos/nba/500/sa.png"),
            ("Toronto Raptors", "https://a.espncdn.com/i/teamlogos/nba/500/tor.png"),
            ("Utah Jazz", "https://a.espncdn.com/i/teamlogos/nba/500/utah.png"),
            ("Washington Wizards", "https://a.espncdn.com/i/teamlogos/nba/500/wsh.png"),
            # Historic/old names (best-effort logos)
            ("Seattle SuperSonics", "https://upload.wikimedia.org/wikipedia/en/2/2a/Seattle_SuperSonics_logo.svg"),
            ("Vancouver Grizzlies", "https://upload.wikimedia.org/wikipedia/en/9/95/Vancouver_Grizzlies_logo.svg"),
            ("New Jersey Nets", "https://upload.wikimedia.org/wikipedia/en/4/4b/New_Jersey_Nets_logo.svg"),
            ("Charlotte Bobcats", "https://upload.wikimedia.org/wikipedia/en/1/1a/Charlotte_Bobcats_logo.svg"),
            ("New Orleans Hornets", "https://upload.wikimedia.org/wikipedia/en/0/02/New_Orleans_Hornets_logo.svg"),
            ("New Orleans/Oklahoma City Hornets", "https://upload.wikimedia.org/wikipedia/en/0/02/New_Orleans_Hornets_logo.svg"),
            ("Washington Bullets", "https://upload.wikimedia.org/wikipedia/en/8/82/Washington_Bullets_logo.svg"),
            ("New Orleans Jazz", "https://upload.wikimedia.org/wikipedia/en/5/51/Utah_Jazz_logo.svg"),
            ("San Diego Clippers", "https://upload.wikimedia.org/wikipedia/en/3/3c/Los_Angeles_Clippers_logo.svg"),
            ("Buffalo Braves", "https://upload.wikimedia.org/wikipedia/en/6/62/Buffalo_Braves_logo.svg"),
            ("Kansas City Kings", "https://upload.wikimedia.org/wikipedia/en/c/c7/SacramentoKings.svg"),
            ("Cincinnati Royals", "https://upload.wikimedia.org/wikipedia/en/0/01/SacramentoKings.svg"),
        ]

        out: List[Dict[str, Any]] = []
        for name, logo in teams:
            answers = [_norm_answer(a) for a in _aliases_for_team(name)]
            out.append({"name": name, "logo": logo, "answers": answers})
        return out

    async def _build_players_dataset(self, players_raw: Any) -> List[Dict[str, Any]]:
        # Convert upstream players into local format with headshot URL.
        # Upstream: bttmly/nba players.json has fields like firstName/lastName and sometimes personId.
        # We'll create headshot URL using NBA CDN pattern when possible; otherwise skip.
        out: List[Dict[str, Any]] = []
        if not isinstance(players_raw, list):
            return out

        for p in players_raw:
            if not isinstance(p, dict):
                continue

            first = str(p.get("firstName") or "").strip()
            last = str(p.get("lastName") or "").strip()
            if not first or not last:
                continue

            full = f"{first} {last}".strip()
            # Many datasets include "personId" or "playerId". We'll try common keys.
            pid = p.get("personId") or p.get("playerId") or p.get("id")
            if pid is None:
                continue

            pid_str = str(pid).strip()
            if not pid_str.isdigit():
                continue

            # NBA headshot CDN (best-effort). If this fails, users can run nbaupdate again after source changes.
            headshot = f"https://cdn.nba.com/headshots/nba/latest/1040x760/{pid_str}.png"

            answers = {_norm_answer(full)}
            # Add common nickname-style variants
            answers.add(_norm_answer(f"{first} {last}"))
            out.append({"name": full, "personId": int(pid_str), "image": headshot, "answers": sorted(list(answers))})

        # Ensure we have plenty; shuffle and keep all.
        return out

    async def _ensure_dataset(self) -> Dict[str, Any]:
        data = self._load_local_dataset()
        if data.get("teams") and data.get("players") and len(data.get("players", [])) >= 500:
            return data

        # Build initial dataset.
        teams = self._build_teams_dataset()
        dataset_url = await self.config.dataset_url()
        players_raw = await self._fetch_json(dataset_url)
        players = await self._build_players_dataset(players_raw)

        data = {"teams": teams, "players": players}
        self._save_local_dataset(data)
        self._save_meta({"source": dataset_url})
        return data

    # ---------------------- Game engine ----------------------

    async def _run_game(self, ctx: commands.Context, mode: str) -> None:
        channel_id = ctx.channel.id

        try:
            dataset = await self._ensure_dataset()
        except Exception:
            await ctx.send("Failed to load dataset. Try again later or run nbaupdate.")
            return

        items: List[TriviaItem] = []
        if mode == "teams":
            for t in dataset.get("teams", []):
                items.append(
                    TriviaItem(
                        kind="team",
                        prompt="Which team is this?",
                        image_url=str(t.get("logo")),
                        answers=list(t.get("answers") or [_norm_answer(str(t.get("name", "")))]),
                    )
                )
        else:
            for p in dataset.get("players", []):
                items.append(
                    TriviaItem(
                        kind="player",
                        prompt="Who is this player?",
                        image_url=str(p.get("image")),
                        answers=list(p.get("answers") or [_norm_answer(str(p.get("name", "")))]),
                    )
                )

        # Shuffle and loop indefinitely until stopped.
        random.shuffle(items)

        def check(m):
            if m.channel.id != channel_id:
                return False
            if m.author.bot:
                return False
            content = _norm_answer(m.content)
            return content

        idx = 0
        score: Dict[int, int] = {}

        await ctx.send(
            f"NBA trivia started ({mode}). You have 15 seconds per question. Use {ctx.clean_prefix}nbastop to stop."
        )

        while True:
            item = items[idx % len(items)]
            idx += 1

            embed = None
            try:
                import discord

                embed = discord.Embed(title="NBA Trivia", description=item.prompt)
                embed.set_image(url=item.image_url)
                embed.set_footer(text="Type the answer in chat")
            except Exception:
                embed = None

            if embed is not None:
                await ctx.send(embed=embed)
            else:
                await ctx.send(f"{item.prompt}\n{item.image_url}")

            winner_id: Optional[int] = None

            try:
                while True:
                    msg = await self.bot.wait_for("message", check=check, timeout=15)
                    content = _norm_answer(msg.content)
                    if content in item.answers:
                        winner_id = msg.author.id
                        score[winner_id] = score.get(winner_id, 0) + 1
                        await ctx.send(f"Correct: {msg.author.mention} (+1)")
                        break
            except asyncio.TimeoutError:
                await ctx.send("Time! Moving on...")

            # Immediately continue to next question after correct answer OR timeout.
            await asyncio.sleep(0.8)

    def _start_channel_game(self, ctx: commands.Context, mode: str) -> None:
        channel_id = ctx.channel.id
        existing = self._channel_tasks.get(channel_id)
        if existing and not existing.done():
            raise RuntimeError("A game is already running in this channel.")

        task = asyncio.create_task(self._run_game(ctx, mode))
        self._channel_tasks[channel_id] = task

        def _done_callback(t: asyncio.Task) -> None:
            self._channel_tasks.pop(channel_id, None)

        task.add_done_callback(_done_callback)

    # ---------------------- Commands ----------------------

    @commands.command(name="nbateams")
    async def cmd_nbateams(self, ctx: commands.Context):
        """Start team logo trivia."""
        try:
            self._start_channel_game(ctx, "teams")
        except RuntimeError as e:
            await ctx.send(str(e))

    @commands.command(name="nbaplayers")
    async def cmd_nbaplayers(self, ctx: commands.Context):
        """Start player picture trivia."""
        try:
            self._start_channel_game(ctx, "players")
        except RuntimeError as e:
            await ctx.send(str(e))

    @commands.command(name="nbastop")
    async def cmd_nbastop(self, ctx: commands.Context):
        """Stop trivia in this channel."""
        channel_id = ctx.channel.id
        task = self._channel_tasks.get(channel_id)
        if not task or task.done():
            await ctx.send("No active trivia game in this channel.")
            return
        task.cancel()
        await ctx.send("Stopped NBA trivia in this channel.")

    @commands.command(name="nbaupdate")
    @commands.is_owner()
    async def cmd_nbaupdate(self, ctx: commands.Context):
        """Update the local dataset from the upstream source."""
        await ctx.send("Updating dataset... this may take a bit.")
        try:
            dataset_url = await self.config.dataset_url()
            teams = self._build_teams_dataset()
            players_raw = await self._fetch_json(dataset_url)
            players = await self._build_players_dataset(players_raw)

            data = {"teams": teams, "players": players}
            self._save_local_dataset(data)
            self._save_meta({"source": dataset_url})

            await ctx.send(f"Update complete. Teams: {len(teams)}. Players: {len(players)}.")
        except Exception:
            await ctx.send("Update failed. Try again later.")

    @commands.command(name="nbaseturl")
    @commands.is_owner()
    async def cmd_nbaseturl(self, ctx: commands.Context, url: str):
        """Set the upstream dataset URL used by nbaupdate."""
        await self.config.dataset_url.set(url)
        await ctx.send("Dataset URL updated. Run nbaupdate to refresh local data.")
