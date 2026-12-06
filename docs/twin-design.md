# Design rules for the twin screen

These rules are binding for every PR that changes what the twin shows: the route `/projects/:id/twin`, the code in `web/src/twin/`, and the film shots recorded from it. Johannes decided them on 2026-12-05 (Pacific) in the design sessions, after he rejected the first twin as dark and overloaded with text. According to Johannes, Elias agreed on the same day that the twin screen follows these rules where they differ from the design system of the app.

A PR that breaks a rule is rewritten before it is merged, like a PR that breaks the architecture in [AGENTS.md](../AGENTS.md#architecture-binding-for-every-pr).

Only Johannes changes a rule in this document. A PR that needs an exception names the rule in its description, says what the screen shows with and without the change, and stays unmerged until Johannes has answered. A choice between visible variants goes to Johannes as one comparison picture: the same view, the variants side by side, labelled A and B.

## What the screen is for

A city planner or a juror opens the twin and understands within a few seconds what the worst cases do to the city and what the plan changes.

- The city fills the screen. Controls and text take as little of it as they can.
- The city is a light model city, in the manner of a map app or a city-building game. The screen does not look like a control room: no dark start state, no neon colours, no wall of panels.
- Text shows when someone asks for it. At the start the screen shows one bar and one statement.
- One subject has one colour and one form in the scene, in the bar, in a legend and in the film.

## 1. World: the model city

Decision: world W3 "model city" as a three.js scene.

- The default look is the model city, the look `model` in `web/src/twin/look.ts`: ground coloured by land cover, cream walls, terracotta roofs on buildings under 10 m, light roads, green trees, a light blue sea. The roof colour follows the building height. Johannes chose this over roof colours taken from the aerial photo.
- The twin starts by day. Day, golden hour and night are times of day of the same city, set by the time switch. They are not themes, and the scene does not follow the light or dark setting of the system.
- The aerial photo is a ground the user switches to. The photoreal look (textured facades, the photo on roofs) and the Google 3D tiles are worlds behind a switch. None of them is the default.
- The model look keeps its picture calm: contact shade by distance and a soft blur at the upper and lower edge of the frame; no film tone curve and no vignette.
- Credits stay on screen while their source shows: "Obra derivada de PNOA 2024 CC-BY 4.0 scne.es" for the aerial photo and for the surroundings of the model city that are drawn from it, Google's credits on the 3D tiles.

## 2. Surface: one bar and one statement

Decision: surface O2 "one bar", as the default.

- The persistent surface has two parts: one bar at the bottom and one statement at the top. Nothing else stays on screen: no side panel, no header, no floating card, no footer with badges, no permanent legend, no heads-up display.
- The bar holds one switch per worst case, Today and Plan, the ground (one icon per ground, only the active one shows its name), the time of day (three icons without text), the flight, and one menu. Everything else goes into the menu.
- The statement is one sentence about what is on screen, with the numbers of today and of the plan. A number is a button that opens its receipt.
- These open on a click and close again: the detail of a clicked object, a receipt, the sheet "About the data" (legends, keys, how receipts work), the menu. Tools of the app that need more room (data overview, viewer settings, the planner) open from the menu and are closed at the start.
- A new control does not get its own place on screen. A layer declares it in its `controls`; a worst case then shows in the bar and anything else in the menu.
- A switch shows only where the city has data for it: no switch for a hazard without a grid, no aerial photo ground without a photo, no flight without scenes.
- The surface is the folder that `web/src/twin/core/surface.ts` mounts (`web/src/twin/surface/`, entry `mount.tsx`). It is plain HTML and CSS scoped to that folder. The header, the left card and the footer that `web/src/twin/Twin.tsx` had before the surface give way when the surface mounts, and they get no additions.
- Word budget: the chosen surface shows 26 words at the start (14 in the statement, 12 in the bar). The panel it replaced showed 352. A change that brings the start screen above 30 words needs Johannes' decision. The limit of 30 was set by the design lead from the chosen design. A credit line that a licence requires does not count. A legend is one line.
- The surface defines no colour for a worst case, the plan or the network. It takes them from the controls of the layers.
- `?ui=0` hides the whole surface for recordings. The surface can show a caption as `#caption`.

## 3. Layers: E1 "area and edge"

Decision: layer language E1, without dots for residents.

One hue per subject, on every ground: in the model look, in the photoreal look and on the Google tiles. The code is `web/src/twin/e1/code.ts`; a test compares it with this table and with the copies of the hues in other files.

| Subject | Light ground | Dark ground | Form |
|---|---|---|---|
| River flood | `#1f66c9` | `#4a90e8` | three steps of water depth (under 1 m, 1 to 3 m, over 3 m), white depth lines at 1 m and 3 m, an edge |
| Coastal flood | `#56b4e9` | `#a8dcf8` | a tint, a hatch at 45 degrees, an edge: a zone without depth |
| Wildfire | `#d24a1e` | `#e2562a` | a tint, a staggered stipple, an edge |
| Heat | `#eaa41a` | `#f4c044` | an outline around the city and a faint tint of the city area |
| Landslide | `#883300` | `#995533` | a tint, rows of short dashes, an edge |
| Liquefaction | `#dd77aa` | `#aa5599` | a tint, a cross hatch, an edge |
| Plan | `#009e73` | `#19b383` | freed land as a light green area with a green edge, removed buildings as grey outlines, receiving buildings with green roofs |
| Network | `#7d3c98` | `#d9a0ee` | a line with a casing: white by day, dark at night |

- No layer defines its own colour for a hazard, the plan or the network. It reads the set for the time of day from `web/src/twin/e1/code.ts`. A new subject gets a row in this table first; its hue is checked against all others for colour vision deficiency before it is proposed.
- The form says what the data holds. Steps show only where a depth is known. A zone without depth gets a pattern of its own (hatch, stipple, dashes, cross hatch) and never a depth that was not computed.
- Areas are flat and calm with a clear edge. No glow, no pulsing, no blinking, no gradient fill.
- No tint over whole districts and no dots for residents. A building inside a zone takes the hue of the zone; the city layer does this. Where zones overlap, the order is river, coast, wildfire, landslide, liquefaction (the last two were added by the layers session for the second city).
- At golden hour the hues stay as by day; the heat outline and the edge and stipple of the wildfire zone get a dark casing so they stay readable on the warm city. At night the layers take the set for a dark ground.
- The city systems add no hue of their own. Power is a neutral slate, `#3e4e68` on a light ground and `#aab6c8` on a dark ground: a substation is a plain post without a light of its own, a glow or a label. What the plan plants or builds takes the plan hue. Transit takes the network hue.
- A legend is one line per layer and lives in the sheet "About the data", not on the start screen.

## 4. Motion

Decisions: camera language B2 with the second flood from B3, moves of residents as U1 "circles and dots". For the film Johannes replaced the composed shots on 2026-12-06 by one continuous camera move.

- The film is one camera that moves through the city without a visible cut. Every move starts and ends softly, a long way takes at least 6 seconds, and the direction does not change without a transition. A dissolve stands only where the twin has to jump: at a change of the time of day with the camera held, and from one city to the next.
- The flight in the twin uses composed shots. A shot has a standing camera or one slow move. Shots change by a cut or a dissolve. The chosen sequence is: a wide view, a cut to a close view while the flood rises, a pull back, a dissolve to the view from above.
- A layer animates when its state changes and then stands still: a flood rises and stays, buildings sink and stay down. A mark does not pulse to draw attention.
- A move of residents is drawn as a circle at the origin that shrinks, a line with an arrow, a few dots that travel along the line, and a circle at the destination; afterwards the freed land turns into a park. The dots show only during the moves that are being told and then leave the screen.
- Every animation reads the clock and the camera of `web/src/twin/core/`. A layer keeps no clock of its own, so a recording keeps true time.

## 5. Text and numbers

- A sentence on screen states what is the case: who, what, how much, from which source. No slogans (writing style in [AGENTS.md](../AGENTS.md#data-numbers-and-writing)).
- Every number comes from the number register and opens its receipt. No number is typed into a component. A missing register id shows "receipt missing".
- A sentence that states a river flood depth names its source as "in the toolkit's river model".

## 6. Film shots

The film lead set these rules on 2026-12-05 after Johannes rejected the first test clips as cluttered, and added to them on 2026-12-06 after his notes on the first working cut. A shot recorded from the twin keeps the rules above and these:

- The model city by day or at golden hour. No shot is mostly dark. A night shot is light enough that the city and the water read clearly.
- No software in the picture: no bar, no card, no tooltip, no legend, no counter, no label, no mouse pointer. `?ui=0` hides the surface; the film switch `?film=1` also hides traffic, cards, hover and labels.
- No cars and no pedestrians. Moving dots show only as the marks of a move of residents while the move runs.
- One thought per section of the move, at a calm pace. The data area fills the frame.
- The film opens with a slow move over the city at golden hour, with a low sun and long, soft shadows, and without layers.
- Film shots use the model city, because the aerial photo and the Google tiles need their credits in the picture.
- Whether captions come from the film tool or from `#caption` is open with Johannes. Until he decides, the film tool sets them.
- Every clip is checked on a contact sheet against these rules before it goes to Johannes. A clip with software, traffic or a mostly dark frame is not used.

## Check before a PR that changes the screen is set to ready

1. Open the twin without parameters in a window of 1600 by 900. It shows the model city by day, the bar and the statement, and nothing else.
2. Count the words on the start screen: 30 at most.
3. Switch every control the PR touches on and off. What opens on a click closes again, and nothing stays on screen that was not there before.
4. Every colour of a hazard, the plan or the network on screen is in the table above.
5. Nothing on screen pulses or blinks.
6. `?ui=0` shows the scene without any surface.
7. The PR description says what the start screen shows after the change and how many words it has.

## The decisions behind these rules

All made by Johannes on 2026-12-05 (Pacific) from rendered variants.

| Area | Chosen | Rejected |
|---|---|---|
| World | W3 "model city" as a three.js scene; roof colour by building height | a dark world; roof colours from the aerial photo as the default |
| Surface | O2 "one bar", as the default surface | the side panel with 352 words at the start |
| Layers | E1 "area and edge", without dots for residents | dots per 100 residents on the roofs; a tint over whole districts |
| Motion | in the twin: camera B2 with the second flood from B3; moves U1 "circles and dots". In the film (2026-12-06): one continuous, slow camera move | fast pans; visible cuts between the shots of the film |
