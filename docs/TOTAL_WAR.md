# Total War rules

An extension of WARSIM 2042, used by every new campaign. Everything is AI-generated fiction. Weapons are
abstract game pieces: a range, a dice roll and an effect. Old campaigns on the classic start map play as before.

As in the rest of the game, the AI chooses and the code decides what is possible, rolls the dice and applies the limits. Without
an AI the rules play the sides.

## How hard pressed a side is

Every step the code works out a level from 0 to 3 for each warring side.

| It rises with | Level 1 | Level 2 | Level 3 |
|---|---|---|---|
| lost troops, lost ground (defender), an offensive that takes nothing (attacker), a lost high command or head of state | hard pressed | desperate | fighting for survival |

Ground won and a clear lead in losses bring it down again. Level 3 needs a loss of at least a quarter of the troops, or of the capital.

The level decides which **main effort** and **supporting effort** the leader can choose. The staff has to carry them out.

| Level | Defender | Attacker |
|---|---|---|
| 0 | hold the line, counterattack, strike the rear | take ground step by step, strike the rear |
| 1 | + sabotage and recruiting | + general offensive, sabotage and recruiting |
| 2 | counterattack, sabotage and recruiting, **eliminate the enemy command and head of state** | general offensive, strike the rear, sabotage and recruiting, eliminate the enemy command |
| 3 | the same, and all warheads | general offensive, sabotage and recruiting, eliminate the enemy command, and all warheads |

The enemy command can be hit only when somebody knows where it is. Otherwise the effort is **find the enemy command**: flights over the
capital, radio intercepts and covert groups look for it. A leader or a staff that was attacked moves, and has to be found again.

### When a side gives up

Nobody surrenders early. A side can capitulate only at level 3, after it has lost at least half of its troops, **and** for a grave reason:

- 70% of its troops are lost,
- its capital is in enemy hands,
- its head of state is dead or its high command destroyed,
- it was hit by nuclear weapons.

With an AI leader the leader alone decides, and may fight on. Dice decide only for sides played by the rules; more reasons and an
ultimatum raise the chance. A side that has lost 85% of its troops, or whose ground army is a remnant (11% of the troops it started the war with, or 17% against an enemy more
than twice as strong) capitulates in any case. An AI side that demands surrender sends an ultimatum, which the other leader reads.

### The final report

The turn in which a side capitulates is played to its end. The next turn is the **final report**: time stands still, and the
AI historian (role `god.chronicler`) writes who lost and why, what led to it, how the war was won, what comes next and where the
other states stand. The code counts the losses, the ground, the destroyed units and the larger weapons used, so the numbers never come
from the AI. Without an AI the rules write a shorter text.

The report belongs to the run in which the war ended, also when you asked that run to stop. The run then stops, an unlimited one too. The report opens in a window over the map of the final state. Close it to see the map;
click the last day or its event in the timeline to open it again. **Continue the game** goes on with ordinary turns.

## Units

| Unit | What it does | Range |
|---|---|---|
| Army depot | holds reserve units and recruits | |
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

### Supply

Every unit in the field lives from its own supplies, counted in days. A unit that holds uses half a day per day, an attack uses more for its
first three days. On the ground of its own state most of that arrives by itself, more near a depot or in a town. On enemy ground nothing does.

- **Depots** hold stock. It grows every week, more slowly when silos, refineries, railways, factories and ports are damaged. The railway evens it out
  between the depots. A hit burns a part of it.
- **Convoys** carry it to the troops: four columns for each side, about 400 km of road a week, less in mud, snow and disaster areas. One load feeds a full
  brigade for about 40 days or fills up four or five units nearby.
- **The command decides.** The leader sets the supply policy: the staff decides for each unit, convoys go to the front, units without supplies march back to
  the depots, or push on without them. The staff then sends each convoy (`supply`, `load`) and each unit (`fetch_supply`, `resupply`).
  When convoys go to the front, a unit without supplies that no convoy is free for may still march to supplies within 150 km.
- **Weak points.** Enemy troops, partisans and saboteurs within 12 km of the road can ambush a column; own combat troops nearby halve the danger. Convoys can be
  bombed and overrun, and the winner takes a part of the load, as in a captured depot. A lost column is replaced only after weeks, with people from a depot.
- A unit without supplies fights at 60% and loses morale. It attacks only when the leader chose to push on.

### Reserves

Nobody stays in the rear while the front breaks.

- **Reserve units** wait in the depots. At level 1 one of them leaves for the front each turn, at level 2 two, at level 3 all; at any level when the enemy is near.
- **Recruits and replacements** go from the depots to worn-out units that are not in contact with the enemy.
- **Guard battalions**: at level 2 a base within 150 km of the enemy arms almost half of its people, at level 3 every base does.
- **Units far from the front** march to the enemy. A third of the ground units, those nearest to the high command, may stay as a guard.
- Troops that rest and have supplies slowly regain their morale.

Units that wait inside a base or a headquarters have no icon of their own. Point at the host or select it to see them.

## Nuclear and biological weapons

Each side has very few. The staff can use one only when the leader releases it, and the leader can do that only at level 3
(biological: level 2) or after the enemy used the same kind, and only after real losses (15% of the troops, 30% for nuclear weapons). A side that is winning may not use them first. The worse the war goes, the more
often the **war council** insists: then the leader only chooses which weapon. A warhead can be aimed only at enemy territory, never where it would hit the side's own troops.
The effects are heavy losses in a large area, an area that stays dangerous for months or years and many civilian casualties. A disease can spread to
another area. All neighbours turn against the side that used it.

## Disasters and repairs

A disaster holds its area for a time that depends on its kind and severity, and fades in phases. The map shows the area, the phase
and the days that are left. Fighting within 25 km slows the recovery down.

| Disaster | Days (low, medium, high) | Phases |
|---|---|---|
| Nuclear fallout | 365, 730, 1460 | fallout, evacuation zone, restricted zone |
| Radioactive contamination | 120, 365, 1095 | the same |
| Weapon-borne epidemic | 90, 120, 180 | spreading, peak, under control, aftercare |
| Epidemic | 28, 60, 120 | the same |
| Poisoned water and soil | 10, 30, 75 | leak, clean-up, water ban |
| Flood | 10, 25, 50 | rising water, standing water, draining, clean-up |
| Large fire | 2, 7, 14 | burning, under control |

Troops in the area lose people and morale and march slowly; civilians suffer too. Hit installations cause disasters of their own: a
dam a flood, waterworks poisoned water, a refinery, factory or silo a fire, a nuclear plant contamination.

A damaged installation works again after a repair (a railway junction 14 days, a power plant 60, a dam 150). A destroyed one needs three
times as long to work in part. Nobody repairs under fire, and a destroyed nuclear plant stays a ruin.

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

## The start of a campaign

- **Borders.** Each catastrophe has borders of its own, of the neighbours and along the front.
- **Deployment.** What a state has is always the same, but units and bases stand elsewhere in every new campaign. Each side draws a centre of
  gravity (north, centre, south, wings...) and a depth. Brigades still cover the whole front, guns and command posts stand behind them,
  bases lie near towns in the rear, in range of the enemy where their weapons need it.
- **Checks.** Every deployment is checked: own firm ground, distance from the enemy, no open part of the front, weapons in reach. A bad one is
  drawn again. The number of the draw is stored in the campaign (`start_seed`); the API accepts it as `seed` to repeat a deployment.

## Where it is in the code

| File | Content |
|---|---|
| `scenarios/start_total_war.yaml` | the start map; it extends `start_dnieper_line.yaml` |
| `scenarios/borders_A.yaml`, `borders_B.yaml` | borders of the other two worlds; F uses those of the start map |
| `backend/warsim/deploy.py` | deployment of units and bases by chance |
| `backend/warsim/engine/total_war.py` | pressure, efforts, possible orders, neighbours, texts for the AI |
| `backend/warsim/engine/information.py` | information and disinformation |
| `backend/warsim/engine/special.py` | strikes, reconnaissance, covert action, warheads, upkeep, capitulation |
| `backend/warsim/engine/toll.py` | losses of each incident (before, lost) for the windows on the map |
| `backend/warsim/engine/logistics.py` | depots, convoys, ambushes, what the command decides about supply |
| `backend/warsim/engine/reserves.py` | reserves, replacements, guard battalions, rest |
| `backend/warsim/engine/disasters.py` | disaster areas, their schedules, repairs |
| `backend/warsim/engine/census.py` | people and equipment of every state over the whole game |
| `backend/warsim/storage/flags.py` | marks of the days that stand out |
| `backend/tests/test_total_war.py`, `test_long_war.py`, `test_logistics.py`, `test_toll.py` | tests |
