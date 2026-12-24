# Pictures of events

The most important events of a day can get a picture, drawn by a small image model on your own GPU. Everything runs on your computer.
The game runs the same without it.

## What gets a picture

Strikes that hit something, nuclear and biological weapons, disasters and the people who die in the affected areas later, epidemics, accidents,
fires, riots and protests, sabotage and terrorist attacks, desertion, refugees, propaganda, statements of leaders and a capitulation.
Movements, ordinary battles and strikes without effect get none, and neither does an event that no picture can show.
Several events at one place share one picture. A turn has up to 12 pictures; the limit can be changed.
All people are invented. Every picture carries a small *AI* mark.

## Installation

You need Windows, an NVIDIA GPU and about 12 GB of disk space. In the folder of the game:

```powershell
.venv\Scripts\python tools\get_image_generator.py
```

The script downloads about 11 GB into `imagegen/`, checks every file against its SHA-256 and unpacks the program. An interrupted download continues
when you start it again. Then restart the game; **⚙ AI** shows *image generator ready*.

| Part | Source | Licence |
|---|---|---|
| program `sd-server` | [stable-diffusion.cpp](https://github.com/leejet/stable-diffusion.cpp), release `master-1300-43c763e` | MIT |
| Z-Image-Turbo Q8 | [leejet/Z-Image-Turbo-GGUF](https://huggingface.co/leejet/Z-Image-Turbo-GGUF) | Apache 2.0 |
| Qwen3-4B Q4_K_M (reads the description) | [unsloth/Qwen3-4B-GGUF](https://huggingface.co/unsloth/Qwen3-4B-GGUF) | Apache 2.0 |
| image decoder `ae.safetensors` | [Comfy-Org/Z-Image-Turbo](https://huggingface.co/Comfy-Org/Z-Image-Turbo) | Apache 2.0 |

The files are not part of the game and the program is not signed.

## Settings

In **⚙ AI**, section *Pictures of events*:

- **after every turn**: a turn takes half a minute to a minute longer, depending on the number of pictures, the day is played with its pictures;
- **all at once when the run ends**: the models change only once; the pictures appear when the run is finished;
- **never**.

The button under the events of a day in the **Timeline** draws the pictures of that day, also in older campaigns.

## How it works

1. The rules choose the events; the language model describes one scene for each and may leave out what cannot be drawn (role `god.illustrator`).
2. If the GPU has less than 10 GB free (`need_mb`), the language model is unloaded from LM Studio. The two models never work at the same time.
3. The image model draws 800 × 608 pictures, about two seconds each.
4. The language model is loaded again with the settings it had.

If anything fails, the turn is kept without pictures and the reason is in the log of the run. Pictures are stored in the campaign, about 100 kB each.
With another server than LM Studio the game cannot unload the model; there has to be enough free memory for both.

Paths and other values can be changed in `config/ai.yaml` under `pictures:` (`program`, `diffusion_model`, `text_encoder`, `vae`, `width`, `height`, `steps`).
