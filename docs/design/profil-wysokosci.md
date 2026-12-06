# Design: the elevation profile of an activity, its cursor shared with the chart and the map

Status: implemented. It changes two decisions of [the full view of an activity](podglad-aktywnosci.md):
the elevation leaves the chart (its item 4) and the track is coloured by a series chosen under
the map, not by the chart's (its item 9, D13).

## 1. Scope

The page of an activity read from its file:

1. The card "Elevation" draws the profile of the file in full detail, with its axes in the
   units of the device (D1, D2).
2. One cursor for the profile, the chart and the map: placed on any of them, the others show
   the same record (D3).
3. The mouse and the keys move it on the profile as on the chart; a screen reader has both as
   sliders (D4, D5).
4. A lap chosen under the page is a band on the profile, as on the chart, and both bands have
   stronger edges (D6).
5. The track's colours follow a series chosen with buttons under the map, kept for the next
   pages (D7).
6. High contrast draws the lines thicker and their words stronger (D8); a finger moved up or down
   on the profile or the chart scrolls the page (D9).

The page from the activity journal (its file gone) keeps its profile of 120 points, for the eye
only, as before.

Not in scope (each would be a project of its own): smoothing the elevation or correcting it
from a terrain model, finding climbs, the gradient on the profile or as its colour, a profile in
the tiles of the Activities page, exporting the profile, zooming or scrolling it, moving the map
after the marker, units chosen in the program.

## 2. Before this change

- The card "Elevation" had the lowest and the highest point beside its title and under it a line
  of 120 points (the activity journal's shape of the profile), for the eye only, without axes.
- The chart switched between heart rate, elevation and pace or speed; its cursor was marked on
  the map, and the track was coloured by the series the chart showed.
- A lap chosen was a band behind the chart's line, its edges as faint as its middle.

## 3. The look and the flow

- **The profile** (about 150 px high, the whole width of its card): the line in the accent colour
  over a fainter fill, the elevation's axis on the left with its unit on top ("m" or "ft", as on
  the chart), the distance under it ("0 km", "5 km", "10 km", or miles), values at least 24 px
  apart. A pause and records without an elevation are a gap in the line. A workout with an
  elevation but no distance has its profile along the time, with the chart's axis of the time.
- **The cursor:** a vertical line with a dot on the record. Beside the title, in place of the
  lowest and the highest point, its reading: "12.40 km · 431 m" (along the time
  "1:06:40 · 431 m"); on a record without an elevation "12.40 km · no reading", and without a
  record (a pause) "no reading" and no line. The reading takes the room of its widest words and
  the chart's value the room of its widest value, so that a move of the cursor never moves the
  page.
- **The chart:** heart rate and pace or speed; with one of them its name in place of the
  switch, with neither no chart at all. The line "No heart rate, elevation or speed in this
  activity" stays only when there is neither a chart nor a profile.
- **Under the map:** the buttons of the series, then the legend ("Track colour: elevation",
  the two ends of the scale) and the switch "Colours". In a narrow window each goes under the
  one before: the buttons, the name, the ends, the switch. The legend takes the room of the
  widest words of the series offered, so that another series chosen moves nothing under the
  map; the buttons go one under the other, in their order, when they have no room side by
  side.
- **The narrowest window (360 px):** the profile about 312 px wide, two to four values on each
  axis; nothing cut, in every language of the tests.

## 4. Decisions

### D1: where the elevation is drawn — chosen: 1a

- 1a. In its own card, along the distance, with the cursor of the page; the chart loses its
  elevation (chosen).
  - \+ A climb is read where it happened on the way, not at the minute it took; the chart keeps
    the series that change with the effort.
  - − The track can no longer be coloured by what the chart shows (D7 instead).
- 1b. The elevation stays on the chart, the card keeps its line for the eye.
- 1c. Both.

### D2: the profile's records — chosen: 2a

- 2a. Every record of the file with an elevation and a distance (chosen): the enhanced altitude
  when the file has it; the distance cumulative, a small step back in the file levelled to the
  furthest so far; records before the first distance (the device still finding its position)
  left out; a pause (records further apart than the chart's gap) and a record without an
  elevation a gap. The arrays are made once, with the chart's series, in the task that reads the
  file; nothing is worked out while drawing.
- Drawing: at most two points a pixel column, the lowest and the highest in their order (as the
  chart does), so no peak or dip is lost, about 2000 points of line at 1000 px whatever the
  length of the activity; kept for the width until it changes. The cursor's record, its reading
  and the marker's place are those of the record itself, never of the line brought down.
- No smoothing: the lowest and the highest point beside the title come from the file's summary,
  as before, and can differ by a metre from the reading at that place.

### D3: one cursor — chosen: 3a

- 3a. The page's cursor is a time since the first record, as the chart's was (chosen). Placed on
  the chart, the profile shows the record of that time and the map marks its place; placed on
  the profile, the chart shows its value at that record and the map marks it. Each widget can
  be placed without telling back, so nothing loops.
- The marker on the map is the chart's disc at the record's position; hidden where the record has
  none (a tunnel, a start without GPS). The map does not move after it.

### D4: the mouse and the keys — chosen: 4a

- 4a. As on the chart (chosen): a click places the cursor on the record nearest to it, a drag
  leads it, the widget takes the focus as the chart does. With the focus: the arrows to the next
  record at least a hundredth of the profile away (never stuck at a stop), Page Up and Page Down a
  tenth forward and back, Home and End the first and the last record; without a cursor, forward
  starts at the first record and back at the last. The chart gets Page Up and Page Down too, a
  tenth of its time.
- Page Up forward and Page Down back is what GTK's horizontal slider does with them; a test
  checks it against GTK's own slider.

### D5: a screen reader — chosen: 5a

- 5a. The profile and the chart are sliders (chosen): the profile named "Elevation along the
  distance" ("Elevation over time" along the time), its value the distance of the cursor and the
  words of that value its reading (the lowest and the highest point until the cursor is placed);
  the chart named as before ("Heart rate over time"), its value the time and its words the line
  beside its switch. A reader says a slider's change of value itself while it has the focus;
  nothing is announced besides, which would flood it during a drag. The chart's description
  stays for older readers.

### D6: the band of a lap — chosen: 6a

- 6a. From the lap's first record to its last, behind the line in the chart's shade, its edges a
  pixel wide and stronger (chosen), on the profile and on the chart, so that the choice is seen
  by more than its tint. A lap shorter than a pixel (a rest standing still) is two pixels wide,
  both its edges. The kilometres or miles of an activity with one lap are laps here too.

### D7: what colours the track — chosen: 7a

- 7a. A series chosen with buttons under the map (chosen): those the file has, in the chart's
  order (heart rate, elevation, pace or speed by the sport), linked as the chart's switch; the
  first at first. The choice is kept for the program in `gui.json` (`track_colour_series`:
  "heart rate", "elevation" or "speed"; a pace, a swim's pace and a speed are one choice); an
  activity without the series kept starts from its first, and the choice stays until a button
  is pressed. With the colours off, or with one series, there are no buttons. A choice that
  cannot be saved is put back and the window says why, as the switch "Colours" does.
  - \+ A user who reads the track by its elevation does not choose it on every page.
- For a screen reader the buttons are a group named by the legend's words ("Track colour: heart
  rate"); each a toggle button, the chosen one pressed.
- 7b. The track follows the chart, as before: no elevation on the track any more (D1).

### D8: high contrast — chosen: 8a

- 8a. When the desktop asks for high contrast (libadwaita's style manager): the line of the
  profile and of the chart three pixels wide instead of two, the words of their axes in the full
  colour of the text instead of 70 %, the edges of a lap's band two pixels each in the accent
  colour itself (chosen).
- The frame of the keyboard's focus of the profile is the chart's and the calendar's: 3:1 at
  least on its card in every accent colour of the desktop, light and dark.

### D9: a finger — chosen: 9a

- 9a. The page scrolls under a finger moved up or down on the profile or the chart (chosen): the
  page's scrolled window has its touch gestures in the capture phase, grouped with a vertical
  pan, before the drags of the profile and the chart, which claim nothing when the finger comes
  down. A pan along its axis claims the finger and the gestures under it are cancelled; any
  other way it is let go to the profile's or the chart's drag. A test keeps this order of the
  gestures; a real touch cannot be made in the tests.
- Known: a finger that starts scrolling on the profile or the chart places the cursor there
  first, as its drag places it where it comes down.

## 5. Texts (English, Polish)

One new text:

| msgid | Polish | For translators |
|---|---|---|
| Elevation along the distance | Wysokość wzdłuż dystansu | the name of the elevation profile on the page of an activity for a screen reader; it is moved along the distance like a slider |

Used again as they are: the chart's names of its series ("Heart rate", "Elevation", "Pace",
"Speed"; their comment for translators now says they also stand under the map), "Track colour:
{series}", "Colours", "{series} over time", "no reading", the units of the axes, "{height}
lowest", "{height} highest", "No heart rate, elevation or speed in this activity".

## 6. What changes

| Module | What |
|---|---|
| `gui/activity_profile.py` (new) | The profile's numbers (its records, the line brought down, the nearest record, the keys, a lap as a stretch, the axes and the words) and its widget. |
| `gui/activity_overview.py` | The card "Elevation" with the profile of a file and the reading beside its title. |
| `gui/activity_page.py` | The profile worked out with the chart's series; the one cursor and the lap chosen passed between the profile, the chart and the map; the chart without the elevation. |
| `gui/activity_chart.py` | The slider's role, Page Up and Page Down, the lap's band with its edges, high contrast. |
| `gui/activity_colours.py`, `gui/activity_map.py` | The buttons of the series under the map, the choice kept, a label as wide as its widest words. |
| `gui/window_tasks.py` | A setting saved or put back, for a switch and for a choice of buttons alike. |
