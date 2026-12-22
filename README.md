# WARSIM 2042

**A war simulation that plays itself.** Multiple AIs command the armies, plays the neighbouring states, plays the in-game GOD, invents what goes wrong, decides the
battles and writes the chronicle. You choose the world, watch the map day by day and may rewrite history and change the future whenever you like.

**Gameplay here:** > > > https://youtu.be/-5uvr82fICs < < <

![Browsing a campaign: units, borders and events change from day to day](docs/images/demo.gif)

> WARSIM 2042 is an AI-generated work of fiction. All states, leaders, armed forces and events are invented; only the geography is real.

## The story

In the 2030s a global catastrophe broke the old order. States fell apart, borders moved, food and fuel ran short. In 2042 new powers
fight over what is left. Three catastrophes are available, and each leads to a different world:

| Scenario | What happened |
|---|---|
| **The Cascade** | A pandemic, then a solar storm that destroyed the power grid |
| **The Grey Decade** | A long pandemic; illness and outbreaks never quite end |
| **The Year Without Summer** | A volcanic winter with frost, failed crops and hunger |

## Quick start (Windows)

1. Install [Python 3.12 or newer](https://www.python.org/downloads/) and tick *Add python.exe to PATH*.
2. Download **WARSIM-2042.zip** from the [Releases](../../releases) page and unpack it.
3. Double-click **`start_warsim.bat`**.

The first start installs the Python packages (about a minute). Then the game opens in your browser at `http://127.0.0.1:8765/`. Later starts
take a few seconds. Closing the black window stops the game.

A short intro shows you around, using **Campaign 6**, a sample of 102 steps played by AI. You can explore it, replay it and read every prompt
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
3. In **⚙ AI** press **Can it play?** The game tries the model on every task and tells you whether it is good enough.

![AI settings with the result of the exam](docs/images/ai.jpg)

| Model size | What to expect |
|---|---|
| under 14B | not recommended: orders and battle results often make no sense |
| 14B to 25B | the minimum |
| over 25B | recommended; Gemma 26B needs about 18 GB of GPU memory and takes about a minute per step on an RTX 4090 |

A larger model is also slower. The whole model has to fit into the memory of your GPU (VRAM); if it does not, the game will be very slow.
The exam estimates how long one step will take.

Other servers with an OpenAI-compatible API can be added as well.

### Claude, paid

Sign in with `ant auth login` or set `ANTHROPIC_API_KEY`, restart the game and choose the provider `anthropic` for the roles you want in **⚙ AI**.
Every call costs money; a limit per step and per run can be set on the same page.

## Playing

### Create a campaign and run it

Choose the catastrophe and the start map, create the campaign and press **Run**. Set how many days to play, or let it run until you stop it.
One step can cover hours, a day or a week. The run can pause by itself at a key moment.

![The Run window](docs/images/run.jpg)

### Follow the war

- **Timeline** lists the days. The chosen day shows its main events, with lines to the places on the map.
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

A soundtrack plays in a loop. The speaker button in the top bar turns it off, the slider next to it sets the volume, and the game
remembers both. Browsers allow sound only after the first click or key press on the page.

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
- There is one start map so far, with fronts along the Dnieper.

## Licence

The game is released under the [MIT licence](LICENSE). Map data, fonts and libraries keep their own licences, see Credits.

## Credits

Soundtrack: generated with Google AI.
Map data: [Natural Earth](https://www.naturalearthdata.com/) (public domain), [GeoNames](https://www.geonames.org/) (CC BY 4.0),
NOAA ETOPO1 (public domain); details in [world/PROVENANCE.md](world/PROVENANCE.md). Fonts: [PROVENANCE.md](frontend/public/fonts/PROVENANCE.md).
Built with FastAPI, React, MapLibre, H3 and milsymbol.

For developers: [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md) and the design document [DESIGN.md](DESIGN.md) (in Czech).
