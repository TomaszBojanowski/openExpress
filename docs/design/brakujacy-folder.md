# Design: an update into a folder the device does not have yet

Status: implemented.

## 1. The case

A fēnix 8 whose `GarminDevice.xml` names `Garmin/ASR/Updates` for its speech models (#128).
Garmin's update server offers seventeen of them for that folder. Neither the ordinary MTP listing
nor Garmin's own listing shows the folder: the watch does not have it.

Before this change:

- A folder the device names for its components (`UpdateFile`), inside a folder that is seen, that
  the ordinary listing does not show was taken for a folder the device hides
  (`updates.hidden_inside`). The update got its **Install** button.
- The write through openExpress's own USB session looked the folder up through both listings,
  did not find it and refused: "The folder Garmin/ASR/Updates is not on the device, and
  openExpress does not create folders there." Each of the seventeen files opened a session of
  its own and was refused the same way.
- The rule that no folder is made was written for folders that are there and hidden: a car
  navigator's `.System` at the top level, and a watch's `GARMIN/Prompts`, which the file manager
  cannot make because it is there already. A folder that is named and truly absent was not
  thought of.

## 2. What Garmin Express does

Read from the program (Windows and macOS), not seen in USB traffic:

- It does not check before a write whether the folder is there. It walks the path part by part
  through both listings; a part that is there, hidden or not, is used; a part that is in neither
  is created in the one before it, then the file is written.
- A new folder is announced with its parent and its name; the format ("association", a plain
  folder), the storage and no size come from the system's MTP driver or the library.
- A folder is created once: the next file finds it.
- A device that refuses the folder fails the write of that file. Nothing is tried again and
  nothing is cleaned up; a folder created before the refusal stays.

## 3. What the devices do

A fēnix 8, an Edge 1050 and a Venu 2 each take an empty folder in `GARMIN` and a folder inside
it, announced by SendObjectInfo alone (no SendObject after it). The new folder is in the ordinary
listing, not in Garmin's; its description names the parent and the storage asked for, without
protection. Both can be deleted again.

Not known: whether a device uses the files of a folder the computer created. None of the devices
at hand lacks a folder it names for an update, so the whole write was tried only on made-up
devices.

## 4. Decisions

- **D1. When a folder is created.** Only for the file of a software update (an offer or a
  reinstall of Garmin's server), when the device's `GarminDevice.xml` names its folder for its
  own components, the first part of the path is a folder the ordinary listing shows, and the
  part is in neither listing. That is an update with `hidden_inside`; `updates._write_hidden`
  alone lets `hidden_folders.write` create (`make_as`).
- **D2. What is never created.** A folder at the top level of the device; a folder below a top
  folder the ordinary listing does not show (a car navigator's `.System`); a folder for a map,
  for satellite data or for a Connect IQ app. A file at the place of a part of the path is a
  refusal, as before.
- **D3. How.** In the session of the write, after the fresh listing: the parts that are there
  are taken as the device spells them, the missing ones are created one after the other as
  `GarminDevice.xml` spells them (`ptp.Session.make_folder`: SendObjectInfo with the format of a
  folder, the kind "generic folder", its storage and its parent). Then the write goes on as
  into any folder the device hides: the test file written, read back and deleted, the file
  written and read back whole.
- **D4. A device that refuses.** The folder is asked of it once. The other updates of the same
  install that go there are not tried, their `-META` entries are left out, and the rest are
  installed. The message says those not installed for one reason in one line ("{name}
  {version} and {count} more: {why}"). For the rest of the connection the rows of the updates
  for that folder say "The device did not let openExpress create its folder" with **Install**
  off; **Check Again**, Refresh and a new connection ask the device anew.
- **D5. Nothing is cleaned up.** A folder created before a refusal, or before a file that was
  not written, stays empty on the device, as with Garmin Express. openExpress removes no folder
  from a device.
- **D6. The question before an install** does not mention the folder: it names the file and
  where it goes, as before.
- **D7. The log.** One line for each folder created and one for a refusal, with the device's
  answer; one line that counts the updates not tried and the `-META` entries left out. A folder
  a reading does not find is said with the first part of its path that is missing.

## 5. Tests

`tests/test_missing_update_folder.py` (a made-up watch that names `Garmin/ASR/Updates`): the
folder created in two steps and under a hidden parent, once for several files, a file in the
way, a refusal said once with the others not tried, the rows after it, the folder asked again
after Check Again. `tests/test_ptp.py`: the description of a folder and a refusal.
`tests/test_narrow_window.py`: the rows and the message in the narrowest window.
