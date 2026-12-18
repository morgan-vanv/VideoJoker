"""Everything the VJ says for the OSRS features, in one place. Edit freely: it's just text.

{curly} bits are filled in by the code with .format(...).
"""

CLAN_NAME = "Ugandans"  # the first clan; each server can pick its own with /setup osrs clan
DINK_SETTINGS_URL = "https://raw.githubusercontent.com/morgan-vanv/VideoJoker/main/osrs/dink-settings.json"

# ---- /osrs register
INVALID_RSN = "🚫 **{rsn}** can't be an OSRS name. Names are 1–12 letters, numbers, spaces, `-` or `_`."
REGISTERED = "✅ **{rsn}** is now one of your accounts."
REGISTERED_DEFAULT = " It's your default."
ALREADY_YOURS = "👍 **{rsn}** is already one of your accounts."
TAKEN = "🚫 **{rsn}** is already registered to {owner}. If that's wrong, ask them to unlink it in `/osrs accounts`."

# ---- the clan question
CLAN_QUESTION = "🏰 Is **{rsn}** joining the clan?"
CLAN_JOIN = "🏰 In game, join the **{clan}** clan chat and apply. A ranked member will take it from there."
CLAN_ALREADY = "🏰 A true Ugandan. Noted. The VJ won't ask again."
CLAN_NO = "🏰 No problem. The door stays open, comrade."

# ---- flexing
FLEX_QUESTION = "💰 Want your drops flexed in {channel}?"
FLEX_YES = "💰 The VJ readies the projector."
DEATHS_QUESTION = "💀 And your deaths? Want them in {channel}, so everyone can point and laugh?"
DEATHS_YES = "💀 Brave. Sit respectfully."
DEATHS_NO = "💀 Your deaths stay between you and the VJ."
FLEX_LATER = "💰 Whenever you're ready: `/osrs flexing`."
FLEX_NOT_SET_UP = "🚧 Flexing isn't set up on this server yet."
FLEX_NO_PERMISSION = "🚫 The VJ needs the **Manage Webhooks** permission in {channel} to run flexing. Ask Morgan."
FLEX_KIT_TITLE = (
    "## 💰 Your flexing kit\nIn RuneLite, open the **Dink** plugin's settings (install it from the Plugin Hub first):"
)
FLEX_KIT_PRIMARY = "**1.** **Primary Webhook URLs**: delete anything already there, then paste:\n```\n{url}\n```"
FLEX_KIT_DEATHS = (
    "**2.** **Death** section: tick **Enable Death**. Then **Webhook Overrides → Death Webhook Override**: paste:"
    "\n```\n{url}\n```Leave the other override boxes empty."
)
FLEX_KIT_NO_DEATHS = (
    "**2.** **Death** section: untick **Enable Death**. And make sure every **Webhook Overrides** box is empty "
    "(the old setup sent deaths elsewhere)."
)
FLEX_KIT_SETTINGS = (
    "**3.** **Advanced → Dynamic Config URL**: replace whatever's there with:\n```\n{url}\n```"
    "That keeps your settings in step with everyone's. Close and reopen the panel, then go get that drop."
)
FLEX_KIT_SECRET = (
    "-# 🤫 The webhook link is a key to the channel: don't share it or post it anywhere. "
    "If it leaks, a VIP can replace it with `/setup osrs-webhook`."
)

# ---- /osrs accounts (with its main / unlink dropdowns) and /osrs whois
NO_ACCOUNTS = "You haven't registered any OSRS accounts yet. Start with `/osrs register`."
NOT_YOURS = "🚫 You don't have **{rsn}** registered. `/osrs accounts` shows what you do have."
NEW_DEFAULT = "⭐ **{rsn}** is now your default."
REMOVED = "🗑️ **{rsn}** is no longer one of your accounts."
WHOIS_NOBODY = "{member} hasn't registered any OSRS accounts."
ACCOUNTS_LEGEND = "⭐ default · 🏰 in the clan"
ACCOUNTS_LEGEND_NO_CLAN = "⭐ default"

# ---- /setup osrs-webhook
ROTATED_PING = "📽️ New flexing link: the old one no longer works. {mentions}: run `/osrs flexing` to get yours."
ROTATED_DONE = "🔄 Done: the old webhook is gone and a fresh one is up. Pinged {count} flexer(s) in {channel}."

# ---- /setup osrs flexing and /setup osrs clan (only VIPs see these)
SETUP_FLEX_ON = (
    "💰 Flexing is on: drops go to {channel}. Members get their kit from `/osrs register` or `/osrs flexing`."
)
SETUP_DEATHS_ON = "💀 Deaths go to {channel}, for anyone who wants theirs shown."
SETUP_FLEX_OFF = (
    "📼 Flexing is off here. Kits people already have still post until their webhook is deleted "
    "(the channel's settings → Integrations → Webhooks)."
)
SETUP_NEEDS_WEBHOOKS = "⚠️ The VJ needs **Manage Webhooks** in {channel} before anyone can get a kit."
SETUP_FLEX_MOVED = (
    "📽️ Moved from {old}: kits people already have still post there. They get the new one with `/osrs flexing`."
)
SETUP_CLAN_ON = "🏰 The clan here is **{clan}** ({count} members on Wise Old Man). `/osrs` shows who's in it."
SETUP_CLAN_OFF = "🏰 No clan here any more: no 🏰 on accounts, and nobody's asked to join."
SETUP_CLAN_NOT_FOUND = (
    "🚫 Wise Old Man has no group **{group}**, or it can't be reached right now. The number is in the group's link: "
    "wiseoldman.net/groups/**7117**."
)
