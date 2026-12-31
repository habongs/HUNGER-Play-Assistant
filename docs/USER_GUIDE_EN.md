# HUNGER Play Assistant v4.8.32-native — Complete English User Guide

> **Supported Languages:** English / 한국어 / 简体中文 / 日本語 (Live sync across in-game overlays, M-Map, Top Compass HUD & Web Dashboard)  
> **Default Local Dashboard URL:** `http://127.0.0.1:39421`  
> **Korean Manual:** [USER_GUIDE_KO.md](USER_GUIDE_KO.md) (`사용설명서.txt` included inside `Release.zip`)

---

## 0. What Is Play Assistant?

**Play Assistant** is a **100% free, local, pure-Rust native companion & click-through overlay** for `HUNGER`. Instead of constantly Alt-Tabbing to external map or wiki tabs mid-raid, it answers your key extraction decisions right on a **single screen**:

- *"Do I need this item right now for an active quest, or for an upcoming quest later in the chain?"*
- *"Is this a required crafting material for my tracked cosmetic (skin) blueprint or my 2 equipped professions?"*
- *"How much does this sell for in Gold / Silver / Copper at my Chateau Trader Reputation rank, and if my bag is full, which slot should I swap out?"*
- *"Which direction and how many meters away is my quest objective, boss spawn, locked vault, or open extraction dirigible?"*

### Core Safety & Fair-Play Guarantees
- **Zero Combat Assistance & Zero Game Intrusion:** Contains **zero** memory reading/writing, **zero** DLL injection or graphics hooks, **zero** packet inspection, **zero** game file modification, **zero** input macros, and **zero** combat assistance. It strictly reads visible UI pixels on your monitor.
- **Offline-First & Zero Telemetry:** No account, no login, no ads, and zero personal data uploads. All personal records (profiles, stash, quests, masteries, bookmarks) stay strictly on your PC under `%LOCALAPPDATA%\HungerLocalAssistant`. *(Network requests happen only when you explicitly view an uncached underground dungeon WebP tile for the first time, click manual MetaForge refresh, or click "Check for Updates".)*
- **Live Bag First (Zero Management Burden):** Stash scanning (`F4`) is completely optional! Even if you have **never** scanned your stash, live recognition of your **on-screen Bag (`Live Bag`) and Safe Pocket** gives you 100% working loot protection, full-bag swap advice, quest tracking, and compass navigation immediately.

---

## 1. Installation & 3-Minute Quick Start

### 1) Install or Run Portable (Choose One)
- **Recommended (Installer):** Run `PlayAssistant_Native_Setup.exe`
  - Pick **English** (or 한국어 / 简体中文 / 日本語) right on the first screen.
  - Installs in **1–2 seconds** with no admin UAC prompt and no Windows Update / Windows OCR hang (includes atomic SHA-256 payload verification and automatic rollback protection).
  - Creates Desktop & Start Menu shortcuts and registers a clean uninstaller in Windows **Installed Apps**.
  - **Updating:** Simply run the new `PlayAssistant_Native_Setup.exe` over your existing install. Your Stash, Quests, Profiles, Trader Reputations, and learned icons are **100% preserved** (legacy port `4173 → 39421` migrates automatically).
  - **Uninstalling (Installed Version):** Use Windows **Settings → Apps → Installed Apps → Play Assistant → Uninstall** or Start Menu **Play Assistant Uninstall** (removes only app binaries installed by Setup while keeping your personal DB safe).
- **Portable (Zero-Install):** Place `PlayAssistant.exe` in any folder and double-click it.
  - **Uninstalling (Portable Version):** Quit the app and delete `PlayAssistant.exe`.
- **Note on Windows SmartScreen:** Because this is a free indie tool without a paid commercial EV certificate, Windows may show a blue SmartScreen prompt. Click **More info → Run anyway** (you can verify exact SHA-256 hashes in `BUILD_TRUST_MANIFEST.json`).

### 2) Set HUNGER Display Mode (Required!)
- In HUNGER's graphics settings, set **Display Mode** to **`Borderless Windowed`**.
- Exclusive Fullscreen blocks Windows layered overlays and can cause stutter by OS design.

### 3) (Optional) Localization `.locres` / Patch Link
- Playing HUNGER in standard English requires **zero extra patch setup** — all 908 items, 48 quest chains, 61 boss spawns, and 9,100+ map pins are built right in!
- If you use a community localization `.locres`/`.zip` mod, open Dashboard (`http://127.0.0.1:39421`) → **`[⚙ Settings]`** to auto-detect Steam (`C:`–`Z:` drives) or pick a `.zip`/`.locres` in 1 click.

### 4) Ready to Raid Immediately! Optional Personal Sync Keys
You can jump straight into a raid right away (~352 common item & weapon icons are pre-embedded). Use the keys below whenever you want deeper personalization:
1. **`F5` (Sync Active Quests):** Open your in-game **Journal (`J`)** (any of the 4 tabs) or have the **top-right Quest Tracker** visible and press `F5`. Active quests sync automatically while already-passed story prerequisites (across the 48-quest DAG) and completed timed dailies are filtered out.
2. **`F4` → `Shift + F4` (Optional — Add Stash Stock):** Only needed if you want saved Stash quantities included alongside your Live Bag. Open Stash, scroll down gradually (~2 overlapping rows per step) pressing `F4` a few times, then press `Shift + F4` to commit.
3. **`[` (Left Bracket — Sync Professions, Masteries, Cosmetics & Chateau Crafting):**
   - Press `[` on the **Professions** tab → auto-saves your 2 equipped professions & levels.
   - Press `[` on the **Masteries** skeleton screen (hovering a branch reads allocated points) or sub-tree / **XP** tabs → syncs character level, XP, and actual skill ranks (`0–5`).
   - Press `[` while viewing a **Cosmetic (Skin)** blueprint's required materials → tracks those materials with purple `[S]` highlights.
   - Press `[` on a **Chateau Workbench / Refining** recipe → tracks profession materials with teal `[P]` highlights.

---

## 2. Complete Feature Guide (`v4.8.32-native`)

### ▶ Feature 1. Zero Alt-Tab In-Game Loot Decisions (Smart / Detailed Presets, Gold/Silver/Copper Colors & 5 Protected Essential Groups)
Hover any item or open Stash / Bag / Containers / Traders to get instant verdicts tailored to **your active quests, live bag & safe pocket, saved stash, professions, tracked skins, and trader reputation**:

- **3 Overlay Density Presets (Switch anytime at the top of `[⚙ Settings]`):**
  - **`Smart` (Default):** Keeps your game UI clean by drawing subtle top-left corner markers (**`◤+` Acquire / `◤!` Verify Count / `🔒` Protected**) only on actionable slots plus a compact **1–2 line hover verdict**. Hold **`Alt`** anytime to expand the full 5-line breakdown! When your bag hits **100% full**, background markers hide automatically and **only the single best bag slot to swap (`⇄`)** is highlighted.
  - **`Minimal`:** Shows compact hover cards only, with zero passive slot markers.
  - **`Detailed`:** Always displays classic full color-coded slot borders:
    - **Green / Red `[Q!]`**: Needed right now for an active quest *(Top Priority!)*
    - **Orange `[F]`**: Needed for a **Future** follow-up quest *(passed prerequisites auto-excluded)*
    - **Purple `[S]`**: Material for a tracked **Skin / Cosmetic** blueprint
    - **Teal `[P]`**: Material for your 2 equipped **Professions** (including next-tier promotion)
    - **Blue `[$]`**: High sell-value-per-slot loot
- **3-Tier Gold / Silver / Copper Currency (`100c = 1s`, `100s = 1g`):** Every price on hover cards and dashboard views renders in authentic coin colors (e.g., `1g 23s 45c`).
- **Automatic Zero-Config Protection for 5 Essential Item Groups (`v4.8.31–v4.8.32`):**
  Without maintaining manual exclusion lists, the following **5 essential groups (plus unpriced `0c` items)** are **automatically protected and excluded** from in-game *"Drop #1 Candidate"*, full-bag `⇄` swap sacrifice suggestions, Stash Cleanup disposal lists, and Post-Raid Triage *"Safe to Sell"*:
  1. **Ammunition** (all calibers & special ammo)
  2. **Healing & Medical Items** (all ampoules, bandages, dressings, blood bags, splints, braces, antidotes & tourniquets)
  3. **Repair & Armor Tools** (all cloth/leather/ceramic/steel/damascus armor plates, pincers & repair/utility tools)
  4. **All Quest Items** (every item tied to story, daily, weekly, monthly, or repeatable quests — even before you accept the daily!)
  5. **All Crafting, Refining & Cosmetic Materials + Blueprints/Recipes** (across all 9 professions and cosmetics, even before you equip or scan a profession)

---

### ▶ Feature 2. Quest Auto-Sync (`F5`) & Pre-Raid Briefing (`Tab 1`)
- Press `F5` on your **Journal (`J`)** or **top-right Quest Tracker** (no conflict with `F9`/`F10`).
- Includes complete English, Korean, Simplified Chinese, and Japanese walkthrough tips for all **48 story & exploration quest chains** (required keys, safe approaches, and co-run quest pairings), plus crisp English cadence tags (`Daily`, `Weekly`, `Monthly`, `Repeatable`).
- **Tab 1 (`Pre-Raid Briefing`)** summarizes your best target expedition map, keys to pack, and missing quest items on one screen.

---

### ▶ Feature 3. Scroll-Stitched Stash Mirror (`F4 → Shift+F4`), Chateau Trader Reputation Pricing & Post-Raid Triage (`Tab 2`)
- **Stash Mirror Board:** Scroll through your stash pressing `F4` to auto-align overlapping rows into one complete, duplicate-free Stash Board. Click any unrecognized **`?`** cell once to permanently teach its icon, then press `Shift + F4` to save.
- **Chateau 5-Trader Reputation (`Ranks I–V`) Live Sell Pricing:** Set your Reputation Rank (`I` to `V`, `+0%` to `+20%`) for **Eloise, Louis, Piro, Reynauld, and Mr. Sweet** in Tab 2 or the Item Drawer. Hover cards, bag swap math, triage profit, and stash cleanup update immediately, clearly distinguishing **Recorded Quotes** from **Reputation Estimates** (with the `80%–120%` vendor cycle roll range shown for reference).
- **Post-Raid Triage & Stash Cleanup:** Sorts extracted bag loot into **Quest Turn-In / Keep in Stash / Safe to Sell (+Est. Profit) / Verify**, automatically keeping all 5 essential protected item groups out of auto-sell (`Deposit Keep-Only` & `1-Click Undo` included).

---

### ▶ Feature 4. Raid Map (`M`), Instant Zero-Afterimage Map Close, 9,100+ Calibrated Pins & Boss Runs (`Alt+G`), 60fps Top Compass & Squad Share (`Tab 3`)
- **Instant Zero-Afterimage `M` / `Esc` Map Close (`v4.8.32`):** Pressing `M` in raid overlays your live red player arrow, active quest pins, and bookmarks. Pressing **`M` again or `Esc`** immediately hides **only** the map pins, map status bar, and map hover card on that exact tick with zero ghosting — while keeping your **3D first-person Top Compass HUD (`Always` / `Peek`)**, temporary pings, active route, and calibrated position seamlessly intact!
- **10-Layer In-Game `M`-Map Tactical Cycle (`Alt + G`):** While the `M` map is open, press `Alt + G` to cycle: **`Missing Materials → Boss Spawns (61) → Extractions (38) & Player Spawns (50) → Keys, Locked Doors (78) & Vaults (161) → Loose World Recipes & Weapons (341) → Hazard Traps (180) → Herbs → Ores → Fibers/Powder → Breakable Shortcuts & Campfires → Hidden`**.
- **Smooth, Monotonic-Paced 60fps 2-Row Split Top Compass (`v4.8.28–v4.8.32`):**
  - **Middle-Click** or press **`Alt + T`** on the map (auto-snaps to bosses, vaults, extracts, and gathering nodes) to place up to **24 temporary waypoints** (selecting any waypoint `#6–#24` as Primary immediately promotes it into your live 5-pin compass view!).
  - Combines directional-consistency 1-Euro filtering with live **extraction dirigible beacon (`◇↗ ###M`) triangulation** for rock-steady zero-jitter headings while stationary and crisp, lag-free tracking during fast turns.
  - Press **`Alt + C`** anytime to cycle **`My Pings Only → Story Quests → Daily/Weekly → All (2-Row Split)`**.
- **Multi-Floor Dungeon Maps, Route Optimizer & 24-Stop Squad Share (`PA-ROUTE:v1:`):**
  - **Tab 3 (`Quests & Map`)** includes sub-pixel calibrated surface & multi-floor underground maps (Sarlat Undercroft, Jacques Folly including northern negative-coordinate rooms, and The Pit), item/recipe drop search, 1-click **`💀 Boss Run`**, multi-floor shortest route optimization, and **24-stop `PA-ROUTE:v1:` squad share codes** that preserve exact underground floors across maps without changing your active map during validation. (Compact screens like `1366×768` automatically fold upper filter bars so the map canvas is immediately visible!)

---

### ▶ Feature 5. One-Key `[` Scanner for Cosmetics, Masteries, Professions & Chateau Crafting (`Tab 4`)
- Pressing **`[`** automatically detects which menu is open to sync Cosmetic blueprint materials (`[S]`), Abilities/Masteries/XP/Professions, or Chateau Workbench recipes (`[P]`).
- Game OCR language and UI display language are decoupled — scanning Korean/bilingual or English game clients works reliably regardless of which UI language (`EN / KO / ZH / JA`) you display.

---

### ▶ Feature 6. Custom 5-Branch Mastery Planner & In-Game Next-Skill Overlay (`Tab 5`)
- Starts completely blank by default (never pre-fills random skills you didn't pick).
- In **Tab 5 (`Mastery Planner`)**, **Left-Click (`+1`) / Right-Click (`-1`)** skill tiles across all 5 branches to design your build (supports community presets, **Lv.100 Prestige permanent Tier-7 `0pt` carryover skills**, `+ / −` single-point edits on owned skills, and `PA-BUILD` share codes).
- Press **`[`** on the in-game Masteries screen to overlay numbered next-skill badges right on the game UI.

---

### ▶ Feature 7. Clickless 6-Way Radial Wheel (`\`), Instant Hide (`F6`), AI Copilot (`Ctrl+K`) & Resizable Layout
- **6-Way Radial Wheel (`\`):** Hold **`\`** (remappable to mouse side buttons `MB4`/`MB5`), flick toward any of 6 actions (`F6 Hide / F5 Quests / ] Map / F4 Stash / [ Growth / Shift+F4 Save`), and release.
- **Instant Full Hide (`F6`):** Hide or restore all in-game overlays instantaneously before PvP/combat.
- **AI Tactical Copilot (`Ctrl+K`):** Natural-language route building, Mastery tree assembly, and custom patch item registration with preview + 1-click undo.
- **Excel-Style Resizable Panels:** Drag any panel splitter or Stash Mirror border in the dashboard to resize (double-click to reset).

---

## 3. One-Page Hotkey Cheatsheet

| Hotkey | Action |
| :--- | :--- |
| **`F4`** | Scan Stash / Bag (scroll ~2 overlapping rows & repeat to auto-stitch — optional) |
| **`Shift + F4`** | Commit scanned Stash inventory to local DB |
| **`F5`** | Auto-sync active/completed Quests from Journal (4 tabs) or top-right tracker |
| **`[`** | Unified scan for Professions, Masteries, XP, Cosmetics & Chateau Crafting + Skill order overlay |
| **`M`** | Auto-overlay live player arrow, Quest & Bookmark pins; **`M`/`Esc` instantly clears map overlay while keeping 3D Top Compass HUD** |
| **`Alt + ]`** | Toggle automatic `M`-map detection vs. manual `]` map toggle |
| **`Alt + G`** | *(While `M` map is open)* Cycle 10 tactical/gathering node layers (Missing Mats, Bosses, Extracts, Vaults, Recipes, Traps, Herbs, Ores, etc.) |
| **`Middle-Click` / `Alt + T`** | Place / remove temporary raid waypoint (snaps to nodes, up to 24 stops, synced to 60fps Top Compass) |
| **`Alt + B` / `Alt + Shift + B`** | Save permanent Bookmark / save permanent personal Gathering Spot (`❖`) |
| **`Delete` / `Alt + X`** | Delete hovered user pin on the map |
| **`Alt + C`** | Cycle Top Compass filter (`My Pings → Story → Daily/Weekly → All 2-Row Split`) |
| **`Hold Alt`** | Expand full 5-line detailed hover card while in `Smart` preset |
| **`Hold Alt + /`** | Peek in-game hotkey cheat bar while held |
| **`\` (Backslash)** | Clickless 6-way radial action wheel (remappable to `MB4`/`MB5`) |
| **`Alt + V`** | Peek Top Compass HUD (when `Peek` display mode is selected) |
| **`F6`** | Instantly hide / restore all in-game overlays |

> **Screenshots & OBS Recording Tip:** For streaming privacy, overlays are excluded from screen capture (`WDA_EXCLUDEFROMCAPTURE`) by default. To show hover cards and the compass HUD in screenshots or OBS, enable **`[⚙ Settings]` → `Show overlay in screen recording / OBS`**.

---

## 4. Bug Reports, Feedback & Integrity Verification

- **In-App Feedback:** Click **`[Feedback]`** in the top-right bar, Briefing tab, or Settings drawer (1-click copy for contact & non-personal build diagnostics).
- **Discord:** `thirty30.`
- **Email:** `gasigogi14@gmail.com`
- **SHA-256 & Build ID Verification:** Check `BUILD_TRUST_MANIFEST.json` inside the Release ZIP or open `[⚙ Settings]` → Build Identity to verify exact file hashes.
