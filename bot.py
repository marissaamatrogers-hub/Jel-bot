"""Jel translator bot for Discord.

Slash commands:
  /jel <text> [canon_only] [show_key] [private]    English -> Jel
  /english <text> [show_key] [private]             Jel -> English
  /word <word>                                     Look up one word (either language)
  /dictionary [source]                             List known words
  /addword <jel> <english> <meaning>               Elders only: add a tribe word
  /removeword <jel>                                Elders only: remove a tribe word
  /wordoftheday                                    Show today's Jel word
  /setwordoftheday <channel> [hour]                Elders only: post a word every day
  /stopwordoftheday                                Elders only: stop the daily post
"""
import datetime
import json
import os
import random
from pathlib import Path
from zoneinfo import ZoneInfo

import discord
from discord import app_commands
from discord.ext import tasks
from dotenv import load_dotenv

from translator import Dictionary

load_dotenv()
TOKEN = os.getenv("DISCORD_TOKEN")
ELDER_ROLE = os.getenv("ELDER_ROLE", "Elder")
GUILD_ID = os.getenv("GUILD_ID")  # optional: makes commands appear instantly on your server

SWAMP_GREEN = discord.Color.from_rgb(74, 124, 89)
MARK = {"canon": "", "fan": "†", "tribe": "✦"}
LEGEND = "† fan-made word · ✦ Xal-Xeetch tribe word · plain text = no known Jel"

full = Dictionary(include_fan=True)
canon = Dictionary(include_fan=False)

intents = discord.Intents.default()
client = discord.Client(intents=intents)
tree = app_commands.CommandTree(client)


def is_elder(interaction: discord.Interaction) -> bool:
    roles = getattr(interaction.user, "roles", [])
    return any(r.name.lower() == ELDER_ROLE.lower() for r in roles) or interaction.user.guild_permissions.administrator


def key_text(key):
    lines = []
    for item in key:
        original, jel = item[0], item[1]
        src = item[2] if len(item) > 2 else None
        if jel:
            lines.append(f"`{original}` → **{jel}**{MARK.get(src, '')}")
        else:
            lines.append(f"`{original}` → *(no known word)*")
    text = "\n".join(lines)
    return text[:1000] + ("…" if len(text) > 1000 else "")


@tree.command(name="jel", description="Translate English into Jel")
@app_commands.describe(
    text="What to say",
    canon_only="Use only official lore words (skip fan-made ones)",
    show_key="Show a word-by-word breakdown",
    private="Only you see the result",
)
async def jel_cmd(interaction: discord.Interaction, text: str, canon_only: bool = False,
                  show_key: bool = False, private: bool = False):
    d = canon if canon_only else full
    result, key = d.to_jel(text)
    embed = discord.Embed(color=SWAMP_GREEN)
    embed.add_field(name="English", value=text[:1024], inline=False)
    embed.add_field(name="Jel", value=f"**{result[:1000]}**", inline=False)
    if show_key:
        embed.add_field(name="Word by word", value=key_text(key), inline=False)
    embed.set_footer(text=("Canon words only · " if canon_only else "") + LEGEND)
    await interaction.response.send_message(embed=embed, ephemeral=private)


@tree.command(name="english", description="Translate Jel into English")
@app_commands.describe(text="Jel text", show_key="Show a word-by-word breakdown", private="Only you see the result")
async def english_cmd(interaction: discord.Interaction, text: str, show_key: bool = False, private: bool = False):
    result, key = full.to_english(text)
    embed = discord.Embed(color=SWAMP_GREEN)
    embed.add_field(name="Jel", value=text[:1024], inline=False)
    embed.add_field(name="English", value=f"**{result[:1000]}**", inline=False)
    if show_key:
        embed.add_field(name="Word by word", value=key_text(key), inline=False)
    await interaction.response.send_message(embed=embed, ephemeral=private)


SOURCE_LABEL = {"canon": "Official lore", "fan": "Fan-made", "tribe": "Xal-Xeetch tribe word"}


def word_embed(e, title_prefix=""):
    embed = discord.Embed(title=f"{title_prefix}{e['jel']}", description=e["meaning"], color=SWAMP_GREEN)
    if e["english"]:
        embed.add_field(name="English", value=", ".join(e["english"]))
    if e.get("origin"):
        embed.add_field(name="Built from", value=e["origin"], inline=False)
    label = SOURCE_LABEL[e["source"]]
    if e["source"] == "fan":
        label += f" ({e.get('from', 'community')})"
    embed.add_field(name="Source", value=label)
    return embed


@tree.command(name="word", description="Look up a single word in Jel or English")
async def word_cmd(interaction: discord.Interaction, word: str):
    e = full.find(word)
    if not e:
        await interaction.response.send_message(
            f"No Jel known for **{word}**. Elders can add one with `/addword`.", ephemeral=True)
        return
    await interaction.response.send_message(embed=word_embed(e))


@tree.command(name="dictionary", description="List the Jel words the bot knows")
@app_commands.choices(source=[
    app_commands.Choice(name="All", value="all"),
    app_commands.Choice(name="Official lore", value="canon"),
    app_commands.Choice(name="Fan-made", value="fan"),
    app_commands.Choice(name="Tribe words", value="tribe"),
])
async def dictionary_cmd(interaction: discord.Interaction, source: app_commands.Choice[str] = None):
    pick = source.value if source else "all"
    entries = sorted((e for e in full.entries if pick == "all" or e["source"] == pick), key=lambda e: e["jel"].lower())
    lines = [f"**{e['jel']}**{MARK[e['source']]} — {', '.join(e['english']) or e['meaning']}" for e in entries]
    pages, page = [], ""
    for line in lines:
        if len(page) + len(line) > 3900:
            pages.append(page)
            page = ""
        page += line + "\n"
    pages.append(page or "No words yet.")
    embeds = [discord.Embed(title=f"Jel dictionary ({len(entries)} words)" if i == 0 else None,
                            description=p, color=SWAMP_GREEN) for i, p in enumerate(pages[:10])]
    embeds[-1].set_footer(text=LEGEND)
    # Discord caps a message at 6000 characters of embeds, so send one page per message.
    await interaction.response.send_message(embed=embeds[0], ephemeral=True)
    for extra in embeds[1:]:
        await interaction.followup.send(embed=extra, ephemeral=True)


@tree.command(name="addword", description="(Elders) Add or update a Xal-Xeetch tribe word")
@app_commands.describe(jel="The Jel word", english="English meaning(s), comma separated",
                       meaning="Short description", part_of_speech="Use 'verb' so 'I ___' becomes ___-sa")
@app_commands.choices(part_of_speech=[
    app_commands.Choice(name=p, value=p) for p in ("noun", "verb", "adj", "other")
])
async def addword_cmd(interaction: discord.Interaction, jel: str, english: str, meaning: str,
                      part_of_speech: app_commands.Choice[str] = None):
    if not is_elder(interaction):
        await interaction.response.send_message(f"Only members with the **{ELDER_ROLE}** role can add words.", ephemeral=True)
        return
    word, eng = full.add_tribe_word(jel, english, meaning, part_of_speech.value if part_of_speech else "noun")
    canon.reload()
    await interaction.response.send_message(f"Added **{word}** ✦ = {', '.join(eng)}")


@tree.command(name="removeword", description="(Elders) Remove a tribe word")
async def removeword_cmd(interaction: discord.Interaction, jel: str):
    if not is_elder(interaction):
        await interaction.response.send_message(f"Only members with the **{ELDER_ROLE}** role can remove words.", ephemeral=True)
        return
    ok = full.remove_tribe_word(jel)
    canon.reload()
    msg = f"Removed **{jel}**." if ok else f"**{jel}** isn't a tribe word (official and fan words can't be removed here)."
    await interaction.response.send_message(msg, ephemeral=True)



# ---------------------------------------------------------------- word of the day
WOTD_FILE = Path(__file__).parent / "wotd.json"
TZ = ZoneInfo(os.getenv("TIMEZONE", "America/Chicago"))


def wotd_load():
    try:
        with open(WOTD_FILE, encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return {"channel_id": None, "hour": 9, "used": [], "today": None, "date": None}


def wotd_save(data):
    with open(WOTD_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)


def todays_word(data):
    """Picks today's word once per day, never repeating until every word has had a turn."""
    today = datetime.datetime.now(TZ).date().isoformat()
    if data.get("date") == today and data.get("today"):
        e = full.find(data["today"]) or full.jel_to_entry.get(data["today"].lower())
        if e:
            return e, False
    words = [e for e in full.entries if e["source"] != "fan"] or full.entries
    if not words:
        return None, False
    unused = [e for e in words if e["jel"].lower() not in data["used"]]
    if not unused:
        data["used"] = []
        unused = words
    e = random.choice(unused)
    data["used"].append(e["jel"].lower())
    data["today"], data["date"] = e["jel"], today
    wotd_save(data)
    return e, True


def wotd_embed(e):
    embed = word_embed(e, "🌿 Jel word of the day: ")
    first = e["english"][0] if e["english"] else e["jel"]
    embed.set_footer(text=f"Try it: /jel text: ... {first} ...  ·  For tree and tribe!")
    return embed


@tree.command(name="wordoftheday", description="Show today's Jel word")
async def wotd_cmd(interaction: discord.Interaction):
    e, _ = todays_word(wotd_load())
    if not e:
        await interaction.response.send_message("The dictionary is empty, so there's no word today.", ephemeral=True)
        return
    await interaction.response.send_message(embed=wotd_embed(e))


@tree.command(name="setwordoftheday", description="(Elders) Post a Jel word every day in a channel")
@app_commands.describe(channel="Where to post it", hour="Hour to post, 0-23 (default 9 = 9 AM)")
async def set_wotd_cmd(interaction: discord.Interaction, channel: discord.TextChannel,
                       hour: app_commands.Range[int, 0, 23] = 9):
    if not is_elder(interaction):
        await interaction.response.send_message(f"Only members with the **{ELDER_ROLE}** role can do this.", ephemeral=True)
        return
    data = wotd_load()
    data["channel_id"], data["hour"] = channel.id, hour
    data["posted"] = None
    wotd_save(data)
    when = datetime.time(hour).strftime("%I %p").lstrip("0")
    await interaction.response.send_message(
        f"Done. A Jel word of the day will post in {channel.mention} every day at {when}.", ephemeral=True)


@tree.command(name="stopwordoftheday", description="(Elders) Stop the daily Jel word")
async def stop_wotd_cmd(interaction: discord.Interaction):
    if not is_elder(interaction):
        await interaction.response.send_message(f"Only members with the **{ELDER_ROLE}** role can do this.", ephemeral=True)
        return
    data = wotd_load()
    data["channel_id"] = None
    wotd_save(data)
    await interaction.response.send_message("The daily Jel word is turned off.", ephemeral=True)


@tasks.loop(minutes=1)
async def wotd_poster():
    data = wotd_load()
    if not data.get("channel_id"):
        return
    now = datetime.datetime.now(TZ)
    today = now.date().isoformat()
    if data.get("posted") == today or now.hour < data.get("hour", 9):
        return
    channel = client.get_channel(data["channel_id"])
    if channel is None:
        return
    e, _ = todays_word(data)
    if not e:
        return
    await channel.send(embed=wotd_embed(e))
    data["posted"] = today
    wotd_save(data)


@wotd_poster.before_loop
async def before_wotd():
    await client.wait_until_ready()

@client.event
async def on_ready():
    if not wotd_poster.is_running():
        wotd_poster.start()
    if GUILD_ID:
        guild = discord.Object(id=int(GUILD_ID))
        tree.copy_global_to(guild=guild)
        await tree.sync(guild=guild)
    else:
        await tree.sync()
    print(f"Logged in as {client.user}. For tree and tribe!")


if __name__ == "__main__":
    if not TOKEN:
        raise SystemExit("Missing DISCORD_TOKEN. Copy .env.example to .env and paste your bot token in.")
    client.run(TOKEN)
