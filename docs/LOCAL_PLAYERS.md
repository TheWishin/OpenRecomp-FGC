# Two players on one PC

Tekken 4 and Tekken 5: Dark Resurrection support two local players on a shared
keyboard, a keyboard and controller, or two controllers. Open **Pad bindings**
and change **Players on this PC** with Left/Right, Confirm, or a click.

| Choice | Player 1 | Player 2 |
|---|---|---|
| One player | Keyboard and first controller | Second controller, if connected |
| Keyboard + controller | Keyboard | First controller |
| Keyboard + controller, Who is player 1? = Controller | First controller | Keyboard |
| Two on the keyboard | First key set | Second key set |
| Two controllers | Keyboard and first controller | Second controller |

Close the game before editing. Opening the page changes nothing. Both keyboard
tabs remain available for editing; a keyboard that is turned off says **not in
use**. Every device tab shows its player. Change tabs with LT/RT (L2/R2 or
PgUp/PgDn), or click a tab. Drag the tab strip to reach more devices.

An existing setup outside these choices appears as **Custom**. The first change
asks before replacing it. Choose **Custom** to restore its routing: the setup is
remembered inside `controls.ini`. Existing keys, controller choices and comments
are kept so walking through the choices and returning restores your previous
setup. Keys you deliberately edit in between remain your new keys.

For keyboard + controller, **Who is player 1?** moves the keyboard's keys with
the keyboard player. Swapping back brings those keys back too. Tekken 5: DR uses
the same `controls.ini` as its own launcher; each launcher reads the other's
standard choices.

## Keyboard keys

Select a keyboard tab, select an action and confirm to capture a key. Esc cancels
capture. Reset and presets work on either keyboard tab. If resetting makes the
players share keys, the page warns you and offers separate keys.

**Two on the keyboard** fills missing bindings with separate sets. The help on
the setup rows shows the directions and four attack keys actually saved for
each player. Your existing keys take priority. New directions use a free group:
arrow keys, WASD, IJKL, TFGH, or number pad 8/4/5/6. New attack keys use a free
two-by-two group. A choice that cannot give both players separate keys is skipped
with a short message, so you can keep moving through the choices.

With no custom keys, the usual shared-keyboard pair is:

| Action | Player 1 | Player 2 |
|---|---|---|
| Up / Down / Left / Right | W / S / A / D | Arrow keys |
| 1 / 2 / 3 / 4 | U / I / J / K | Num4 / Num5 / Num1 / Num2 |

Num Lock must be on for the number pad. Leaving **Two on the keyboard** returns
the keys you had before, unless you changed them yourself while using that setup.
Some keyboards limit simultaneous keys. Try both players holding directions and
attacks together; a different binding can help when a combination is missed.

## Online play

Online Tekken 4 always uses player 1's keyboard and controller.

Tekken 5: DR has one local player online. **Online player** offers **Automatic**,
**P1** and **P2**. Automatic keeps the game's usual device rule; normally it
follows the device pressed last, while a custom controller choice can restrict
it. Only one of you should use the controls during an online match.

Every change under **Players on this PC**, including **One player**, returns
**Online player** to **Automatic**. Choose P1 or P2 yourself to keep online input
with that local player's devices. An explicit choice stays visible in every
setup, so you can always select Automatic again. It does not change your offline
bindings.
