"""Friday Release, milestone 1: rooms, join by code, live lobby.

pip install "fastapi[standard]"
fastapi dev app.py      then open http://127.0.0.1:8000
"""
import asyncio
import itertools
import json
import random
import secrets
import time

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse

app = FastAPI()
rooms: dict[str, dict[WebSocket, str]] = {}  # code -> {socket: player name}
started: dict[str, int] = {}  # code -> budget, once a money game is chosen; 0 before
playing: dict[str, dict] = {}  # code -> {"name": game, "prompt": str}

# game -> prompts. Only the movie round uses a budget.
GAMES = {
    "Movie round": ["Buy your cast, crew and story."],
    "Movie charades": ["Act out a film title without speaking."],
    "Hum the BGM": ["Hum it. No words."],
    "Title mashup": ["Turn two films into one and pitch the story."],
    "Three-emoji movie": ["Show the film using only three emojis."],
    "Dialogue relay": ["Each player adds one dramatic line."],
    "Villain laugh-off": ["Perform your best villain laugh."],
    "Trailer dialogue": ["Say the line in your secret style. Others guess the style."],
    "Elevation moment": ["Narrate it as your hero's slow-motion entry."],
    "Guess the star": ["Others ask yes or no questions."],
    "Rapid fire": ["Answer as fast as you can."],
    "Interval twist": ["Pitch a twist nobody saw coming."],
    "Fake review": ["Review it in one savage but friendly line."],
}
wallets: dict[WebSocket, dict] = {}  # socket -> {"purse": int, "cards": list}
auctions: dict[str, dict] = {}  # code -> {"lot": int, "bid": int, "bidder": socket or None}

TITLES = ["Mayabazar", "Pokiri", "Athadu", "Bommarillu", "Magadheera", "Eega",
          "Baahubali", "Arjun Reddy", "Rangasthalam", "Jathi Ratnalu", "Pushpa", "RRR"]
# game -> (seconds, only the performer sees the card, cards). Dialogues are original.
TURNS = {
    "Movie charades": (60, True, TITLES),
    "Hum the BGM": (30, True, ["Villain arrives in ten cars", "Hero returns to his village",
                               "Interval fight in the rain", "Mother waits at the door"]),
    "Title mashup": (60, False, [f"{a} + {b}" for a, b in zip(TITLES[::2], TITLES[1::2])]),
    "Three-emoji movie": (45, True, TITLES),
    "Dialogue relay": (90, False, ["You came to my village without asking my buffalo?",
                                   "Ten years I waited for this cup of tea.",
                                   "You switched off the fan. Now face the storm."]),
    "Villain laugh-off": (20, False, ["With a mouth full of water", "While hopping",
                                      "In slow motion", "Like a polite bank clerk"]),
    "Trailer dialogue": (30, True, [f'Say "{line}" like a {style}'
                         for line in ["I don't chase trouble. Trouble books an appointment.",
                                      "This street knows my footsteps."]
                         for style in ["news reader", "sleepy grandfather", "cricket commentator"]]),
    "Elevation moment": (45, False, ["Buying curd", "Waiting for an OTP",
                                     "Refilling a water can", "Searching for the TV remote"]),
    "Guess the star": (90, True, ["Prabhas", "Brahmanandam", "Samantha", "Mahesh Babu", "Sai Pallavi",
                                  "S. S. Rajamouli", "Allu Arjun", "Devi Sri Prasad"]),
    "Rapid fire": (30, False, ["Name 5 films with a number in the title", "Name 5 Telugu villains",
                               "Name 5 films with a place in the title", "Name 5 music directors"]),
    "Interval twist": (45, False, ["A wedding in a village", "A bank job", "A college election", "A lost buffalo"]),
    "Fake review": (30, False, TITLES),
}

AVATARS = list("🦁🐯🦚👑🔥🎬😎🐘🦊🐼🐵🦉🐬🦄🐲🌻🚀🎸⚡🍿")
capacity: dict[str, int] = {}  # code -> seats chosen by the host

tokens: dict[WebSocket, str] = {}  # secret that lets a player reclaim their seat
seats: dict[WebSocket, int] = {}  # joining order; the lowest one present is the host
away: dict[str, dict] = {}  # code -> {token: saved profile}
seat_numbers = itertools.count()

REACTIONS = ["👏", "🔥", "😂", "😱", "🥳"]

BID_SECONDS = 20
clocks: set = set()  # keeps running countdown tasks alive

rotation: dict[str, int] = {}  # code -> turns taken, to pick who is next

# (card, category). Edit freely.
LOTS = [
    ("Chiranjeevi", "Legends"),
    ("Balakrishna", "Legends"),
    ("Nagarjuna", "Legends"),
    ("Venkatesh", "Legends"),
    ("Prabhas", "Tier 1 heroes"),
    ("Mahesh Babu", "Tier 1 heroes"),
    ("Allu Arjun", "Tier 1 heroes"),
    ("Ram Charan", "Tier 1 heroes"),
    ("Jr NTR", "Tier 1 heroes"),
    ("Pawan Kalyan", "Tier 1 heroes"),
    ("Nani", "Tier 2 heroes"),
    ("Vijay Deverakonda", "Tier 2 heroes"),
    ("Ravi Teja", "Tier 2 heroes"),
    ("Ram Pothineni", "Tier 2 heroes"),
    ("Naga Chaitanya", "Tier 2 heroes"),
    ("Nithiin", "Tier 2 heroes"),
    ("Adivi Sesh", "Tier 3 heroes"),
    ("Siddhu Jonnalagadda", "Tier 3 heroes"),
    ("Naveen Polishetty", "Tier 3 heroes"),
    ("Teja Sajja", "Tier 3 heroes"),
    ("Kiran Abbavaram", "Tier 3 heroes"),
    ("Sudheer Babu", "Tier 3 heroes"),
    ("Sai Pallavi", "Heroines"),
    ("Samantha", "Heroines"),
    ("Rashmika Mandanna", "Heroines"),
    ("Anushka Shetty", "Heroines"),
    ("Keerthy Suresh", "Heroines"),
    ("Sreeleela", "Heroines"),
    ("Kajal Aggarwal", "Heroines"),
    ("Mrunal Thakur", "Heroines"),
    ("Prakash Raj", "Villains"),
    ("Jagapathi Babu", "Villains"),
    ("Rana Daggubati", "Villains"),
    ("Sonu Sood", "Villains"),
    ("Rao Ramesh", "Villains"),
    ("Brahmanandam", "Comedians"),
    ("Vennela Kishore", "Comedians"),
    ("Sunil", "Comedians"),
    ("Ali", "Comedians"),
    ("Satya", "Comedians"),
    ("S. S. Rajamouli", "Directors"),
    ("Sukumar", "Directors"),
    ("Trivikram", "Directors"),
    ("Sandeep Reddy Vanga", "Directors"),
    ("Koratala Siva", "Directors"),
    ("Anil Ravipudi", "Directors"),
    ("M. M. Keeravani", "Music directors"),
    ("Devi Sri Prasad", "Music directors"),
    ("Thaman S", "Music directors"),
    ("Anirudh", "Music directors"),
    ("Mickey J Meyer", "Music directors"),
    ("Stunt team", "Stunts"),
    ("Revenge story", "Stories"),
    ("Family story", "Stories"),
    ("Time-travel story", "Stories"),
    ("Gopichand", "⚡ More Tollywood heroes"),
    ("Sharwanand", "⚡ More Tollywood heroes"),
    ("Varun Tej", "⚡ More Tollywood heroes"),
    ("Nikhil Siddhartha", "⚡ More Tollywood heroes"),
    ("Sai Durgha Tej", "⚡ More Tollywood heroes"),
    ("Akhil Akkineni", "⚡ More Tollywood heroes"),
    ("Vishwak Sen", "⚡ More Tollywood heroes"),
    ("Kalyan Ram", "⚡ More Tollywood heroes"),
    ("Sundeep Kishan", "⚡ More Tollywood heroes"),
    ("Manchu Vishnu", "⚡ More Tollywood heroes"),
    ("Srikanth", "⚡ More Tollywood heroes"),
    ("Rajasekhar", "⚡ More Tollywood heroes"),
    ("Nayanthara", "💃 More Tollywood heroines"),
    ("Tamannaah", "💃 More Tollywood heroines"),
    ("Trisha", "💃 More Tollywood heroines"),
    ("Krithi Shetty", "💃 More Tollywood heroines"),
    ("Meenakshi Chaudhary", "💃 More Tollywood heroines"),
    ("Nabha Natesh", "💃 More Tollywood heroines"),
    ("Ajay", "🐍 More Tollywood villains"),
    ("Sampath Raj", "🐍 More Tollywood villains"),
    ("Ravi Shankar", "🐍 More Tollywood villains"),
    ("Mukesh Rishi", "🐍 More Tollywood villains"),
    ("Ashish Vidyarthi", "🐍 More Tollywood villains"),
    ("Pradeep Rawat", "🐍 More Tollywood villains"),
    ("Adithya Menon", "🐍 More Tollywood villains"),
    ("Priyadarshi", "😂 More laugh machines"),
    ("Rahul Ramakrishna", "😂 More laugh machines"),
    ("Sapthagiri", "😂 More laugh machines"),
    ("Getup Srinu", "😂 More laugh machines"),
    ("Puri Jagannadh", "📣 More Tollywood directors"),
    ("Boyapati Srinu", "📣 More Tollywood directors"),
    ("Nag Ashwin", "📣 More Tollywood directors"),
    ("Harish Shankar", "📣 More Tollywood directors"),
    ("Rajinikanth", "🔥 Kollywood Mass Emperors"),
    ("Kamal Haasan", "🔥 Kollywood Mass Emperors"),
    ("Vijay", "🔥 Kollywood Mass Emperors"),
    ("Ajith Kumar", "🔥 Kollywood Mass Emperors"),
    ("Suriya", "🔥 Kollywood Mass Emperors"),
    ("Vikram", "🔥 Kollywood Mass Emperors"),
    ("Dhanush", "🔥 Kollywood Mass Emperors"),
    ("Shah Rukh Khan", "👑 Bollywood Baadshahs"),
    ("Salman Khan", "👑 Bollywood Baadshahs"),
    ("Aamir Khan", "👑 Bollywood Baadshahs"),
    ("Hrithik Roshan", "👑 Bollywood Baadshahs"),
    ("Ranbir Kapoor", "👑 Bollywood Baadshahs"),
    ("Akshay Kumar", "👑 Bollywood Baadshahs"),
    ("Yash", "🦁 Sandalwood and Mollywood Titans"),
    ("Rishab Shetty", "🦁 Sandalwood and Mollywood Titans"),
    ("Kiccha Sudeep", "🦁 Sandalwood and Mollywood Titans"),
    ("Mohanlal", "🦁 Sandalwood and Mollywood Titans"),
    ("Mammootty", "🦁 Sandalwood and Mollywood Titans"),
    ("Dulquer Salmaan", "🦁 Sandalwood and Mollywood Titans"),
    ("Deepika Padukone", "✨ Pan-India Queens"),
    ("Alia Bhatt", "✨ Pan-India Queens"),
    ("Priyanka Chopra", "✨ Pan-India Queens"),
    ("Sanjay Dutt", "😈 Lords of Menace"),
    ("Vijay Sethupathi", "😈 Lords of Menace"),
    ("Bobby Deol", "😈 Lords of Menace"),
    ("Fahadh Faasil", "😈 Lords of Menace"),
    ("Mani Ratnam", "🎥 Visionary Captains"),
    ("Shankar", "🎥 Visionary Captains"),
    ("Lokesh Kanagaraj", "🎥 Visionary Captains"),
    ("Atlee", "🎥 Visionary Captains"),
    ("Nelson Dilipkumar", "🎥 Visionary Captains"),
    ("Prashanth Neel", "🎥 Visionary Captains"),
    ("Rajkumar Hirani", "🎥 Visionary Captains"),
    ("Sanjay Leela Bhansali", "🎥 Visionary Captains"),
    ("A. R. Rahman", "🎼 Melody Wizards"),
    ("Ilaiyaraaja", "🎼 Melody Wizards"),
    ("Ravi Basrur", "🎼 Melody Wizards"),
]
EVENTS = [("Sankranti holiday", 30), ("Heavy rain", -20), ("Song goes viral", 25),
          ("Big rival releases", -25), ("Good word of mouth", 20), ("Ordinary Friday", 0)]


EXTRA = {  # category -> (role it fills, starting price in crore)
    "⚡ More Tollywood heroes": ("Hero", 1),
    "💃 More Tollywood heroines": ("Heroines", 1),
    "🐍 More Tollywood villains": ("Villains", 1),
    "😂 More laugh machines": ("Comedians", 1),
    "📣 More Tollywood directors": ("Directors", 1),
    "🔥 Kollywood Mass Emperors": ("Hero", 20),
    "👑 Bollywood Baadshahs": ("Hero", 20),
    "🦁 Sandalwood and Mollywood Titans": ("Hero", 20),
    "✨ Pan-India Queens": ("Heroines", 1),
    "😈 Lords of Menace": ("Villains", 1),
    "🎥 Visionary Captains": ("Directors", 1),
    "🎼 Melody Wizards": ("Music directors", 1),
}


def role(card: str) -> str:
    category = next(c for n, c in LOTS if n == card)
    if category in EXTRA:
        return EXTRA[category][0]
    return "Hero" if category == "Legends" or category.startswith("Tier") else category


# hero starting prices in crore; every other card starts at 1
HERO_PRICES = {"Legends": 5, "Tier 1 heroes": 20, "Tier 2 heroes": 10, "Tier 3 heroes": 5}


def start_price(budget: int, card: str) -> int:
    return next(HERO_PRICES.get(c, EXTRA.get(c, ("", 1))[1]) for n, c in LOTS if n == card)


def step(budget: int) -> float:
    return 10 if budget >= 200 else 2.5 if budget >= 100 else 0.5


def next_bid(budget: int, auction: dict) -> float:
    if auction["bidder"] is None:
        return start_price(budget, LOTS[auction["lot"]][0])
    return auction["bid"] + step(budget)

PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Friday Release: the Telugu movie party game</title>
<meta name="description" content="Play online with friends: bid for your dream cast, tell your story and become a TFI Bidda.">
<link rel="icon" href="data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 100 100'><text y='.9em' font-size='90'>🎬</text></svg>">
<link href="https://fonts.googleapis.com/css2?family=Anek+Telugu:wght@500;800&display=swap" rel="stylesheet">
<style>
* { box-sizing: border-box; }
body { margin: 0; min-height: 100vh; background: #24104a; color: #fff4dc;
       font: 500 17px/1.5 'Anek Telugu', sans-serif; }
main { max-width: 430px; margin: auto; padding: 24px 16px; }
h1 { margin: 0; font-size: clamp(3.2rem, 17vw, 4.8rem); line-height: .95; font-weight: 800;
     color: #ffb81c; text-shadow: 4px 4px 0 #c4126a; }
.lead { margin: 16px 0 24px; }
.ticket { background: #fff4dc; color: #24104a; border-radius: 14px; padding: 20px; }
label { display: block; font-weight: 800; }
input, select { width: 100%; font: inherit; padding: 12px; margin: 4px 0 14px;
        border: 2px solid #24104a; border-radius: 8px; background: #fff; color: #24104a; }
button { width: 100%; font: 800 1.15rem 'Anek Telugu', sans-serif; padding: 12px; cursor: pointer;
         border: 2px solid #24104a; border-radius: 8px; background: #ffb81c; color: #24104a; }
button.plain { background: transparent; }
button:focus-visible, input:focus-visible { outline: 3px solid #c4126a; outline-offset: 2px; }
.or { border-top: 3px dashed #24104a; margin: 20px 0; }
#code { text-transform: uppercase; letter-spacing: .25em; }
#big { display: block; font-size: 3rem; letter-spacing: .18em; text-align: center; }
ul { list-style: none; padding: 0; display: grid; grid-template-columns: 1fr 1fr; gap: 10px; }
li { padding: 14px 8px; text-align: center; border: 2px dashed #8f74c4; overflow-wrap: anywhere;
     border-radius: 18px 18px 6px 6px; color: #c9b6ee; }
li.taken { border: 2px solid #ff67ae; background: #c4126a; color: #fff; font-weight: 800; }
#status { min-height: 1.5em; color: #ffb81c; font-weight: 800; }
nav { display: flex; gap: 6px; margin: 14px 0; }
nav button { font-size: 1rem; padding: 8px 4px; }
details, .cat { background: #fff4dc; color: #24104a; border-radius: 10px; padding: 10px 14px; margin: 8px 0; }
summary { font-weight: 800; cursor: pointer; }
.cat h3 { margin: 0 0 4px; color: #c4126a; }
.cat div { display: flex; justify-content: space-between; gap: 8px; border-bottom: 1px dashed #c9b6ee; }
.big { font-size: 1.6rem; font-weight: 800; }
.pop { animation: pop .5s ease-out; }
@keyframes pop { 40% { transform: scale(1.12); color: #c4126a; } }
.ticket, .cat { animation: rise .4s ease-out; }
@keyframes rise { from { opacity: 0; transform: translateY(12px); } }
.bit { position: fixed; top: -12px; width: 9px; height: 14px; pointer-events: none;
       animation: fall 2s linear forwards; }
@keyframes fall { to { transform: translateY(105vh) rotate(720deg); } }
@media (prefers-reduced-motion: reduce) { * { animation: none !important; } .bit { display: none; } }
#chip { position: fixed; top: 10px; right: 10px; width: auto; max-width: 60vw; z-index: 5;
        border-radius: 30px; padding: 6px 14px; font-size: 1rem; overflow: hidden;
        white-space: nowrap; text-overflow: ellipsis; box-shadow: 0 3px 0 #c4126a; }
main { padding-top: 70px; padding-bottom: 90px; }
#reacts { position: fixed; bottom: 0; left: 0; right: 0; display: flex; gap: 6px; padding: 8px;
          max-width: 430px; margin: auto; background: #24104a; z-index: 4; }
#reacts button { background: #fff4dc; font-size: 1.4rem; padding: 6px 0; }
.fly { position: fixed; bottom: 70px; font-size: 1.6rem; pointer-events: none; z-index: 6;
       animation: fly 2s ease-out forwards; }
@keyframes fly { to { transform: translateY(-60vh) scale(1.5); opacity: 0; } }
.urgent { display: inline-block; color: #c4126a; animation: pop 1s infinite; }
html { scroll-behavior: smooth; }
header { display: flex; justify-content: space-between; flex-wrap: wrap; gap: 8px; }
header a { color: #ffb81c; margin-left: 12px; }
.hero { display: grid; gap: 24px; align-items: center; padding: 24px 0; }
.grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(190px, 1fr)); gap: 12px; }
.grid .cat div { border: 0; }
footer { margin-top: 32px; font-size: .9rem; opacity: .8; text-align: center; }
body.home main { max-width: 920px; padding-top: 20px; padding-bottom: 24px; }
@media (min-width: 720px) { .hero { grid-template-columns: 1.2fr 1fr; min-height: 70vh; } }
#tiles { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; margin-bottom: 14px; }
.tile, .gamecard, .banner { color: #fff; border: 0; border-radius: 16px;
       background: linear-gradient(150deg, #c4126a, #4b1d8f); box-shadow: 0 5px 0 #ffb81c; }
.tile, .gamecard { transition: transform .2s; }
.tile:nth-child(3n+2), .gamecard:nth-child(3n+2) { background: linear-gradient(150deg, #b4480c, #7a1055); }
.tile:nth-child(3n), .gamecard:nth-child(3n) { background: linear-gradient(150deg, #0b6e73, #2b1c7a); }
.tile:hover, .gamecard:hover { transform: translateY(-4px); }
.gamecard { margin: 0; text-align: center; }
.gamecard summary { list-style: none; }
.gamecard summary::-webkit-details-marker { display: none; }
.gamecard strong, .gamecard small { display: block; }
.gamecard ol { text-align: left; border-top: 1px dashed #ffffff80; padding-top: 8px; }
.tile em, .gamecard em { display: inline-block; margin-top: 8px; padding: 0 10px; font-style: normal;
       font-size: .8rem; border-radius: 20px; background: #fff4dc; color: #24104a; }
.gamecard .icon { display: block; font-size: 3rem; }
.banner { display: flex; gap: 14px; align-items: center; padding: 14px; margin: 16px 0; }
.banner .icon { font-size: 3.2rem; }
.banner h3, .banner p { margin: 0; }
.steps { display: flex; gap: 8px; list-style: none; padding: 0; counter-reset: step; }
.steps li { flex: 1; font-size: .85rem; padding: 8px 4px; border: 2px dashed #8f74c4; border-radius: 10px;
       counter-increment: step; }
.steps li::before { content: counter(step); display: block; font-size: 1.4rem; font-weight: 800; color: #ffb81c; }
.tile .icon { display: block; font-size: 2.6rem; }
.tile strong, .tile small { display: block; line-height: 1.25; }
.tile small { font-size: .8rem; }
.tile[aria-pressed=true] { outline: 4px solid #24104a; transform: scale(1.03); }
[hidden] { display: none !important; }
/* clean layout */
body { background: #17102b; }
main, body.home main { max-width: 760px; padding-left: clamp(22px, 7vw, 56px); padding-right: clamp(22px, 7vw, 56px); }
body.home main { max-width: 1000px; }
h1 { text-shadow: none; }
h2 { margin: 28px 0 12px; line-height: 1.2; }
.ticket, .cat { background: #fffaf0; border-radius: 20px; padding: 22px; margin: 16px 0;
                box-shadow: 0 10px 30px #0004; }
.ticket h2, .cat h3 { margin-top: 0; }
button { border: 0; border-radius: 12px; margin-top: 8px; }
button.plain { border: 2px solid #24104a; }
input, select { border: 1px solid #b9a9d9; border-radius: 12px; }
.tile, .gamecard, .banner { box-shadow: 0 8px 24px #0005; }
.grid, #tiles { gap: 16px; }
nav { background: #ffffff12; border-radius: 16px; padding: 6px; }
nav button { margin: 0; background: transparent; color: #fff4dc; }
nav button:hover { background: #ffffff20; }
#reacts { max-width: 360px; bottom: 10px; border-radius: 40px; background: #2d2150; }
#reacts button { margin: 0; border-radius: 30px; }
.back { color: #fff4dc; border: 2px solid #fff4dc; }
button.plain.back { color: #fff4dc; border-color: #fff4dc; }
.bar { height: 10px; background: #24104a22; border-radius: 9px; overflow: hidden; margin: 8px 0 14px; }
.bar i { display: block; height: 100%; width: 0; background: #4b1d8f; transition: width .25s linear; }
.bar i.low { background: #c4126a; }
.chips { display: flex; flex-wrap: wrap; gap: 6px; }
.chips span { font-size: .85rem; padding: 2px 10px; border-radius: 20px; border: 1px solid #24104a66; }
.stamp { position: fixed; top: 40%; left: 50%; z-index: 9; pointer-events: none; font-size: 4rem; font-weight: 800;
       color: #c4126a; border: 8px double; border-radius: 14px; padding: 0 24px; background: #fffaf0;
       transform: translate(-50%, -50%) rotate(-12deg); animation: slam .35s ease-out; }
@keyframes slam { from { transform: translate(-50%, -50%) rotate(-12deg) scale(3); opacity: 0; } }
.cat h3 { display: inline-block; color: #fff; padding: 2px 14px; border-radius: 30px; margin-bottom: 10px;
          background: linear-gradient(90deg, #c4126a, #4b1d8f); }
textarea { width: 100%; font: inherit; padding: 10px; border-radius: 12px; border: 1px solid #b9a9d9; }
.face { font-size: 4rem; text-align: center; width: 110px; height: 110px; line-height: 110px; margin: auto;
        border-radius: 50%; background: linear-gradient(150deg, #c4126a, #4b1d8f); }
.who { text-align: center; margin: 6px 0; }
.stats { display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px; margin: 16px 0; }
.stat { text-align: center; border-radius: 14px; background: #24104a12; padding: 10px 4px; }
.stat strong, .stat small, .member small, .member strong { display: block; }
.member { border-left: 4px solid #c4126a; padding-left: 10px; }
</style>
</head>
<body>
<main>
<div id="entry">
<header><strong>🎬 Friday Release</strong><span><a href="#how">How to play</a> <a href="#games">Games</a></span></header>
<section class="hero">
<div>
  <h1 id="title">Friday<br>Release</h1>
  <p class="lead" id="lead">Bid for your dream cast, pitch your story and rule the box office with your friends.</p>
</div>
<div class="ticket" id="join">
  <label for="name">Your name</label>
  <input id="name" maxlength="16" autocomplete="nickname">
  <label for="size">Number of players (for a new room)</label>
  <select id="size"></select>
  <button onclick="create()">Create a room</button>
  <div class="or"></div>
  <label for="code">Have a room code?</label>
  <input id="code" maxlength="6" autocomplete="off">
  <button class="plain" onclick="join()">Join room</button>
</div>

</section>
<h2 id="how">How to play</h2>
<div class="grid">
  <div class="cat"><h3>1. Gather</h3><p>Create a room and share the invite link. 2 to 20 players.</p></div>
  <div class="cat"><h3>2. Bid</h3><p>Buy one hero, heroine, villain, director and more.</p></div>
  <div class="cat"><h3>3. Release</h3><p>Tell your story, get a score and see your collections.</p></div>
</div>
<h2 id="games">Games inside</h2>
<p>Tap a game to see how to play.</p>
<div class="grid" id="showcase"></div>
<footer><button class="plain back" onclick="tab('feedback')">💬 Give feedback</button><br>A fan-made party game. Not affiliated with any actor, filmmaker or studio.</footer>
</div>

<section id="lobby" hidden>
  <div class="ticket">
    Room code <strong id="big"></strong>
    <button class="plain" onclick="copyCode()">Copy invite link</button>
  </div>
  <h2 id="count"></h2>
  <ul id="players"></ul>
  <div id="hostbox" class="ticket" hidden><button id="start" onclick="startGame()">Start game</button></div>
  <button class="plain back" onclick="leaveRoom()">← Leave room</button>
</section>

<nav id="tabs" hidden>
  <button id="maintab" onclick="tab('main')">Game</button>
  <button onclick="tab('cards')">Cards</button>
  <button onclick="tab('feedback')">Feedback</button>
  <button onclick="tab('rules')">Games and rules</button>
</nav>
<div id="profile" hidden>
  <div id="card" class="ticket"></div>
</div>
<div id="feedback" class="ticket" hidden>
  <h2>Tell us what you think</h2>
  <label for="rating">Your rating</label>
  <select id="rating"><option value="5">⭐⭐⭐⭐⭐ Blockbuster</option><option value="4">⭐⭐⭐⭐ Hit</option><option value="3">⭐⭐⭐ Average</option><option value="2">⭐⭐ Needs work</option><option value="1">⭐ Flop</option></select>
  <label for="comment">What should we change?</label>
  <textarea id="comment" rows="4" maxlength="500"></textarea>
  <button onclick="sendFeedback()">Send feedback</button>
  <button class="plain" onclick="tab('main')">← Back</button>
</div>
<div id="cards" hidden></div>
<div id="rules" hidden></div>

<section id="choice" hidden>
  <h2>Choose a game</h2>
  <p id="wait">Waiting for the host to choose.</p>
  <div id="chooser" class="ticket">
    <div id="tiles"></div>
    <select id="game" aria-label="Game" hidden></select>
    <button class="plain" onclick="surprise()">🎲 Surprise me</button>
    <div id="budgetbox">
      <label for="budget">Budget for each player</label>
      <select id="budget" onchange="pickGame()">
        <option value="0" hidden>Keep current budget and teams</option>
        <option value="50">Indie: ₹50 crore</option>
        <option value="100" selected>Mid-range: ₹100 crore</option>
        <option value="200">Blockbuster: ₹200 crore</option>
        <option value="500">Pan-India: ₹500 crore</option>
        <option value="custom">Custom amount</option>
      </select>
      <p id="tier" class="chips"></p>
      <small>Changing the budget starts fresh purses and teams.</small>
      <div id="custombox">
        <label for="custom">Custom budget (20 to 1000 crore)</label>
        <input id="custom" oninput="showTier()" type="number" min="20" max="1000" value="150">
      </div>
    </div>
    <button onclick="playGame()">Play this game</button>
  </div>
</section>

<section id="play" hidden>
  <div class="ticket">
    <h2 id="myname"></h2>
    <strong id="mypurse"></strong>
    <p id="mycards"></p>
  </div>
  <div class="banner" id="banner">
    <span class="icon" id="gameicon"></span>
    <div><h3 id="gamename"></h3><p id="prompt"></p></div>
  </div>
  <ol id="steps" class="steps"></ol>
  <p id="shout" class="big" role="status"></p>
  <div id="turnbox" hidden>
    <div class="ticket">
      <h2 id="performer"></h2>
      <p id="turntext" class="big"></p>
      <strong id="timer" class="big"></strong>
    </div>
    <div id="turnhost" class="cat">
      <p id="upnext"></p>
      <button onclick="send({type: 'turn'})">Start next turn</button>
      <div class="or"></div>
      <button class="plain" onclick="send({type: 'score', points: 10})">Blockbuster +10</button>
      <button class="plain" onclick="send({type: 'score', points: 5})">Good try +5</button>
    </div>
  </div>
  <div id="storyhost" class="cat" hidden>
    <h3>Story time</h3>
    <p>Narrators go in turn.</p>
    <button onclick="send({type: 'story'})">Start 90 second story</button>
    <label for="stars">Story score</label>
    <select id="stars"></select>
    <button class="plain" onclick="send({type: 'rate', points: Number($('stars').value)})">Release the film</button>
  </div>
  <h2>TFI Bidda score</h2>
  <div id="scores" class="cat"></div>
  <div id="auction" hidden>
    <div class="ticket">
      <h2 id="lotname"></h2>
      <p id="topbid"></p>
      <strong id="bidclock" class="big"></strong>
      <div class="bar"><i id="bidbar"></i></div>
      <div id="bidbox">
        <button id="bidbtn" onclick="placeBid()">Bid</button>
      </div>
    </div>
    <div id="auctionhost" class="cat">
      <label for="lot">Next card</label>
      <select id="lot"></select>
      <button onclick="send({type: 'open', lot: Number($('lot').value)})">Open bidding</button>
      <div class="or"></div>
      <button class="plain" onclick="send({type: 'sell'})">Sell to top bidder</button>
    </div>
    <h2>Purses</h2>
    <div id="purses" class="cat"></div>
  </div>
  <button id="back" onclick="send({type: 'back'})">Choose another game</button>
</section>
<div id="reacts" hidden>
  <button aria-label="Clap">👏</button><button aria-label="Fire">🔥</button><button aria-label="Laugh">😂</button><button aria-label="Shock">😱</button><button aria-label="Party">🥳</button>
</div>
<button id="chip" onclick="tab(view === 'profile' ? 'main' : 'profile')" hidden></button>
<p id="status" role="status"></p>
</main>
<script>
const $ = id => document.getElementById(id);
const RULES = [
  ["How a movie round works", "Cinema Connect, Auction, Interval Bang, Elevation Moment, Trailer launch, then Release Friday."],
  ["1. Cinema Connect", "Link two Telugu actors through shared films. The fastest correct chain gets first bid."],
  ["2. Auction", "Buy your cast, crew and story. One hero per player. Each card sells only once."],
  ["3. Interval Bang", "Pitch your twist while rivals throw twist cards."],
  ["4. Elevation Moment", "Narrate something boring, like buying curd, as your hero's slow-motion entry. Best one earns ₹10 crore."],
  ["5. Trailer launch", "Perform a dialogue in a secret style."],
  ["6. Release Friday", "Event cards and the host's score decide collections."],
  ["Fake Review", "A rival reviews your film in one line. You get one comeback, and the group votes."],
  ["Leak Alert", "Once per game, guess a rival's twist before they pitch. If right, take ₹15 crore from them."],
  ["Re-release", "The last-place player brings back an old film with one new card."],
  ["Awards Night", "Vote for Best Villain Laugh, Most Illogical Twist and Best Humming BGM."]
];
function make(tag, text, parent) {
  const el = document.createElement(tag);
  el.textContent = text;
  if (parent) parent.append(el);
  return el;
}
let tick;
function rank(p) {
  return p >= 60 ? "TFI Bidda" : p >= 30 ? "Whistle master" : p >= 10 ? "First-day fan" : "New audience";
}
function drawTurn(data) {
  const names = data.players, t = data.turn;
  $("upnext").textContent = "Next up: " + data.upnext;
  const movie = data.game === "Movie round";
  $("turnbox").hidden = !data.game || (movie && !t);
  $("storyhost").hidden = !movie || !data.host;
  if (!$("stars").options.length) for (let i = 1; i <= 10; i++) $("stars").add(new Option(i + " / 10", i));
  $("turnhost").hidden = !data.host || movie;
  $("performer").textContent = t ? t.who + " is performing" : "Waiting for the next turn";
  $("turntext").textContent = t ? t.text : "";
  $("shout").textContent = data.news;
  clearInterval(tick);
  const end = Date.now() + (t ? t.left * 1000 : 0);
  const show = () => {
    const left = Math.max(0, Math.round((end - Date.now()) / 1000));
    $("timer").textContent = !t ? "" : t.done ? "✅ Scored" : left ? "⏱ " + left + "s" : "Time’s up!";
    $("timer").classList.toggle("urgent", !!t && !t.done && left > 0 && left <= 5);
    if (!t || t.done || !left) clearInterval(tick);
  };
  tick = setInterval(show, 250);
  show();
  $("scores").replaceChildren(...names
    .map((n, i) => [n, data.scores[i]])
    .sort((a, b) => b[1] - a[1])
    .map(([n, p], place) => {
      const row = make("div", "");
      const film = data.films[names.indexOf(n)];
      make("span", (place === 0 && p > 0 ? "👑 " : "") + n + ", " + rank(p) + (film === null ? "" : ". Film: ₹" + film + " cr"), row);
      make("span", p, row);
      return row;
    }));
}
let latest;
function drawProfile() {
  const d = latest, i = d.you, box = $("card"), points = d.scores[i];
  box.replaceChildren();
  const add = (tag, cls, text, parent) => { const e = make(tag, text, parent || box); e.className = cls; return e; };
  const [icon, ...rest] = d.players[i].split(" ");
  add("div", "face", icon);
  add("h2", "who", rest.join(" "));
  add("p", "who", "🏅 " + rank(points) + " · " + points + " TFI points");
  const next = [10, 30, 60].find(n => n > points);
  add("i", "", "", add("div", "bar", "")).style.width = (next ? points / next * 100 : 100) + "%";
  add("p", "who", next ? next - points + " points to " + rank(next) : "Top rank reached!");
  const stats = add("div", "stats", "");
  const money = v => v === null ? "–" : "₹" + v + " cr";
  [["Purse", money(d.budget === null ? null : d.purses[i])],
   ["Spent", money(d.budget === null ? null : d.budget - d.purses[i])],
   ["Film earned", money(d.films[i])]].forEach(([label, value]) => {
    const tile = add("div", "stat", "", stats);
    make("strong", value, tile);
    make("small", label, tile);
  });
  add("h3", "", "My team");
  if (!d.cards[i].length) add("p", "", "No cards yet. Win one at the auction.");
  d.cards[i].forEach(n => {
    const row = add("p", "member", "");
    make("small", d.lots.find(c => c.name === n).cat, row);
    make("strong", n, row);
  });
}
function updateProfiles(data) {
  latest = data;
  $("chip").textContent = data.players[data.you];
  drawProfile();
}
function fly(emoji, by) {
  const el = make("span", emoji + " " + by.split(" ").slice(1).join(" "), document.body);
  el.className = "fly";
  el.style.left = 5 + Math.random() * 65 + "vw";
  setTimeout(() => el.remove(), 2000);
}
document.querySelectorAll("#reacts button").forEach(b =>
  b.onclick = () => send({type: "react", emoji: b.textContent}));
for (let n = 2; n <= 20; n++) $("size").add(new Option(n + " players", n, n === 8, n === 8));
async function sendFeedback() {
  try {
    const r = await fetch("/feedback", {method: "POST", headers: {"Content-Type": "application/json"},
      body: JSON.stringify({stars: Number($("rating").value), text: $("comment").value})});
    if (!(await r.json()).ok) throw new Error();
    $("comment").value = "";
    say("Thank you for your feedback!");
  } catch { say("Could not send. Please try again."); }
}
function leaveRoom() {
  if (ws) {
    ws.onclose = null;
    if (ws.readyState === 1) ws.send(JSON.stringify({type: "leave"}));
  }
  sessionStorage.removeItem("fr");
  history.replaceState(null, "", "/");
  $("code").value = "";
  say("");
  go("entry");
}
let screen = "entry", view = "main";
function paint() {
  document.body.classList.toggle("home", screen === "entry");
  $("chip").hidden = screen === "entry";
  $("reacts").hidden = screen !== "play";
  ["entry", "lobby", "choice", "play"].forEach(id => $(id).hidden = view !== "main" || id !== screen);
  $("profile").hidden = view !== "profile";
  $("cards").hidden = view !== "cards";
  $("feedback").hidden = view !== "feedback";
  $("rules").hidden = view !== "rules";
  $("tabs").hidden = screen === "entry" || screen === "lobby";
}
function tab(name) { view = name; paint(); }
function go(name) {
  if (name !== screen) { screen = name; view = "main"; scrollTo(0, 0); }
  paint();
}
function drawCards(lots) {
  const boxes = {}, chosen = $("lot").value;
  $("cards").replaceChildren();
  $("lot").replaceChildren();
  lots.forEach((card, i) => {
    if (!boxes[card.cat]) {
      const box = make("div", "", $("cards"));
      box.className = "cat";
      make("h3", card.cat, box);
      const group = make("optgroup", "", $("lot"));
      group.label = card.cat;
      boxes[card.cat] = {box, group};
    }
    const row = make("div", "", boxes[card.cat].box);
    make("span", card.name, row);
    make("span", card.owner ? "Sold to " + card.owner : "starts ₹" + card.min + " cr", row);
    const option = make("option", card.name + " (₹" + card.min + " cr)", boxes[card.cat].group);
    option.value = i;
    option.disabled = !!card.owner;
  });
  const keep = [...$("lot").options].find(o => o.value === chosen && !o.disabled);
  const first = [...$("lot").options].find(o => !o.disabled);
  if (keep || first) $("lot").value = (keep || first).value;
}
RULES.forEach(([title, text]) => {
  const d = make("details", "", $("rules"));
  make("summary", title, d);
  make("p", text, d);
});
const say = text => $("status").textContent = text;
let ws;
async function create() {
  if (!$("name").value.trim()) return say("Enter your name first.");
  const r = await fetch("/rooms?size=" + $("size").value, {method: "POST"});
  $("code").value = (await r.json()).code;
  join();
}
function join(token) {
  const code = $("code").value.trim().toUpperCase();
  const name = $("name").value.trim();
  if (!code || !name) return say("Enter a name and room code.");
  if (ws) { ws.onclose = null; ws.close(); }
  say("Joining...");
  const scheme = location.protocol === "https:" ? "wss" : "ws";
  ws = new WebSocket(`${scheme}://${location.host}/ws/${code}?name=${encodeURIComponent(name)}&token=${token || ""}`);
  let joined = false;
  ws.onmessage = e => {
    const data = JSON.parse(e.data);
    if (data.error) return say(data.error);
    if (data.react) return fly(data.react, data.by);
    joined = true;
    sessionStorage.setItem("fr", JSON.stringify({code, name, token: data.token}));
    const names = data.players, me = data.you;
    say("");
    $("big").textContent = code;
    $("count").textContent = names.length + " of " + data.size + " seats filled" + (data.host ? "" : ". Waiting for the host.");
    $("players").replaceChildren(...Array.from({length: data.size}, (_, i) => {
      const li = make("li", names[i] || "Empty seat");
      if (names[i]) li.className = "taken";
      return li;
    }));
    $("hostbox").hidden = !data.host;
    $("start").disabled = names.length < 2;
    drawCards(data.lots);
    if (!$("game").options.length) data.games.forEach(g => $("game").add(new Option(g, g)));
    drawTiles(data.games);
    moneySet = data.budget !== null;
    pickGame();
    $("chooser").hidden = !data.host;
    $("wait").hidden = data.host;
    $("myname").textContent = names[me] + (data.host ? " (host)" : "");
    $("mypurse").textContent = data.budget === null ? "" : "My purse: ₹" + data.purses[me] + " cr";
    $("mycards").textContent = data.cards[me].length ? "My cards: " + data.cards[me].join(", ") : "No cards yet.";
    $("gamename").textContent = data.game || "";
    $("prompt").textContent = data.prompt;
    drawBanner(data.game);
    $("auction").hidden = data.game !== "Movie round";
    $("auctionhost").hidden = !data.host;
    $("back").hidden = !data.host;
    $("bidbox").hidden = !data.lot;
    $("lotname").textContent = data.lot
      ? data.lot.name : "Waiting for the next card";
    $("topbid").textContent = !data.lot ? ""
      : data.lot.bidder ? "Top bid: ₹" + data.lot.bid + " cr by " + data.lot.bidder
      : "Starting price: ₹" + data.lot.next + " cr";
    if (data.lot) { price = data.lot.next; $("bidbtn").textContent = "Bid ₹" + price + " cr"; }
    const moment = data.lot ? data.lot.name + data.lot.bid : "";
    if (moment && moment !== lastShown) pop($("topbid"));
    lastShown = moment;
    if (data.news) { pop($("shout")); confetti(); }
    if (data.news.includes(" sold to ")) stamp("SOLD!");
    $("purses").replaceChildren(...names.map((n, i) => {
      const row = make("div", "");
      make("span", n, row);
      make("span", "₹" + data.purses[i] + " cr", row);
      return row;
    }));
    bidClock(data.lot);
    drawTurn(data);
    updateProfiles(data);
    go(!data.started ? "lobby" : data.game ? "play" : "choice");
  };
  ws.onclose = () => {
    if (!joined) sessionStorage.removeItem("fr");
    go("entry");
    say(joined ? "Connection lost. Refresh to get your seat back."
               : "Could not join. Check the code, or the room may be full or started.");
  };
}
function send(move) { say(""); ws.send(JSON.stringify(move)); }
let moneySet = false;
function startGame() { send({type: "start"}); }
function showTier() {
  const pick = $("budget").value;
  const b = Number(pick === "custom" ? $("custom").value : pick);
  const step = b >= 200 ? 10 : b >= 100 ? 2.5 : 0.5;
  $("tier").replaceChildren();
  if (b) ["Legends ₹5 cr", "Tier 1 ₹20 cr", "Tier 2 ₹10 cr", "Tier 3 ₹5 cr", "Other-industry heroes ₹20 cr", "Others ₹1 cr", "Bids +₹" + step + " cr"]
    .forEach(text => make("span", text, $("tier")));
}
function pickGame() {
  showTier();
  $("custombox").hidden = $("budget").value !== "custom"; $("budgetbox").hidden = $("game").value !== "Movie round";
  const keep = $("budget").options[0];
  keep.hidden = keep.disabled = !moneySet;
  if (!moneySet && $("budget").value === "0") $("budget").value = "100"; }
const LOOK = {
  "Guess the star": ["🕵️", "Yes or no, who am I?"],
  "Rapid fire": ["⚡", "Five answers, no thinking"],
  "Interval twist": ["💥", "Nobody saw it coming"],
  "Fake review": ["📝", "One line, total roast"],
  "Movie round": ["🏆", "Bid, build a team, release a hit"],
  "Movie charades": ["🤫", "No talking, only acting"],
  "Hum the BGM": ["🎺", "Mass music, zero words"],
  "Title mashup": ["🌀", "Two films, one crazy story"],
  "Three-emoji movie": ["🧩", "Three emojis, one blockbuster"],
  "Dialogue relay": ["🎤", "Punch line after punch line"],
  "Villain laugh-off": ["😈", "Who has the evilest laugh?"],
  "Trailer dialogue": ["🎬", "Secret style, big delivery"],
  "Elevation moment": ["🐌", "Slow motion for boring jobs"]
};
const DETAIL = {
  "Movie round": "Host picks a budget and opens cards. Each bid restarts a 20s clock; one card per role. Narrators then get 90s and a score from 1 to 10.",
  "Movie charades": "No speaking, mouthing or pointing at written words. Others shout guesses.",
  "Hum the BGM": "Hum only: no words, no lyrics. Others guess the scene.",
  "Title mashup": "Use both titles. Give your new film a name, hero and ending.",
  "Three-emoji movie": "Send exactly three emojis in your group chat. No letters or hints.",
  "Dialogue relay": "The performer reads the line, then players add one line each, going round.",
  "Villain laugh-off": "Follow the condition and keep laughing for at least 5 seconds.",
  "Trailer dialogue": "Only you see the style. Never name it while speaking.",
  "Elevation moment": "Narrate in slow motion with your own background music.",
  "Guess the star": "Only you see the name. Others ask yes or no questions until they guess it.",
  "Rapid fire": "Give all five before time ends. No repeats.",
  "Interval twist": "Build a twist on the situation shown. End with the word Interval.",
  "Fake review": "Review the film shown in one line. Keep it friendly."
};
const INFO = {
  "Guess the star": ["90s", "Get a secret name", "Answer yes or no", "Others guess"],
  "Rapid fire": ["30s", "Read the challenge", "Name five", "Beat the clock"],
  "Interval twist": ["45s", "Read the situation", "Pitch a twist", "Shout Interval"],
  "Fake review": ["30s", "Get a film", "Give one line", "Host scores"],
  "Movie round": ["20s bids", "Bid for your team", "Tell your story", "Score and release"],
  "Movie charades": ["60s", "Get a secret title", "Act without speaking", "Others guess"],
  "Hum the BGM": ["30s", "Get a secret scene", "Hum its music", "Others guess"],
  "Title mashup": ["60s", "Get two titles", "Merge them", "Pitch the new film"],
  "Three-emoji movie": ["45s", "Get a secret title", "Show three emojis", "Others guess"],
  "Dialogue relay": ["90s", "Read the opening line", "Add a line each", "End with a punch"],
  "Villain laugh-off": ["20s", "Get a condition", "Laugh your best", "Host scores"],
  "Trailer dialogue": ["30s", "Get a line and style", "Perform it", "Others guess the style"],
  "Elevation moment": ["45s", "Get a boring task", "Narrate a hero entry", "Host scores"]
};
function steps(name, parent) {
  (INFO[name] || []).slice(1).forEach(text => make("li", text, parent));
}
Object.entries(INFO).forEach(([name, info]) => {
  const card = make("details", "", $("showcase"));
  card.className = "gamecard";
  const top = make("summary", "", card);
  make("span", LOOK[name][0], top).className = "icon";
  make("strong", name, top);
  make("small", LOOK[name][1], top);
  make("em", "⏱ " + info[0], top);
  make("p", DETAIL[name], card);
  steps(name, make("ol", "", card));
  const d = make("details", "", $("rules"));
  make("summary", LOOK[name][0] + " " + name + " (" + info[0] + ")", d);
  make("p", DETAIL[name], d);
  steps(name, make("ol", "", d));
  if (name !== "Movie round") make("p", "Scoring: Blockbuster +10 or Good try +5, once per turn.", d);
});
function drawBanner(name) {
  $("banner").hidden = !name;
  $("gameicon").textContent = name ? LOOK[name][0] : "";
  $("steps").replaceChildren();
  steps(name, $("steps"));
}
function choose(name) {
  $("game").value = name;
  document.querySelectorAll(".tile").forEach(t => t.setAttribute("aria-pressed", t.dataset.game === name));
  pickGame();
}
function surprise() {
  const all = [...$("game").options];
  choose(all[Math.floor(Math.random() * all.length)].value);
}
function drawTiles(games) {
  if ($("tiles").children.length) return;
  games.forEach(name => {
    const [icon, blurb] = LOOK[name] || ["🎞️", ""];
    const t = make("button", "", $("tiles"));
    t.className = "tile";
    t.dataset.game = name;
    make("span", icon, t).className = "icon";
    make("strong", name, t);
    make("small", blurb, t);
    make("em", "⏱ " + INFO[name][0], t);
    t.onclick = () => choose(name);
  });
  choose(games[0]);
}
function playGame() {
  send({type: "game", name: $("game").value, budget: Number($($("budget").value === "custom" ? "custom" : "budget").value)});
}
let price = 0, lastShown = "";
let bidTick;
function bidClock(lot) {
  clearInterval(bidTick);
  const end = Date.now() + (lot ? lot.left * 1000 : 0);
  const show = () => {
    const left = Math.max(0, Math.ceil((end - Date.now()) / 1000));
    $("bidclock").textContent = lot ? "⏱ " + left + "s" : "";
    $("bidclock").classList.toggle("urgent", !!lot && left <= 5);
    $("bidbar").style.width = (lot ? left * 5 : 0) + "%";
    $("bidbar").classList.toggle("low", left <= 5);
  };
  show();
  if (lot) bidTick = setInterval(show, 250);
}
function placeBid() { send({type: "bid", amount: price}); }
function pop(el) { el.classList.remove("pop"); void el.offsetWidth; el.classList.add("pop"); }
function stamp(text) {
  const el = make("div", text, document.body);
  el.className = "stamp";
  setTimeout(() => el.remove(), 1500);
}
function confetti() {
  for (let i = 0; i < 40; i++) {
    const bit = make("i", "", document.body);
    bit.className = "bit";
    bit.style.left = Math.random() * 100 + "vw";
    bit.style.background = ["#ffb81c", "#ff67ae", "#5ee0c0", "#fff4dc"][i % 4];
    bit.style.animationDelay = Math.random() * 0.5 + "s";
    setTimeout(() => bit.remove(), 2600);
  }
}
async function copyCode() {
  const link = location.origin + "/?room=" + $("big").textContent;
  try { await navigator.clipboard.writeText(link); say("Invite link copied."); }
  catch { say("Share this link: " + link); }
}
paint();
const invited = new URLSearchParams(location.search).get("room");
if (invited) $("code").value = invited;
const saved = JSON.parse(sessionStorage.getItem("fr") || "null");
if (saved && (!invited || invited === saved.code)) {
  $("name").value = saved.name;
  $("code").value = saved.code;
  join(saved.token);
}
</script>
</body>
</html>
"""


@app.get("/")
def home():
    return HTMLResponse(PAGE)


@app.post("/feedback")
def add_feedback(data: dict):
    stars, text = data.get("stars"), str(data.get("text", "")).strip()[:500]
    if type(stars) is not int or not 1 <= stars <= 5:
        return {"ok": False}
    line = json.dumps({"stars": stars, "text": text}, ensure_ascii=False)
    print("FEEDBACK", line, flush=True)
    with open("feedback.jsonl", "a", encoding="utf-8") as f:
        f.write(line + "\n")
    return {"ok": True}


@app.post("/rooms")
def create_room(size: int = 8):
    size = min(20, max(2, size))
    code = secrets.token_hex(3).upper()
    rooms[code] = {}
    capacity[code] = size
    return {"code": code}


async def broadcast(code: str, news: str = ""):
    players = rooms[code]
    sockets = list(players)
    budget = started.get(code) or None
    game = playing.get(code, {})
    auction = auctions.get(code)
    lot = None
    if auction:
        name = LOTS[auction["lot"]][0]
        lot = {"name": name, "next": next_bid(budget, auction), "left": max(0, round(auction["ends"] - time.monotonic())),
               "bid": auction["bid"], "bidder": rooms[code].get(auction["bidder"])}
    message = {
        "players": [rooms[code][s] for s in sockets],
        "purses": [wallets[s]["purse"] if s in wallets else 0 for s in sockets],
        "cards": [list(wallets[s]["cards"]) if s in wallets else [] for s in sockets],
        "scores": [wallets.get(s, {}).get("score", 0) for s in sockets],
        "films": [wallets.get(s, {}).get("film") for s in sockets],
        "size": capacity.get(code, 8), "budget": budget, "lot": lot, "started": code in started,
        "game": game.get("name"), "prompt": game.get("prompt", ""), "games": list(GAMES), "news": news,
        "lots": [{"name": n, "cat": c, "min": start_price(budget or 0, n),
                  "owner": next((players[s] for s in sockets
                                 if s in wallets and n in wallets[s]["cards"]), None)}
                 for n, c in LOTS],
    }
    for i, socket in enumerate(sockets):
        try:
            # the first player still in the room is the host
            turn = game.get("turn")
            if turn:
                hidden = turn["secret"] and socket is not turn["who"]
                turn = {"who": players.get(turn["who"], "A player who left"),
                        "text": "Secret card. Guess it!" if hidden else turn["text"],
                        "done": turn["scored"],
                        "left": 0 if turn["scored"] else max(0, round(turn["ends"] - time.monotonic()))}
            await socket.send_json({**message, "upnext": sockets and players.get(sockets[rotation.get(code, 0) % len(sockets)], ""), "host": i == 0, "you": i, "turn": turn, "token": tokens.get(socket)})
        except (WebSocketDisconnect, RuntimeError):
            pass  # that player's own handler removes them


def settle(code: str) -> str:
    """Close the open card: sell it to the top bidder, if there is one."""
    auction = auctions.pop(code)
    card, winner = LOTS[auction["lot"]][0], auction["bidder"]
    if winner is None:
        return f"No bids. {card} is unsold."
    wallets[winner]["purse"] -= auction["bid"]
    wallets[winner]["cards"].append(card)
    return f"{card} sold to {rooms[code][winner]} for ₹{auction['bid']:g} cr"


async def countdown(code: str, auction: dict, ends: float):
    await asyncio.sleep(max(0, ends - time.monotonic()))
    # a newer bid or a manual sale makes this clock out of date
    if auctions.get(code) is auction and auction["ends"] == ends:
        await broadcast(code, settle(code))


def apply_move(code: str, ws: WebSocket, move: dict) -> tuple[str | None, str]:
    """Change the game. Returns (error for this player, news for everyone).

    There is no await in here, so two bids can never be processed at once.
    """
    players = rooms[code]
    is_host = next(iter(players)) is ws
    kind = move.get("type")
    budget = started.get(code)
    auction = auctions.get(code)

    if kind == "start":
        if not is_host or code in started or len(players) < 2:
            return "Only the host can start, with at least 2 players.", ""
        started[code] = 0
        for socket in players:
            wallets[socket] = {"purse": 0, "cards": [], "score": 0}
        return None, ""

    if kind == "game":
        name = move.get("name")
        if not is_host or code not in started or auction:
            return "Finish the current card first.", ""
        if name not in list(GAMES):
            return "Choose a game.", ""
        wanted = move.get("budget")
        if name == "Movie round" and (not budget or (wanted != 0 and wanted != budget)):
            amount = move.get("budget")
            if type(amount) is not int or not 20 <= amount <= 1000:
                return "Enter a budget from 20 to 1000 crore.", ""
            started[code] = move["budget"]
            for socket in players:
                wallets[socket].update(purse=move["budget"], cards=[])
                wallets[socket].pop("film", None)
        playing[code] = {"name": name, "prompt": random.choice(GAMES[name])}
        return None, ""

    if kind == "back":
        if not is_host or auction:
            return "Sell the open card first.", ""
        playing.pop(code, None)
        return None, ""

    if kind == "turn":
        game = playing.get(code, {})
        if not is_host or game.get("name") not in TURNS:
            return "Choose a game first.", ""
        i = rotation.get(code, 0) % len(players)
        rotation[code] = rotation.get(code, 0) + 1
        seconds, secret, cards = TURNS[game["name"]]
        game["turn"] = {"who": list(players)[i], "text": random.choice(cards),
                        "secret": secret, "ends": time.monotonic() + seconds, "scored": False}
        return None, ""

    if kind == "score":
        turn = playing.get(code, {}).get("turn")
        points = move.get("points")
        if not is_host or not turn or turn["scored"] or turn["who"] not in players or points not in (5, 10):
            return "Start a turn first. Each turn is scored once.", ""
        turn["scored"] = True
        wallets[turn["who"]]["score"] += points
        shout = random.choice(["Whistles in the hall!", "Paper showers!", "Full mass performance!"])
        return None, f"{shout} {players[turn['who']]} gets +{points}"

    if kind == "story":
        game = playing.get(code, {})
        if not is_host or auction or game.get("name") != "Movie round":
            return "Close the open card first.", ""
        who = next((p for p in players if wallets[p]["cards"] and "film" not in wallets[p]), None)
        if who is None:
            return "Everyone with cards has released a film.", ""
        game["turn"] = {"who": who, "text": "Tell your story with: " + ", ".join(wallets[who]["cards"]),
                        "secret": False, "ends": time.monotonic() + 90, "scored": False}
        return None, ""

    if kind == "rate":
        turn = playing.get(code, {}).get("turn")
        stars = move.get("points")
        if (not is_host or not turn or turn["scored"] or turn["who"] not in players
                or type(stars) is not int or not 1 <= stars <= 10):
            return "Start a story, then score it once from 1 to 10.", ""
        turn["scored"] = True
        event, percent = random.choice(EVENTS)
        film = round(budget * stars / 10 * (1 + percent / 100))
        wallets[turn["who"]].update(film=film, score=wallets[turn["who"]]["score"] + stars)
        return None, f"{event}! {players[turn['who']]}'s film collects ₹{film} cr"

    if kind == "open":
        lot = move.get("lot")
        if not is_host or not budget or auction:
            return "Finish the current card first.", ""
        if type(lot) is not int or not 0 <= lot < len(LOTS):
            return "Choose a card.", ""
        if any(LOTS[lot][0] in wallets[p]["cards"] for p in players if p in wallets):
            return "That card is already sold.", ""
        auctions[code] = {"lot": lot, "bid": 0, "bidder": None, "ends": time.monotonic() + BID_SECONDS}
        return None, ""

    if kind == "bid" and auction:
        amount = move.get("amount")
        price = next_bid(budget, auction)
        if move.get("amount") != price:
            return f"The price is now ₹{price:g} cr. Bid again.", ""
        wanted = role(LOTS[auction["lot"]][0])
        if wanted in [role(c) for c in wallets[ws]["cards"]]:
            return f"You already have a card for: {wanted}.", ""
        if price > wallets[ws]["purse"]:
            return "You don't have that much money.", ""
        amount = price
        auction.update(bid=amount, bidder=ws, ends=time.monotonic() + BID_SECONDS)
        return None, ""

    if kind == "sell" and auction:
        winner = auction["bidder"]
        if not is_host or winner is None:
            return "The host can sell once there is a bid.", ""
        return None, settle(code)

    return "That move isn't available right now.", ""


def leave(code: str, ws: WebSocket):
    """Set a player's profile aside so that they can come back to it."""
    if ws not in rooms[code]:
        return
    away.setdefault(code, {})[tokens.pop(ws)] = {
        "name": rooms[code].pop(ws), "wallet": wallets.pop(ws, None),
        "seat": seats.pop(ws), "socket": ws,
    }
    if auctions.get(code, {}).get("bidder") is ws:
        auctions[code].update(bid=0, bidder=None)


@app.websocket("/ws/{code}")
async def lobby(ws: WebSocket, code: str, name: str, token: str = ""):
    await ws.accept()
    if code not in rooms:
        await ws.close()
        return
    old = next((s for s in rooms[code] if tokens[s] == token), None)
    if old:  # the old connection has not closed yet
        leave(code, old)
    saved = away.get(code, {}).get(token)
    if len(rooms[code]) >= capacity.get(code, 8) or (code in started and not saved):
        await ws.close()
        return

    if saved:
        del away[code][token]
        turn = playing.get(code, {}).get("turn")
        if turn and turn["who"] is saved["socket"]:
            turn["who"] = ws
        if saved["wallet"]:
            wallets[ws] = saved["wallet"]
        elif code in started:
            wallets[ws] = {"purse": started[code], "cards": [], "score": 0}
        label, seat = saved["name"], saved["seat"]
    else:
        token = secrets.token_urlsafe(16)
        used = {p.split(" ", 1)[0] for p in rooms[code].values()}
        reserved = used | {p["name"].split(" ", 1)[0] for p in away.get(code, {}).values()}
        avatar = next((a for a in AVATARS if a not in reserved),
                      next(a for a in AVATARS if a not in used))
        label, seat = f"{avatar} {name[:16]}", next(seat_numbers)

    tokens[ws], seats[ws] = token, seat
    rooms[code] = dict(sorted({**rooms[code], ws: label}.items(), key=lambda item: seats[item[0]]))
    try:
        await broadcast(code)
        last_react = 0.0
        while True:
            try:
                move = await ws.receive_json()
            except ValueError:
                continue  # ignore anything that is not JSON
            if ws not in rooms[code]:
                break  # this player reconnected in another socket
            if not isinstance(move, dict):
                continue
            if move.get("type") == "leave" and code not in started:
                leave(code, ws)
                away[code].pop(token, None)  # give up the seat for good
                await ws.close()
                break
            if move.get("type") == "react":
                now = time.monotonic()
                if move.get("emoji") in REACTIONS and now - last_react >= 1:
                    last_react = now
                    for socket in list(rooms[code]):
                        try:
                            await socket.send_json({"react": move["emoji"], "by": rooms[code].get(ws, "")})
                        except (WebSocketDisconnect, RuntimeError):
                            pass
                continue
            error, news = apply_move(code, ws, move)
            if error:
                await ws.send_json({"error": error})
            else:
                auction = auctions.get(code)
                if auction and move.get("type") in ("open", "bid"):
                    task = asyncio.create_task(countdown(code, auction, auction["ends"]))
                    clocks.add(task)
                    task.add_done_callback(clocks.discard)
                await broadcast(code, news)
    except WebSocketDisconnect:
        pass
    finally:
        leave(code, ws)
        await broadcast(code)
