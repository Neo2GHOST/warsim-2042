# Total War rules

An extension of WARSIM 2042, used by the start map **Dnieper Line: Total War**. Everything is AI-generated fiction. Weapons are
abstract game pieces: a range, a dice roll and an effect. The classic start map and old campaigns play as before.

As in the rest of the game, the AI chooses and the code decides what is possible, rolls the dice and applies the limits. Without
an AI the rules play the sides.

## How hard pressed a side is

Every step the code works out a level from 0 to 3 for each warring side.

| It rises with | Level 1 | Level 2 | Level 3 |
|---|---|---|---|
| lost troops, lost ground (defender), an offensive that takes nothing (attacker), a lost high command or head of state | hard pressed | desperate | fighting for survival |

The level decides which **main effort** and **supporting effort** the leader can choose. The staff has to carry them out.

| Level | Defender | Attacker |
|---|---|---|
| 0 | hold the line, counterattack, strike the rear | take ground step by step, strike the rear |
| 1 | + sabotage and recruiting | + general offensive, sabotage and recruiting |
| 2 | counterattack, sabotage and recruiting, **eliminate the enemy command and head of state** | general offensive, strike the rear, sabotage and recruiting, eliminate the enemy command |
| 3 | the same, and all warheads | general offensive, sabotage and recruiting, eliminate the enemy command, and all warheads |

### When a side gives up

Nobody surrenders early. A side can capitulate only at level 3, after it has lost at least half of its troops, **and** for a grave reason:

- 70% of its troops are lost,
- its capital is in enemy hands,
- its head of state is dead or its high command destroyed,
- it was hit by nuclear weapons.

With an AI leader the leader alone decides, and may fight on. Dice decide only for sides played by the rules; more reasons and an
ultimatum raise the chance. A side that has lost 85% of its troops has no army left and capitulates in any case.

### The final report

The turn in which a side capitulates is played to its end. The next turn is the **final report**: time stands still, and the
AI historian (role `god.chronicler`) writes who lost and why, what led to it, how the war was won, what comes next and where the
other states stand. The code counts the losses, the ground, the destroyed units and the larger weapons used, so the numbers never come
from the AI. Without an AI the rules write a shorter text.

The run then stops, an unlimited one too. The report opens in a window over the map of the final state. Close it to see the map;
click the last day or its event in the timeline to open it again. **Continue the game** goes on with ordinary turns.

## Units

| Unit | What it does | Range |
|---|---|---|
| Air base, missile base | home of aircraft and missiles; its condition (0 to 100%) falls when hit and is slowly repaired | |
| Fighters | patrol: stop aircraft, UAVs and missiles | 300 km |
| Strike aircraft | attack units and installations | 350 km |
| Spy plane | finds units, bases and leaders around a place | 700 km |
| UAV unit (reconnaissance, strike) | the same close to the front | 130 km, 120 km |
| Medium and long-range missiles | attack units, bases, installations and, from level 2, leaders | 450 km, 1500 km |
| Saboteurs | sent by headquarters behind the lines; damage units, bases and installations | 30 km |
| Collaborators | civilians won over by radio on enemy territory; report, sabotage, and take up arms as partisans when there are 60 of them | 30 km |

Sorties and missiles are limited and come back slowly. Air defence within 45 km of the target can stop an attack. Security
forces hunt covert groups all the time.

Units that wait inside a base or a headquarters have no icon of their own. Point at the host or select it to see them.

## Nuclear and biological weapons

Each side has very few. The staff can use one only when the leader releases it, and the leader can do that only at level 3
(biological: level 2) or after the enemy used the same kind. A warhead can be aimed only at enemy territory, never where it would hit the side's own troops.
The effects are heavy losses in a large area, a zone that stays dangerous for weeks and many civilian casualties. A disease can spread to
another area. All neighbours turn against the side that used it.

## Information war

Each turn a leader can spread up to three pieces of information, **to everyone** or **in confidence to one state**, neighbour, ally or enemy.
The leader decides whether each one is true.

| Topic | Effect when it is believed |
|---|---|
| troops | a lie to the enemy: a force that does not exist appears among its contacts; the truth to a state fighting the same enemy: it gets the best contacts; the truth to the enemy: it betrays one of the side's own units |
| conduct of the enemy | neighbours turn against the enemy |
| own strength | neighbours respect the side more, the morale of enemy units falls a little |
| other | words only |

Every side has a level of trust, 60% at the start. True information raises it a little and is believed more often. A lie can be believed, doubted
or uncovered; an uncovered lie costs trust and the favour of neighbours. The receivers do not learn from the game whether something is true.
You see it in the tab Chronicle, under *Information war*.

## Neighbours

Every neighbouring state has an attitude to each warring side, from -1 (hostile) to +1 (obedient), and its own units that wait in its headquarters.

- **Interests.** Some power plants, dams, refineries and waterworks in the war zone supply a neighbour. When one is damaged or the
  fighting comes close, the neighbour can send troops to guard it. Whoever damages it loses the neighbour's favour.
- **Entering the war.** A neighbour can declare war when its guards or its supplies were hit or after a weapon of mass destruction was used.
  It then plays as a full side with its own AI.
- **Persuasion.** The warring sides can promise, threaten or manipulate. Manipulation is strong, but it can be uncovered.
  From +0.3 a neighbour can lend a unit, from +0.7 it cannot refuse help.

## Where it is in the code

| File | Content |
|---|---|
| `scenarios/start_total_war.yaml` | the start map; it extends `start_dnieper_line.yaml` |
| `backend/warsim/engine/total_war.py` | pressure, efforts, possible orders, neighbours, texts for the AI |
| `backend/warsim/engine/information.py` | information and disinformation |
| `backend/warsim/engine/special.py` | strikes, reconnaissance, covert action, warheads, upkeep, capitulation |
| `backend/tests/test_total_war.py` | tests |
