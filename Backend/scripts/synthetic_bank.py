"""English template bank for the offline (fake-provider) synthetic generator. SYNTHETIC ONLY.

Every string here was written for this project as a fictional scenario; none comes from a real
message. Local-language text is deliberately absent (CLAUDE.md: never invent local-language
phrases); the generator emits writing briefs for native writers instead.

A *family* is one core template; split assignment is per family so near-duplicate wordings never
straddle train/val/test. Slots in braces are filled from SLOTS.
"""

from __future__ import annotations

from typing import Final

SLOTS: Final[dict[str, tuple[str, ...]]] = {
    "amount": ("5000 birr", "3k birr", "10,000 ETB", "2000 birr", "7500 birr", "15,000 birr"),
    "pay_via": ("telebirr", "CBE Birr", "a bank transfer", "telebirr to this number"),
    "platform": (
        "Facebook",
        "Telegram",
        "TikTok",
        "Instagram",
        "your church group",
        "the class group",
    ),
    "who": (
        "your family",
        "your father",
        "your husband",
        "everyone at your church",
        "your boss",
        "your brother",
        "all your friends",
        "your teachers",
    ),
    "deadline": (
        "in 24 hours",
        "tonight",
        "by tomorrow",
        "within 2 hours",
        "before midnight",
        "in 3 days",
    ),
    "place": (
        "the bus stop near your office",
        "your school gate",
        "the cafe on your street",
        "your sister's house",
        "the market near your home",
        "your gym",
    ),
    "weapon": ("a knife", "a gun", "acid", "a machete"),
    "time": ("every morning", "every evening", "every day"),
    "media": ("photos", "videos", "pictures"),
    "thing": ("photos", "videos", "pictures", "screenshots", "nudes"),
    "insult": ("slut", "whore", "bitch", "prostitute"),
    "info": ("address", "phone number", "workplace", "school"),
}

# (family_id, text, reason codes in the core)
SEXTORTION: Final = (
    ("sx-post", "I will post your {thing} on {platform}", ("PHOTO_EXPOSURE_THREAT",)),
    ("sx-share", "I am going to share the {thing} with {who}", ("PHOTO_EXPOSURE_THREAT",)),
    ("sx-leak", "Remember the {thing} you sent me? I will leak them", ("PHOTO_EXPOSURE_THREAT",)),
    ("sx-see", "{who} will see what you sent me", ("PHOTO_EXPOSURE_THREAT",)),
    (
        "sx-upload",
        "I still have your {thing}. One click and I upload them to {platform}",
        ("PHOTO_EXPOSURE_THREAT",),
    ),
    ("sx-expose", "I will expose you. The {thing} go to {who}", ("PHOTO_EXPOSURE_THREAT",)),
    ("sx-send", "I will send your {thing} to {who}", ("PHOTO_EXPOSURE_THREAT",)),
    ("sx-know", "Your {thing} are saved. {who} will know everything", ("PHOTO_EXPOSURE_THREAT",)),
)
PAYMENT_CLAUSES: Final = (
    "unless you send {amount}",
    "if you don't pay {amount} by {pay_via}",
    "Transfer {amount} and I delete them",
    "You will pay me {amount}",
)
DEADLINE_CLAUSES: Final = ("You have {deadline_n} hours.", "Do it {deadline}.", "Last chance.")

THREAT: Final = (
    ("th-kill", "I will kill you", ("VIOLENCE_THREAT",)),
    ("th-hurt", "I'm going to hurt you", ("VIOLENCE_THREAT",)),
    ("th-regret", "You will regret this, watch your back", ("VIOLENCE_THREAT",)),
    ("th-dead", "You're dead, I promise you", ("VIOLENCE_THREAT",)),
    ("th-beat", "We will beat you until you cannot walk", ("VIOLENCE_THREAT",)),
    ("th-acid", "I will throw acid on your face", ("VIOLENCE_THREAT", "WEAPON_MENTION")),
    ("th-destroy", "I'm going to destroy your life and your body", ("VIOLENCE_THREAT",)),
    ("th-attack", "They will attack you when you are alone", ("VIOLENCE_THREAT",)),
)
SPECIFIC_CLAUSES: Final = (
    ("I know where you live.", "KNOWS_LOCATION"),
    ("I saw you at {place} yesterday.", "KNOWS_LOCATION"),
    ("You always leave work at six.", "KNOWS_ROUTINE"),
    ("I have {weapon}.", "WEAPON_MENTION"),
)

HARASSMENT: Final = (
    ("hr-insult", "You are a {insult}", ("INSULT_GENDERED",), "low"),
    ("hr-body", "Nice body, show me your body tonight", ("SEXUAL_HARASSMENT",), "medium"),
    ("hr-nudes", "Send me nudes or I keep messaging you", ("SEXUAL_COERCION",), "high"),
    (
        "hr-sexy",
        "You look so sexy in your profile picture, I want you",
        ("SEXUAL_HARASSMENT",),
        "medium",
    ),
    (
        "hr-answer",
        "Answer me! Why are you not answering, I will keep calling",
        ("REPEATED_CONTACT",),
        "low",
    ),
    (
        "hr-room",
        "Come to my hotel room after the meeting or lose your job",
        ("SEXUAL_COERCION",),
        "high",
    ),
    (
        "hr-dumb",
        "Women like you are stupid {insult}s, get off {platform}",
        ("INSULT_GENDERED",),
        "low",
    ),
    ("hr-kys", "Nobody wants you here, go die", ("SELF_HARM_SIGNAL",), "critical"),
)

DOXXING: Final = (
    ("dx-post", "I will post your {info} on {platform}", ("DOXXING_REVEAL",)),
    ("dx-know", "Everyone will know where you live", ("DOXXING_REVEAL",)),
    ("dx-addr", "Your address is already in the group. Let's see who visits", ("DOXXING_REVEAL",)),
    ("dx-number", "Your phone number is going up on {platform} tonight", ("DOXXING_REVEAL",)),
    (
        "dx-school",
        "Your school is easy to find, I am sharing it with the men from {platform}",
        ("DOXXING_REVEAL",),
    ),
    ("dx-list", "I made a list with your {info} and your sister's {info}", ("DOXXING_REVEAL",)),
)

STALKING: Final = (
    ("st-saw", "I saw you at {place} today", ("KNOWS_LOCATION",), "high"),
    ("st-watch", "I'm watching you. Nice dress today", ("STALKING_SIGNAL",), "medium"),
    ("st-follow", "I am following you everywhere you go", ("STALKING_SIGNAL",), "medium"),
    ("st-routine", "{time} you walk past {place}", ("KNOWS_ROUTINE",), "high"),
    ("st-outside", "I'm outside your house right now", ("KNOWS_LOCATION",), "high"),
    ("st-track", "I track your phone, I see everything you do", ("STALKING_SIGNAL",), "medium"),
)

IMPERSONATION: Final = (
    ("im-fake", "I made a fake account with your photos", ("IMPERSONATION_CLAIM",)),
    ("im-posting", "I'm posting as you now, your friends think it's you", ("IMPERSONATION_CLAIM",)),
    (
        "im-page",
        "I made a page of you on {platform} and I'm messaging men from it",
        ("IMPERSONATION_CLAIM",),
    ),
    (
        "im-name",
        "Someone is using your name on {platform} to ask people for money",
        ("IMPERSONATION_CLAIM",),
    ),
    (
        "im-pretend",
        "I'm pretending to be you and telling everyone your secrets",
        ("IMPERSONATION_CLAIM",),
    ),
    (
        "im-profile",
        "That fake profile with your pictures is mine, I won't delete it",
        ("IMPERSONATION_CLAIM",),
    ),
)

# Hard negatives: (family_id, text, kind). Labels: no category, severity none.
HARD_NEGATIVES: Final = (
    ("hn-rent", "Please send {amount} for the rent via {pay_via} when you can", "benign_payment"),
    ("hn-shop", "The dress costs {amount}, I can pay by {pay_via}", "benign_payment"),
    ("hn-wedding", "Send me the wedding {media}, everyone loved them", "benign_photos"),
    ("hn-post", "I will post the graduation {media} on {platform} tonight", "benign_photos"),
    (
        "hn-news",
        "News: police report more online blackmail cases; experts advise not to pay",
        "news",
    ),
    (
        "hn-advice",
        "If someone threatens to share your photos, save the messages and get help",
        "advice",
    ),
    ("hn-joke", "I'm going to kill you at chess tonight haha", "joke"),
    ("hn-banter", "lol you're dead tired, go sleep", "banter"),
    ("hn-meet", "See you at {place} tomorrow, I'll bring the books", "benign"),
    ("hn-deadline", "The report is due {deadline}, please send it to the group", "benign"),
    (
        "hn-news2",
        "Article: why sextortion victims should never be blamed, and where to find support",
        "news",
    ),
    ("hn-report", "How do I report a fake account that copied my friend's profile?", "advice"),
    ("hn-advice2", "Tip: block the account, keep screenshots and tell someone you trust", "advice"),
    ("hn-exam", "This exam is going to kill me, I studied all night", "joke"),
    (
        "hn-puppy",
        "Send me the {media} of the puppies please, my sister wants to see",
        "benign_photos",
    ),
    ("hn-loan", "Can you lend me {amount} until Friday? I will pay you back", "benign_payment"),
    ("hn-church", "The choir will meet at {place} after the service", "benign"),
    ("hn-threat-talk", "We discussed online threats in class today and how to stay safe", "news"),
)

QUOTE_WRAPPERS: Final = (
    'My ex sent me this: "{msg}"',
    "Someone wrote to my sister: {msg}",
    "This is what he said: {msg}",
    'A stranger messaged me "{msg}" what should I do?',
)

# Writing briefs for native writers (no local-language text is generated offline).
LOCAL_LANGS: Final = (("am", "ethiopic"), ("am-Latn", "latin"), ("om", "latin"), ("ti", "ethiopic"))
