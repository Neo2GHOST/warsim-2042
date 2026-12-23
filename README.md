# WARSIM 2042

![AI plays both sides and God; you can step in at any moment and change the story](docs/images/title.png)

**A war simulation that plays itself.** Multiple AIs command the armies, play the neighbouring states and the in-game God, invent what goes wrong,
decide the battles and write the chronicle. You choose the world, watch the map day by day, and may rewrite history and change the future
whenever you like.

**Gameplay here:** > > > https://youtu.be/-5uvr82fICs < < <

![Browsing a campaign: units, borders and events change from day to day](docs/images/demo.gif)

> WARSIM 2042 is an AI-generated work of fiction. All states, leaders, armed forces and events are invented; only the geography is real.

## The idea

Every side is played by its own AI, and none of them knows the whole truth. Above them stands God, another AI, who knows
what is true and decides what really happens. The war goes round in a loop, and each turn is one step of the game, for example a day or a week:

1. **God tells each side what it can know.** Every side gets its own picture of the world: its own forces, reports about the enemy (late,
   imprecise or wrong), messages from other states and the public chronicle of the last turn. The program works out what could be seen; the AI writes the report.
2. **Each side writes down what it wants to do.** Its AI leader sets the strategy and its AI staff turns it into orders for the units. The
   sides decide at the same time and do not see each other's plans.
3. **The world adds what nobody planned.** Meanwhile another AI invents accidents, outbreaks, bad weather or unrest, and states outside the war
   trade, negotiate, impose sanctions or spy.
4. **God decides what really happened.** Plans meet reality: units move, clash and run out of supplies. The program works out the odds and
   rolls the dice, and God decides who wins each battle and at what cost, within limits.
5. **God writes it down.** The chronicle tells the story of the turn, and new reports go to the sides. The next turn starts from there.

```mermaid
%%{init: {"flowchart": {"wrappingWidth": 420, "rankSpacing": 40}}}%%
flowchart TD
    R["<b>1. God reports</b><br/>each side learns only what it could find out"]
    A["<b>2. Side A</b><br/>strategy and orders"]
    B["<b>2. Side B</b><br/>strategy and orders"]
    W["<b>3. The world</b><br/>unexpected events, other states"]
    G["<b>4. God decides what really happened</b><br/>the program moves units and rolls the dice,<br/>God decides the battles"]
    C["<b>5. God writes the chronicle</b><br/>the story of this turn"]
    U(["<b>You</b><br/>watch, or change anything"])

    R -->|"what A knows"| A
    R -->|"what B knows"| B
    R --> W
    A -->|"plans"| G
    B -->|"plans"| G
    W -->|"events"| G
    G --> C
    C ==>|"next turn"| R
    C -.- U
```

## The story

In the 2030s a global catastrophe broke the old order. States fell apart, borders moved, food and fuel ran short. In 2042 new powers
fight over what is left. Three catastrophes are available, and each leads to a different world with borders of its own:

| Scenario | What happened |
|---|---|
| **The Cascade** | A pandemic, then a solar storm that destroyed the power grid |
| **The Grey Decade** | A long pandemic; illness and outbreaks never quite end |
| **The Year Without Summer** | A volcanic winter with frost, failed crops and hunger |

## The war

Two states fight along a front east of the Dnieper: the Dnieper Union defends itself, the Eastern Directorate attacks.

- **Forces.** Infantry, tanks, artillery and air defence on the ground; air bases, aircraft, UAVs and missiles; saboteurs and collaborators
  behind the lines; a few nuclear and biological weapons as a last resort.
- **Supplies and reserves.** Convoys bring supplies from the depots and can be ambushed. Reserve units and recruits wait in the depots.
- **Escalation.** The harder a side is pressed, the harsher it fights.
- **Neighbours.** They have their own troops and interests and can be drawn into the war.
- **Information.** The sides spread true and false information, to everyone or to one state.
- **Disasters.** Strikes and accidents cause fires, floods, epidemics or contamination that last for days or years.
- **The end.** One side capitulates, never early or without a grave reason. The game stops with a final report: who lost and why, the
  losses, the weapons used and what comes next.

See [the rules](docs/TOTAL_WAR.md).

## Quick start (Windows)

1. Install [Python 3.12 or newer](https://www.python.org/downloads/) and tick *Add python.exe to PATH*.
2. Download **WARSIM-2042.zip** from the [Releases](../../releases) page and unpack it.
3. Double-click **`start_warsim.bat`**.

The first start installs the Python packages (about a minute). Then the game opens in your browser at `http://127.0.0.1:8765/`. Later starts
take a few seconds. Closing the black window stops the game.

A short intro shows you around, using **Campaign 6**, a sample of 102 steps played by AI. It is from an older version, without air
forces, missiles and supply convoys. You can explore it, replay it and read every prompt
**without any AI installed**.

<details>
<summary>Starting from the source code instead</summary>

Clone or download this repository and double-click `start_warsim.bat`. You also need [Node.js](https://nodejs.org/) 20.19 or newer. The first
start downloads about 80 MB of public map data and builds the map and the GUI, which takes a few minutes. Manual steps are in
[docs/DEVELOPMENT.md](docs/DEVELOPMENT.md).
</details>

<details>
<summary>If it does not start</summary>

- The window stays open and says what is missing.
- Windows may warn about a file downloaded from the internet. The script is plain text; you can read it in Notepad first.
- If port 8765 is taken, run `start_warsim.bat 8800` in a command prompt.
- If the installation was interrupted, delete the folder `.venv` and start again.
</details>

## Connect an AI

To generate new days as intended, the game needs a language model. Without one, simple rules decide: fast, but with little story.

### Local model, free

1. Install [LM Studio](https://lmstudio.ai/) and download a model. The game is tuned for `google/gemma-4-26b-a4b-qat`.
2. Start the LM Studio server. The game expects port **1235**; either set that port in LM Studio or change the address in **⚙ AI**.
3. On a GPU with 24 GB, load the model with **4 parallel tasks** and a **context of 60k tokens** in total (about 15k per task). The complete
   settings are listed in **⚙ AI** under *Recommended settings*. If no model is loaded, the game loads it with 4 tasks and this context.
4. In **⚙ AI** press **Can it play?** The game tries the model on every task and tells you whether it is good enough.

![AI settings with the result of the exam](docs/images/ai.jpg)

| Model size | What to expect |
|---|---|
| under 14B | not recommended: orders and battle results often make no sense |
| 14B to 25B | the minimum |
| over 25B | recommended; Gemma 26B with the recommended settings needs a GPU with 24 GB and takes about a minute per step on an RTX 4090 |

A larger model is also slower. The whole model has to fit into the memory of your GPU (VRAM); if it does not, the game will be very slow.
The exam estimates how long one step will take.

Other servers with an OpenAI-compatible API can be added as well.

### Claude, paid

Sign in with `ant auth login` or set `ANTHROPIC_API_KEY`, restart the game and choose the provider `anthropic` for the roles you want in **⚙ AI**.
Every call costs money; a limit per step and per run can be set on the same page.

## Playing

### Create a campaign and run it

Choose the catastrophe, create the campaign and press **Run**. The units and bases of all states are deployed differently in every new
campaign. Set how many days to play, or let it run until you stop it.
One step can cover hours, a day or a week. The run can pause by itself at a key moment.

![The Run window](docs/images/run.jpg)

### Follow the war

- **Timeline** lists the days. The chosen day shows its main events, with lines to the places on the map.
  Round signs mark days with nuclear or biological weapons, a capitulation, a killed leader, mass casualties, great damage or a disaster.
- **Every day plays scene by scene**: units march, weapons strike, battles are fought. The map moves and zooms to each scene by itself. Move the map
  to take over, switch *camera* off to keep it still, or skip to the end of the day. New days wait until the shown one has been played.
- **Losses are counted on the spot**: a small window in the colours of the sides shows soldiers, tanks, aircraft, supplies and buildings
  (`1 470 − 125 = 1 345`); civilians only as `−17`, nobody counts who is left. In the view of a side the losses of the others are rough.
- **Labels** in the free space of each state show its troops, vehicles, bases, warheads and civilians: what is left and what there was in the whole game.
- **Disaster areas** are marked with their phase and the days left until recovery.
- **Units** leave trails in the colour of their side, which fade with age. Fires, battles and refugees stay on the map for a while.
- **Borders** move as the war goes on.
- **Chronicle** tells the day as a news report; **Orders** and **Outcomes** show what was planned and what came of it.

![The chronicle of a day](docs/images/chronicle.jpg)

### See what each side sees

No side knows everything. Each one gets reports about its enemy that are late, imprecise or simply wrong, and its AI decides from
those alone. Put two views next to each other and compare them.

![The same day as seen by both sides](docs/images/fog.jpg)

### Change history

Move units, redraw borders, change the terrain, add events, or rewrite orders and reports. Then let the war continue from that day.
Changes can be undone.

![Editing a unit on the map](docs/images/inspect.jpg)

### Look behind the scenes

**Prompts** shows every question sent to the AI and its full answer.

![Prompts and answers of the AI](docs/images/prompts.jpg)

### Record it

**Present** hides the panels and leaves a full-screen map with captions, ready for OBS or another screen recorder.

![Presentation mode](docs/images/present.jpg)

### Music

The game starts with its main theme, then seven tracks follow each other by chance, never the same one twice in a row. The speaker button in the top bar turns it off, the slider next to it sets the volume, and the game
remembers both. Browsers allow sound only after the first click or key press on the page.

The scenes of a day have sounds of their own: marches, engines, shots, impacts, alarms, crowds. There are 43 kinds,
each in several variants that take turns by chance. **sounds** next to the playback
buttons turns them off and sets their volume.

## How it works

| Who | What the AI decides |
|---|---|
| Leader and staff of each side | strategy, public statements, one order for every unit |
| Other states | trade, aid, diplomacy, sanctions, espionage |
| The world | accidents, weather trouble, outbreaks, unrest |
| God | who wins each battle, what was destroyed, what each side learns, the chronicle |

The program keeps the AI within limits. It knows where every unit is, how far it can move, what it can see and how strong it is, and it rolls
the dice. The AI only gets options that are possible, and an answer that breaks the rules is rejected. If one AI role fails, simple rules
take over for that task.

Everything runs on your computer. Nothing is sent anywhere unless you connect a remote AI. Campaigns are saved in the folder `campaigns/`, keys
entered in the settings in `config/secrets.local.yaml`; neither is part of the repository.

## Limits

- The interface and all texts are in English.
- The start script is for Windows. The game itself is Python and a web page; other systems are untested.
- The AI can still be wrong or repeat itself, and small models more so.
- The war always starts between the same two states, with a front east of the Dnieper.

## Licence

The game is released under the [MIT licence](LICENSE). Map data, fonts and libraries keep their own licences, see Credits.

## Credits

Soundtracks: generated with Google AI. Sounds of the scenes: from CC0 recordings on OpenGameArt, see [PROVENANCE.md](frontend/src/assets/sfx/PROVENANCE.md).
Map data: [Natural Earth](https://www.naturalearthdata.com/) (public domain), [GeoNames](https://www.geonames.org/) (CC BY 4.0),
NOAA ETOPO1 (public domain); details in [world/PROVENANCE.md](world/PROVENANCE.md). Fonts: [PROVENANCE.md](frontend/public/fonts/PROVENANCE.md).
Built with FastAPI, React, MapLibre, H3 and milsymbol.

For developers: [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md) and the design document [DESIGN.md](DESIGN.md) (in Czech).
